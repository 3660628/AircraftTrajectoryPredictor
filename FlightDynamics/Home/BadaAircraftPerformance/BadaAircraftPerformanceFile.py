"""Strict, immutable snapshots for EUROCONTROL BADA OPF performance files."""

from __future__ import annotations

import hashlib
import math
import os.path
import re
from dataclasses import dataclass
from pathlib import Path

wakeTurbulenceCategoryTypes = ["H", "M", "L"]
re_f_float_neg = re.compile(r"(-?[0-9.]*)(-\d\d\d)")
_EXPECTED_CONFIGURATIONS = ("CR", "IC", "TO", "AP", "LD")
_EXPECTED_TOKEN_COUNTS = {
    0: 7,
    1: 7,
    2: 7,
    3: 7,
    15: 7,
    16: 7,
    17: 7,
    18: 4,
    19: 4,
    20: 7,
    21: 7,
}


class OpfParseError(ValueError):
    """Raised when an OPF snapshot violates the supported fixed-format contract."""

    def __init__(self, logical_source_name: str, message: str, *, line_number: int | None = None):
        self.logical_source_name = logical_source_name
        self.line_number = line_number
        location = f" line {line_number}" if line_number is not None else ""
        super().__init__(f"{logical_source_name}{location}: {message}")


@dataclass(frozen=True, slots=True)
class OpfSnapshot:
    """The exact bytes, fingerprint, and validated 22-line OPF data block."""

    source_bytes: bytes
    source_text: str
    logical_source_name: str
    sha256: str
    data_lines: tuple[str, ...]
    grammar_variant: str

    @classmethod
    def from_bytes(cls, source_bytes: bytes, logical_source_name: str) -> "OpfSnapshot":
        if not isinstance(source_bytes, bytes):
            raise TypeError("source_bytes must be bytes")
        if not isinstance(logical_source_name, str) or not logical_source_name:
            raise ValueError("logical_source_name must be a non-empty string")
        try:
            source_text = source_bytes.decode("ascii", errors="strict")
        except UnicodeDecodeError as exc:
            raise OpfParseError(logical_source_name, "OPF must contain strict ASCII only") from exc
        return cls._validated(source_bytes, source_text, logical_source_name)

    @classmethod
    def from_text(cls, source_text: str, logical_source_name: str) -> "OpfSnapshot":
        if not isinstance(source_text, str):
            raise TypeError("source_text must be str")
        try:
            source_bytes = source_text.encode("ascii", errors="strict")
        except UnicodeEncodeError as exc:
            raise OpfParseError(logical_source_name, "OPF must contain strict ASCII only") from exc
        return cls._validated(source_bytes, source_text, logical_source_name)

    @classmethod
    def _validated(cls, source_bytes: bytes, source_text: str, logical_source_name: str) -> "OpfSnapshot":
        data_lines: list[tuple[int, str]] = []
        meaningful: list[tuple[int, str]] = []
        for line_number, raw_line in enumerate(source_text.splitlines(), 1):
            if len(raw_line) > 80:
                raise OpfParseError(
                    logical_source_name, "line exceeds the OPF 80-column width", line_number=line_number
                )
            if "\t" in raw_line:
                raise OpfParseError(logical_source_name, "tabs are not valid OPF spacing", line_number=line_number)
            line = raw_line.strip()
            if not line:
                continue
            meaningful.append((line_number, line))
            if line.startswith("CD"):
                if not re.match(r"^CD(?:  | \S)", line):
                    raise OpfParseError(logical_source_name, "malformed CD record prefix", line_number=line_number)
                data_lines.append((line_number, line))

        if len(data_lines) != 22:
            raise OpfParseError(logical_source_name, f"expected exactly 22 CD records, got {len(data_lines)}")
        if not meaningful or re.fullmatch(r"FI\s+/", meaningful[-1][1]) is None:
            raise OpfParseError(logical_source_name, "missing or malformed final 'FI /' record")
        if meaningful[-1][0] <= data_lines[-1][0]:
            raise OpfParseError(logical_source_name, "FI record must follow the ground-movement block")

        normalized = tuple(line for _, line in data_lines)
        grammar_variant = "BADA3_OPF_SIX_PARAMETER_ENVELOPE"
        for index, expected_count in _EXPECTED_TOKEN_COUNTS.items():
            line_number, line = data_lines[index]
            tokens = line.split()
            if not tokens or tokens[-1] != "/":
                raise OpfParseError(logical_source_name, "CD record must end with '/'", line_number=line_number)
            if len(tokens) != expected_count:
                raise OpfParseError(
                    logical_source_name,
                    f"CD record {index + 1} has {len(tokens)} fields; expected {expected_count}",
                    line_number=line_number,
                )

        def grammar_float(record_index: int, token_index: int, field_name: str) -> float:
            line_number, line = data_lines[record_index]
            try:
                value = fortran_float(line.split()[token_index])
            except (IndexError, ValueError) as exc:
                raise OpfParseError(
                    logical_source_name, f"invalid {field_name}", line_number=line_number
                ) from exc
            if not math.isfinite(value):
                raise OpfParseError(
                    logical_source_name, f"{field_name} must be finite", line_number=line_number
                )
            return value

        mass_values = [grammar_float(1, index, name) for index, name in enumerate(
            ("reference mass", "minimum mass", "maximum mass", "maximum payload mass"), 1
        )]
        mass_gradient = grammar_float(1, 5, "mass gradient")
        if any(value <= 0.0 for value in mass_values[:3]) or mass_values[3] < 0.0:
            raise OpfParseError(logical_source_name, "mass values violate the BADA3 mass grammar")
        if mass_gradient < 0.0:
            raise OpfParseError(logical_source_name, "mass gradient must be non-negative")

        vmo = grammar_float(2, 1, "VMO")
        mmo = grammar_float(2, 2, "MMO")
        hmo = grammar_float(2, 3, "hMO")
        hmax = grammar_float(2, 4, "hmax")
        temperature_gradient = grammar_float(2, 5, "temperature gradient")
        if vmo <= 0.0 or not 0.0 < mmo <= 1.0 or hmo <= 0.0 or hmax < 0.0:
            raise OpfParseError(logical_source_name, "flight envelope values violate the BADA3 grammar")
        if temperature_gradient > 0.0:
            raise OpfParseError(logical_source_name, "temperature gradient must be non-positive")

        cruise_fuel_correction = grammar_float(20, 1, "cruise fuel correction")
        for token_index in range(2, 6):
            grammar_float(20, token_index, f"cruise fuel unused field {token_index - 1}")
        if cruise_fuel_correction < 0.0:
            raise OpfParseError(logical_source_name, "cruise fuel correction must be non-negative")

        aerodynamic_tokens = normalized[3].split()
        try:
            drag_configurations = int(aerodynamic_tokens[1])
        except ValueError as exc:
            raise OpfParseError(logical_source_name, "invalid aerodynamic configuration count") from exc
        wing_area = grammar_float(3, 2, "wing area")
        grammar_float(3, 3, "buffet onset lift coefficient")
        grammar_float(3, 4, "buffet coefficient k")
        grammar_float(3, 5, "buffet coefficient CM16")
        if drag_configurations != 5 or wing_area <= 0.0:
            raise OpfParseError(logical_source_name, "aerodynamics header violates the BADA3 grammar")

        for index in range(4, 9):
            line_number, line = data_lines[index]
            tokens = line.split()
            if len(tokens) not in (8, 9) or tokens[-1] != "/":
                raise OpfParseError(
                    logical_source_name,
                    f"configuration record {index + 1} has {len(tokens)} fields; expected 8 or 9",
                    line_number=line_number,
                )

        for index in range(9, 15):
            line_number, line = data_lines[index]
            tokens = line.split()
            if len(tokens) < 3 or tokens[-1] != "/":
                raise OpfParseError(
                    logical_source_name, f"configuration sub-block record {index + 1} is incomplete", line_number=line_number
                )

        phases = tuple(normalized[index].split()[2] for index in range(4, 9))
        if phases != _EXPECTED_CONFIGURATIONS:
            raise OpfParseError(
                logical_source_name,
                "aerodynamic configurations must define each of CR, IC, TO, AP, LD exactly once in fixed order",
            )
        ordinals = tuple(normalized[index].split()[1] for index in range(4, 9))
        if ordinals != ("1", "2", "3", "4", "5"):
            raise OpfParseError(logical_source_name, "aerodynamic configuration ordinals must be 1 through 5")

        return cls(
            source_bytes=source_bytes,
            source_text=source_text,
            logical_source_name=logical_source_name,
            sha256=hashlib.sha256(source_bytes).hexdigest(),
            data_lines=normalized,
            grammar_variant=grammar_variant,
        )


def fortran_float(input_string):
    """Parse a float, including BADA's occasionally omitted exponent marker."""
    try:
        return float(input_string)
    except ValueError:
        match = re_f_float_neg.fullmatch(input_string.strip())
        if not match:
            raise
        return float(match.group(1) + "E" + match.group(2))


class AircraftPerformance(object):
    AircraftTypeLine = 0
    AircraftMassLine = 1
    flightEnvelopeLine = 2
    AeroDynamicsLine = 3
    ConfigurationCharacteristicsLine = 4
    EngineLine = 15
    FuelConsumptionLine = 18
    GroundMovementLine = 21

    def __init__(self, aircraftPerformanceFilePath):
        self.className = self.__class__.__name__
        self.filePath = aircraftPerformanceFilePath
        if not self.exists():  # pragma: no cover - exists raises
            return
        self._install_snapshot(
            OpfSnapshot.from_bytes(Path(aircraftPerformanceFilePath).read_bytes(), os.path.basename(aircraftPerformanceFilePath))
        )

    @classmethod
    def from_source_text(cls, source_text, logical_source_name):
        return cls.from_snapshot(OpfSnapshot.from_text(source_text, logical_source_name))

    @classmethod
    def from_source_bytes(cls, source_bytes, logical_source_name):
        return cls.from_snapshot(OpfSnapshot.from_bytes(source_bytes, logical_source_name))

    @classmethod
    def from_snapshot(cls, snapshot: OpfSnapshot):
        if not isinstance(snapshot, OpfSnapshot):
            raise TypeError("snapshot must be an OpfSnapshot")
        performance = cls.__new__(cls)
        performance.className = cls.__name__
        performance.filePath = snapshot.logical_source_name
        performance._install_snapshot(snapshot)
        return performance

    def _install_snapshot(self, snapshot: OpfSnapshot) -> None:
        self.snapshot = snapshot
        self.source_bytes = snapshot.source_bytes
        self.file_sha256 = snapshot.sha256
        self.dataLines = dict(enumerate(snapshot.data_lines))

    def exists(self):
        if os.path.isfile(self.filePath):
            return True
        raise ValueError(self.className + ": BADA Performance File not found: " + self.filePath)

    def read(self):
        """Compatibility method that atomically replaces state from one byte read."""
        self._install_snapshot(
            OpfSnapshot.from_bytes(Path(self.filePath).read_bytes(), os.path.basename(self.filePath))
        )

    def _tokens(self, line_index: int) -> list[str]:
        try:
            return self.dataLines[line_index].split()
        except (AttributeError, KeyError) as exc:
            raise OpfParseError(self.filePath, f"missing required CD record {line_index + 1}") from exc

    def _float(self, line_index: int, token_index: int, field_name: str) -> float:
        try:
            return fortran_float(self._tokens(line_index)[token_index])
        except (IndexError, ValueError) as exc:
            raise OpfParseError(self.filePath, f"invalid or missing field {field_name}") from exc

    def getNumberOfEngines(self):
        try:
            return int(self._tokens(self.AircraftTypeLine)[2])
        except (IndexError, ValueError) as exc:
            raise OpfParseError(self.filePath, "invalid or missing number of engines") from exc

    def getStrEngineType(self):
        try:
            return self._tokens(self.AircraftTypeLine)[4]
        except IndexError as exc:
            raise OpfParseError(self.filePath, "missing engine type") from exc

    def getWakeTurbulenceCategory(self):
        try:
            category = self._tokens(self.AircraftTypeLine)[5]
        except IndexError as exc:
            raise OpfParseError(self.filePath, "missing wake turbulence category") from exc
        if category not in wakeTurbulenceCategoryTypes:
            raise OpfParseError(self.filePath, f"unknown wake turbulence category {category!r}")
        return category

    def getReferenceMassTons(self): return self._float(1, 1, "reference mass")
    def getMinimumMassTons(self): return self._float(1, 2, "minimum mass")
    def getMaximumMassTons(self): return self._float(1, 3, "maximum mass")
    def getMaximumPayLoadMassKilograms(self): return self._float(1, 4, "maximum payload mass")
    def getMassGradientFeetPerKilogram(self): return self._float(1, 5, "mass gradient")
    def getVmoCasKnots(self): return self._float(2, 1, "VMO")
    def getMaxOpMachNumber(self): return self._float(2, 2, "MMO")
    def getMaxOpAltitudeFeet(self): return self._float(2, 3, "maximum operational altitude")
    def getMaxAltitudeAtMaximumMassFeet(self): return self._float(2, 4, "maximum altitude at maximum mass")
    def getTemperatureGradientFeetPerCelsius(self): return self._float(2, 5, "temperature gradient")
    def getWingAreaSurfaceSquareMeters(self): return self._float(3, 2, "wing area")
    def getBuffetOnsetLiftCoefficient(self): return self._float(3, 3, "buffet onset lift coefficient")
    def getBuffetCoefficientK(self): return self._float(3, 4, "buffet coefficient k")
    def getBuffetCoefficientCM16(self): return self._float(3, 5, "buffet coefficient CM16")
    def getTakeOffLengthMeters(self): return self._float(21, 1, "takeoff length")
    def getLandingLengthMeters(self): return self._float(21, 2, "landing length")

    def getVstallKcasKnots(self):
        return {self._tokens(line)[2]: self._float(line, 4, "stall CAS") for line in range(4, 9)}

    def getMaxClimbThrustCoeff(self, index):
        if not isinstance(index, int) or not 0 <= index <= 5:
            raise AssertionError("coefficient index must be in [0, 5]")
        return self._float(15, index + 1, f"maximum climb thrust coefficient {index}")

    def getDescentThrustCoeff(self, index):
        if not isinstance(index, int) or not 0 <= index <= 5:
            raise AssertionError("coefficient index must be in [0, 5]")
        return self._float(16, index + 1, f"descent thrust coefficient {index}")

    def getDragCoeff(self):
        cd0 = {self._tokens(line)[2]: self._float(line, 5, "CD0") for line in range(4, 9)}
        cd2 = {self._tokens(line)[2]: self._float(line, 6, "CD2") for line in range(4, 9)}
        return {"CD0": cd0, "CD2": cd2}

    def getLandingGearDragCoeff(self): return self._float(12, 3, "landing gear drag coefficient")

    def getFuelConsumptionCoeff(self):
        result = {}
        index = 0
        for line in range(18, 21):
            for token in (1, 2):
                result[index] = self._float(line, token, f"fuel coefficient {index}")
                index += 1
        return result


__all__ = ["AircraftPerformance", "OpfParseError", "OpfSnapshot", "fortran_float"]

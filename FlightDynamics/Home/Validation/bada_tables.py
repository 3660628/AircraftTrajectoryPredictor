"""Read-only parsers and comparison helpers for licensed BADA validation tables."""

from __future__ import annotations

import hashlib
import math
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable


@dataclass(frozen=True)
class FieldValue:
    value: float
    unit: str
    resolution: float


@dataclass(frozen=True)
class TableEvidence:
    logical_id: str
    model_version: str
    sha256: str
    content_embedded: bool = False


@dataclass(frozen=True)
class TablePoint:
    phase: str
    mass_level: str
    flight_level: FieldValue
    values: dict[str, FieldValue]


@dataclass(frozen=True)
class BadaTable:
    aircraft: str
    kind: str
    evidence: TableEvidence
    points: tuple[TablePoint, ...]
    ignored: tuple[dict[str, object], ...] = ()


_NUMERIC = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][+-]?\d+)?$")
_SECTION = re.compile(r"^(LOW|MEDIUM|HIGH) mass (CLIMBS|DESCENTS)$", re.I)


def _number(token: str, unit: str, factor: float = 1.0, sign: float = 1.0) -> FieldValue:
    if not _NUMERIC.fullmatch(token):
        raise ValueError(f"invalid numeric token {token!r}")
    value = float(token)
    if not math.isfinite(value):
        raise ValueError("table values must be finite")
    mantissa, _, exponent = token.lower().partition("e")
    decimals = len(mantissa.rsplit(".", 1)[1]) if "." in mantissa else 0
    resolution = 10.0 ** ((int(exponent) if exponent else 0) - decimals)
    return FieldValue(sign * value * factor, unit, resolution * abs(factor))


def _evidence(path: Path, version: str) -> TableEvidence:
    data = path.read_bytes()
    return TableEvidence(path.name, version, hashlib.sha256(data).hexdigest())


def _aircraft(path: Path) -> str:
    return path.stem.rstrip("_").upper()


def parse_ptd(path: str | Path, *, model_version: str = "BADA-3.8.1") -> BadaTable:
    """Parse PTD named fields, preserving displayed quantization resolution."""
    source = Path(path)
    lines = source.read_text(encoding="ascii").splitlines()
    current: tuple[str, str] | None = None
    points: list[TablePoint] = []
    ignored: list[dict[str, object]] = []
    for line_number, line in enumerate(lines, 1):
        match = _SECTION.match(line.strip())
        if match:
            current = (
                "NOMINAL" if match.group(1).upper() == "MEDIUM" else match.group(1).upper(),
                match.group(2).lower(),
            )
            continue
        tokens = line.split()
        if not tokens or not _NUMERIC.fullmatch(tokens[0]):
            continue
        if current is None or len(tokens) != 16:
            ignored.append(
                {
                    "line": line_number,
                    "reason": "outside recognized PTD section or unsupported width",
                }
            )
            continue
        units = (
            "FL",
            "K",
            "Pa",
            "kg/m3",
            "m/s",
            "kt",
            "kt",
            "Mach",
            "kg",
            "N",
            "N",
            "kg/min",
            "1",
            "ft/min",
            "N",
            "1",
        )
        names = (
            "flight_level",
            "temperature",
            "pressure",
            "density",
            "speed_of_sound",
            "tas",
            "cas",
            "mach",
            "mass",
            "thrust",
            "drag",
            "fuel",
            "esf",
            "rocd",
            "tdc",
            "pwc" if current[1] == "climbs" else "gamma",
        )
        parsed = {
            name: _number(
                token, unit, sign=-1.0 if name == "rocd" and current[1] == "descents" else 1.0
            )
            for name, token, unit in zip(names, tokens, units, strict=True)
        }
        points.append(TablePoint(current[1][:-1], current[0], parsed.pop("flight_level"), parsed))
    if not points:
        raise ValueError("PTD contains no supported points")
    return BadaTable(
        _aircraft(source), "PTD", _evidence(source, model_version), tuple(points), tuple(ignored)
    )


def parse_ptf(path: str | Path, *, model_version: str = "BADA-3.8.1") -> BadaTable:
    """Parse printable PTF phase rows; absent phase cells are reported, not fabricated."""
    source = Path(path)
    points: list[TablePoint] = []
    ignored: list[dict[str, object]] = []
    for line_number, line in enumerate(source.read_text(encoding="ascii").splitlines(), 1):
        first = line.split("|", 1)[0].strip()
        if "|" not in line or not _NUMERIC.fullmatch(first):
            continue
        groups = [group.split() for group in line.split("|")]
        if len(groups) != 4:
            ignored.append({"line": line_number, "reason": "unsupported PTF group count"})
            continue
        fl = _number(first, "FL")
        cruise, climb, descent = groups[1:]
        specs = (
            (
                "cruise",
                cruise,
                ("tas", "fuel_low", "fuel_nominal", "fuel_high"),
                ("kt", "kg/min", "kg/min", "kg/min"),
            ),
            (
                "climb",
                climb,
                ("tas", "rocd_low", "rocd_nominal", "rocd_high", "fuel"),
                ("kt", "ft/min", "ft/min", "ft/min", "kg/min"),
            ),
            ("descent", descent, ("tas", "rocd_nominal", "fuel"), ("kt", "ft/min", "kg/min")),
        )
        for phase, tokens, names, units in specs:
            if not tokens:
                ignored.append({"line": line_number, "phase": phase, "reason": "phase unavailable"})
                continue
            if len(tokens) != len(names):
                ignored.append(
                    {"line": line_number, "phase": phase, "reason": "unsupported field width"}
                )
                continue
            values = {
                name: _number(
                    token, unit, sign=-1.0 if phase == "descent" and name == "rocd_nominal" else 1.0
                )
                for name, token, unit in zip(names, tokens, units, strict=True)
            }
            points.append(TablePoint(phase, "NOMINAL", fl, values))
    if not points:
        raise ValueError("PTF contains no supported points")
    return BadaTable(
        _aircraft(source), "PTF", _evidence(source, model_version), tuple(points), tuple(ignored)
    )


def parse_apf(path: str | Path, *, model_version: str = "BADA-3.8.1") -> BadaTable:
    """Parse APF speed schedules for low/average/high mass rows."""
    source = Path(path)
    points: list[TablePoint] = []
    for line in source.read_text(encoding="ascii").splitlines():
        tokens = line.split()
        if len(tokens) < 14 or tokens[0] != "CD" or tokens[2] not in {"LO", "AV", "HI"}:
            continue
        names = (
            "climb_cas_low",
            "climb_cas_high",
            "climb_mach",
            "cruise_cas_low",
            "cruise_cas_high",
            "cruise_mach",
            "descent_mach",
            "descent_cas_high",
            "descent_cas_low",
        )
        selected = tokens[3:6] + tokens[6:9] + tokens[9:12]
        values = {
            name: _number(
                token, "Mach" if "mach" in name else "kt", factor=0.01 if "mach" in name else 1.0
            )
            for name, token in zip(names, selected, strict=True)
        }
        points.append(
            TablePoint(
                "schedule",
                {"LO": "LOW", "AV": "NOMINAL", "HI": "HIGH"}[tokens[2]],
                FieldValue(0.0, "FL", 1.0),
                values,
            )
        )
    if not points:
        raise ValueError("APF contains no supported schedule rows")
    return BadaTable(_aircraft(source), "APF", _evidence(source, model_version), tuple(points))


def compare_points(
    table: BadaTable, evaluator: Callable[[TablePoint], dict[str, float]]
) -> dict[str, object]:
    """Compare computable fields using tolerance derived from table quantization."""
    comparisons: list[dict[str, object]] = []
    ignored = list(table.ignored)
    for index, point in enumerate(table.points):
        calculated = evaluator(point)
        for field, reference in point.values.items():
            if field not in calculated:
                ignored.append(
                    {"point": index, "field": field, "reason": "not computable by harness"}
                )
                continue
            absolute_error = abs(float(calculated[field]) - reference.value)
            tolerance = reference.resolution / 2.0 + math.ulp(max(abs(reference.value), 1.0))
            comparisons.append(
                {
                    "point": index,
                    "phase": point.phase,
                    "field": field,
                    "reference": asdict(reference),
                    "calculated": float(calculated[field]),
                    "absolute_error": absolute_error,
                    "tolerance": tolerance,
                    "passed": absolute_error <= tolerance,
                }
            )
    return {
        "evidence": asdict(table.evidence),
        "comparisons": comparisons,
        "ignored": ignored,
        "verdict": "pass"
        if comparisons and all(item["passed"] for item in comparisons)
        else "fail",
    }

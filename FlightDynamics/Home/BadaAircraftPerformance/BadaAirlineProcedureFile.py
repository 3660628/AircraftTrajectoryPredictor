"""BADA 3 Airline Procedure File parsing and ARPM speed schedules."""

from __future__ import annotations

import hashlib
import math
import re
import warnings
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Mapping

from Home.BadaAircraftPerformance.BadaGpfFile import BadaGpfData
from Home.Environment.AtmosphereModel import (
    G0,
    GAMMA,
    R_AIR,
    STANDARD_SEA_LEVEL_TEMPERATURE_K,
)
from Home.Guidance.SpeedScheduleFile import (
    BADA_GPF_RULES_UNAVAILABLE,
    SpeedConstraint,
    SpeedSchedule,
    SpeedTarget,
)

KNOTS_TO_METERS_PER_SECOND = 0.514444444
FEET_TO_METERS = 0.3048
_TROPOSPHERIC_LAPSE_RATE_K_PER_M = 0.0065
APF_GENERATOR_VERSION = "bada3-apf-parser-v1"
FALLBACK_RULESET_ID = "generic-bada3-ruleset-v1"
REQUIRED_GPF_LOGICAL_ID = "BADA.GPF"
REQUIRED_GPF_FAMILY = "BADA3"
REQUIRED_GPF_VERSION = "3.8.1"
SYNTHETIC_SOURCE_ROLE = "synthetic-fixture"
_RANGE_NUMBER = re.compile(r"(?<![A-Za-z])([0-9]+(?:[.,][0-9]+)?)")


class MassCategory(str, Enum):
    LO = "LO"
    AV = "AV"
    HI = "HI"


@dataclass(frozen=True)
class Provenance:
    source: str
    path: str | None = None
    reason: str | None = None
    warning: str | None = None
    logical_id: str | None = None
    sha256: str | None = None
    generator_version: str | None = None


@dataclass(frozen=True)
class MassRange:
    minimum_tons: float | None
    maximum_tons: float | None
    include_minimum: bool = True
    include_maximum: bool = True

    def contains(self, mass_tons: float) -> bool:
        return (
            self.minimum_tons is None
            or mass_tons > self.minimum_tons
            or (self.include_minimum and mass_tons == self.minimum_tons)
        ) and (
            self.maximum_tons is None
            or mass_tons < self.maximum_tons
            or (self.include_maximum and mass_tons == self.maximum_tons)
        )


@dataclass(frozen=True)
class PhaseSpeedProfile:
    v1_cas_knots: float
    v2_cas_knots: float
    mach: float
    v1_cas_resolution_knots: float | None = None
    v2_cas_resolution_knots: float | None = None
    mach_resolution: float | None = None

    def __post_init__(self) -> None:
        for value in (self.v1_cas_knots, self.v2_cas_knots, self.mach):
            if not math.isfinite(value) or value <= 0.0:
                raise ValueError("APF speeds must be finite and positive")
        for resolution in (
            self.v1_cas_resolution_knots,
            self.v2_cas_resolution_knots,
            self.mach_resolution,
        ):
            if resolution is not None and (not math.isfinite(resolution) or resolution <= 0.0):
                raise ValueError("APF speed resolutions must be finite and positive")

    @property
    def low_cas_knots(self) -> float:
        return self.v1_cas_knots

    @property
    def high_cas_knots(self) -> float:
        return self.v2_cas_knots


@dataclass(frozen=True)
class AirlineProcedureData:
    opf_stem: str
    profiles: tuple[
        tuple[MassCategory, PhaseSpeedProfile, PhaseSpeedProfile, PhaseSpeedProfile], ...
    ]
    mass_ranges: tuple[tuple[MassCategory, MassRange], ...]
    ranges_selectable: bool
    provenance: Provenance

    def profile(self, category: MassCategory | str):
        selected = MassCategory(category)
        for item in self.profiles:
            if item[0] is selected:
                return item[1:]
        raise KeyError(selected.value)

    def mass_range(self, category: MassCategory | str) -> MassRange | None:
        selected = MassCategory(category)
        return dict(self.mass_ranges).get(selected)


@dataclass(frozen=True)
class SpeedScheduleResult:
    schedule: SpeedSchedule
    mass_category: MassCategory
    climb_crossover_altitude_feet: float
    descent_crossover_altitude_feet: float
    provenance: Provenance
    missing_bands: tuple[str, ...] = ()


def _public_source_id(path: Path) -> str:
    return path.name


def _parse_mass_range_headers(line: str) -> tuple[tuple[MassCategory, MassRange], ...]:
    """Parse both descriptive range headers and compact BADA ``LO=x to y`` headers."""
    upper = line.upper().replace(",", ".")
    compact = re.findall(
        r"\b(LO|AV|HI)\s*=\s*([0-9]+(?:\.[0-9]+)?|[-.]+)"
        r"\s+TO\s+([0-9]+(?:\.[0-9]+)?|[-.]+)",
        upper,
    )
    if compact:
        ranges = []
        for category_text, lower_text, upper_text in compact:
            lower = None if set(lower_text) <= {"-", "."} else float(lower_text)
            maximum = None if set(upper_text) <= {"-", "."} else float(upper_text)
            ranges.append((MassCategory(category_text), MassRange(lower, maximum)))
        return tuple(ranges)

    category = next((item for item in MassCategory if re.search(rf"\b{item.value}\b", upper)), None)
    if category is None or not any(word in upper for word in ("MASS", "TON")):
        return ()
    number = r"([0-9]+(?:\.[0-9]+)?)"
    equivalent = re.search(rf"(?:M\s*=|EQUIV(?:ALENT)?\s*)\s*{number}", upper)
    if equivalent:
        value = float(equivalent.group(1))
        return ((category, MassRange(value, value)),)
    bounded = re.search(rf"{number}\s*(<=|<)\s*M\s*(<=|<)\s*{number}", upper)
    if bounded:
        return (
            (
                category,
                MassRange(
                    float(bounded.group(1)),
                    float(bounded.group(4)),
                    bounded.group(2) == "<=",
                    bounded.group(3) == "<=",
                ),
            ),
        )
    low = re.search(rf"M\s*(<=|<)\s*{number}", upper)
    if low:
        return ((category, MassRange(None, float(low.group(2)), True, low.group(1) == "<=")),)
    high = re.search(rf"{number}\s*(<=|<)\s*M", upper)
    if high:
        return ((category, MassRange(float(high.group(1)), None, high.group(2) == "<=", True)),)
    return ()


def _ranges_are_selectable(ranges: Mapping[MassCategory, MassRange]) -> bool:
    """Return whether ranges form one complete, non-overlapping mass partition."""
    if set(ranges) != set(MassCategory):
        return False
    ordered = sorted(
        ranges.values(),
        key=lambda item: float("-inf") if item.minimum_tons is None else item.minimum_tons,
    )
    if ordered[0].minimum_tons is not None or ordered[-1].maximum_tons is not None:
        return False
    for item in ordered:
        if (
            item.minimum_tons is not None
            and item.maximum_tons is not None
            and item.minimum_tons > item.maximum_tons
        ):
            return False
    for left, right in zip(ordered, ordered[1:]):
        if left.maximum_tons is None or right.minimum_tons is None:
            return False
        if left.maximum_tons != right.minimum_tons:
            return False
        if left.include_maximum == right.include_minimum:
            return False
    return True


def _numeric_token_resolution(token: str, *, factor: float = 1.0) -> float:
    normalized = token.replace(",", ".").lower()
    mantissa, _, exponent = normalized.partition("e")
    decimals = len(mantissa.rsplit(".", 1)[1]) if "." in mantissa else 0
    return 10.0 ** ((int(exponent) if exponent else 0) - decimals) * abs(factor)


def _mass_record(fields: list[str], line_number: int):
    category_indexes = [
        index for index, field in enumerate(fields) if field in MassCategory._value2member_map_
    ]
    for index in category_indexes:
        # CD, at least one version token, optional engine token, category, then fixed tail.
        if index < 2 or len(fields) - index - 1 != 14 or fields[-1] != "/":
            continue
        tail = fields[index + 1 :]
        try:
            speed_tokens = tuple(tail[:9])
            speeds = tuple(float(value) for value in speed_tokens)
            speed_resolutions = tuple(_numeric_token_resolution(value) for value in speed_tokens)
            tuple(float(value) for value in tail[9:12])
        except ValueError as exc:
            raise ValueError(f"non-numeric APF value at line {line_number}") from exc
        if any(not math.isfinite(value) or value <= 0.0 for value in speeds):
            raise ValueError(f"APF speeds must be finite and positive at line {line_number}")
        return MassCategory(fields[index]), speeds, speed_resolutions, tail[12]
    return None


def parse_airline_procedure_file(
    path: str | Path, *, expected_opf_stem: str | None = None
) -> AirlineProcedureData:
    """Parse BADA 3 APF 17/18-token mass records and declared mass ranges."""
    file_path = Path(path).expanduser().resolve()
    records: dict[MassCategory, tuple[PhaseSpeedProfile, ...]] = {}
    mass_ranges: dict[MassCategory, MassRange] = {}
    stems = set()
    try:
        payload = file_path.read_bytes()
        text = payload.decode("ascii", errors="strict")
    except (OSError, UnicodeError) as exc:
        raise ValueError(f"cannot read APF file {file_path.name}: {exc}") from exc
    lines = text.splitlines()
    file_sha256 = hashlib.sha256(payload).hexdigest()

    for line_number, line in enumerate(lines, 1):
        for category, mass_range in _parse_mass_range_headers(line):
            mass_ranges[category] = mass_range
        if not line.lstrip().startswith("CD"):
            continue
        fields = line.split()
        parsed = _mass_record(fields, line_number)
        if parsed is None:
            # Company/header CD records have no LO/AV/HI token and are intentionally skipped.
            if not any(field in MassCategory._value2member_map_ for field in fields):
                continue
            raise ValueError(f"malformed APF mass record at line {line_number}")
        category, values, resolutions, stem = parsed
        if category in records:
            raise ValueError(f"duplicate APF mass category {category.value}")
        climb = PhaseSpeedProfile(
            values[0], values[1], values[2] / 100.0,
            resolutions[0], resolutions[1], resolutions[2] / 100.0,
        )
        cruise = PhaseSpeedProfile(
            values[3], values[4], values[5] / 100.0,
            resolutions[3], resolutions[4], resolutions[5] / 100.0,
        )
        descent = PhaseSpeedProfile(
            values[8], values[7], values[6] / 100.0,
            resolutions[8], resolutions[7], resolutions[6] / 100.0,
        )
        records[category] = (climb, cruise, descent)
        stems.add(stem)

    required = set(MassCategory)
    if set(records) != required:
        missing = ", ".join(sorted(category.value for category in required - set(records)))
        raise ValueError(
            f"APF must contain exactly one LO/AV/HI record; missing: {missing or 'none'}"
        )
    if len(stems) != 1:
        raise ValueError("APF mass records reference inconsistent OPF stems")
    stem = stems.pop()
    expected = Path(expected_opf_stem).stem if expected_opf_stem else file_path.stem
    if stem != expected:
        raise ValueError(f"APF references OPF stem {stem!r}, expected {expected!r}")
    profiles = tuple((category, *records[category]) for category in MassCategory)
    ranges = tuple(
        (category, mass_ranges[category]) for category in MassCategory if category in mass_ranges
    )
    return AirlineProcedureData(
        stem,
        profiles,
        ranges,
        _ranges_are_selectable(mass_ranges),
        Provenance(
            "bada3-apf",
            _public_source_id(file_path),
            logical_id=_public_source_id(file_path),
            sha256=file_sha256,
            generator_version=APF_GENERATOR_VERSION,
        ),
    )


def _select_mass_category(
    procedure: AirlineProcedureData, current_mass_tons: float | None
) -> tuple[MassCategory, str | None]:
    if (
        not procedure.ranges_selectable
        or current_mass_tons is None
        or not math.isfinite(current_mass_tons)
        or current_mass_tons <= 0.0
    ):
        return MassCategory.AV, "apf-mass-range-unavailable"
    matches = [
        category
        for category, mass_range in procedure.mass_ranges
        if mass_range.contains(current_mass_tons)
    ]
    if len(matches) == 1:
        return matches[0], None
    return MassCategory.AV, "apf-mass-range-ambiguous"


def _crossover_altitude_feet(cas_knots: float, mach: float) -> float:
    sea_level_sound = math.sqrt(GAMMA * R_AIR * STANDARD_SEA_LEVEL_TEMPERATURE_K)
    cas = cas_knots * KNOTS_TO_METERS_PER_SECOND
    delta = (
        (1.0 + (GAMMA - 1.0) * 0.5 * (cas / sea_level_sound) ** 2) ** (GAMMA / (GAMMA - 1.0)) - 1.0
    ) / ((1.0 + (GAMMA - 1.0) * 0.5 * mach**2) ** (GAMMA / (GAMMA - 1.0)) - 1.0)
    theta = delta ** (_TROPOSPHERIC_LAPSE_RATE_K_PER_M * R_AIR / G0)
    return max(
        0.0,
        STANDARD_SEA_LEVEL_TEMPERATURE_K
        / (FEET_TO_METERS * _TROPOSPHERIC_LAPSE_RATE_K_PER_M)
        * (1.0 - theta),
    )


def _fallback_profile() -> tuple[PhaseSpeedProfile, PhaseSpeedProfile, PhaseSpeedProfile]:
    return (
        PhaseSpeedProfile(250.0, 300.0, 0.78),
        PhaseSpeedProfile(250.0, 300.0, 0.78),
        PhaseSpeedProfile(250.0, 280.0, 0.78),
    )


def _configured_band_target(
    band_id: str,
    provenance: Provenance,
    band_speeds_knots: Mapping[str, Mapping[str, object]] | None,
) -> SpeedTarget:
    config = band_speeds_knots.get(band_id) if band_speeds_knots is not None else None
    if config is not None:
        ambiguous = {"stall_speed_knots", "gpf_increment_knots"} & set(config)
        if ambiguous:
            reason = f"AMBIGUOUS_LOW_ALTITUDE_RULE_INPUT:{band_id}"
        else:
            target = config.get("target_cas_knots")
            source_role = config.get("source_role")
            ruleset_id = config.get("ruleset_id")
            synthetic = (
                source_role == SYNTHETIC_SOURCE_ROLE
                and isinstance(ruleset_id, str) and bool(ruleset_id)
            )
            production = (
                source_role == "runtime-authority"
                and ruleset_id == REQUIRED_GPF_LOGICAL_ID
                and config.get("ruleset_family") == REQUIRED_GPF_FAMILY
                and config.get("ruleset_version") == REQUIRED_GPF_VERSION
                and isinstance(config.get("source_sha256"), str)
                and len(config["source_sha256"]) == 64
                and isinstance(config.get("parser_version"), str)
                and bool(config["parser_version"])
                and isinstance(config.get("source_authority"), str)
                and bool(config["source_authority"])
            )
            if target is not None and math.isfinite(target) and target > 0.0 and (synthetic or production):
                return SpeedTarget(
                    "CAS", target, "synthetic-fixture" if synthetic else "bada3-gpf",
                    band=band_id, source_logical_id=ruleset_id,
                    source_sha256=config.get("source_sha256"),
                    source_generator_version=config.get("parser_version"),
                    source_role=source_role, ruleset_id=ruleset_id,
                    ruleset_family=config.get("ruleset_family"),
                    ruleset_version=config.get("ruleset_version"),
                )
            reason = f"INVALID_EXPLICIT_LOW_ALTITUDE_TARGET:{band_id}"
    else:
        reason = BADA_GPF_RULES_UNAVAILABLE
    return SpeedTarget(
        "UNAVAILABLE", None, "bada3-gpf", reason, band_id,
        REQUIRED_GPF_LOGICAL_ID, None, None, "runtime-authority",
        REQUIRED_GPF_LOGICAL_ID, REQUIRED_GPF_FAMILY, REQUIRED_GPF_VERSION,
    )


def _jet_constraints(
    climb: PhaseSpeedProfile,
    descent: PhaseSpeedProfile,
    provenance: Provenance,
    band_speeds_knots: Mapping[str, Mapping[str, object]] | None,
    climb_crossover_feet: float,
    descent_crossover_feet: float,
) -> tuple[SpeedConstraint, ...]:
    source = provenance.source
    constraints: list[SpeedConstraint] = []
    low_bands = (
        ("climb", "climb-below-1500", 0.0, 1500.0, climb),
        ("climb", "climb-1500-3000", 1500.0, 3000.0, climb),
        ("climb", "climb-3000-4000", 3000.0, 4000.0, climb),
        ("climb", "climb-4000-5000", 4000.0, 5000.0, climb),
        ("climb", "climb-5000-6000", 5000.0, 6000.0, climb),
        ("descent", "descent-below-1000", 0.0, 1000.0, descent),
        ("descent", "descent-1000-1500", 1000.0, 1500.0, descent),
        ("descent", "descent-1500-2000", 1500.0, 2000.0, descent),
        ("descent", "descent-2000-3000", 2000.0, 3000.0, descent),
    )
    for phase, band_id, minimum, maximum, profile in low_bands:
        constraints.append(
            SpeedConstraint(
                _configured_band_target(band_id, provenance, band_speeds_knots),
                minimum,
                maximum,
                (phase,),
                30,
            )
        )

    fixed_bands = (
        ("climb", 6000.0, 10000.0, min(climb.v1_cas_knots, 250.0)),
        ("descent", 3000.0, 6000.0, min(descent.v1_cas_knots, 220.0)),
        ("descent", 6000.0, 10000.0, min(descent.v1_cas_knots, 250.0)),
    )
    for phase, minimum, maximum, value in fixed_bands:
        constraints.append(
            SpeedConstraint(
                SpeedTarget(
                    "CAS",
                    value,
                    source,
                    source_logical_id=provenance.logical_id,
                    source_sha256=provenance.sha256,
                    source_generator_version=provenance.generator_version,
                    source_role="apf",
                ),
                minimum,
                maximum,
                (phase,),
                20,
            )
        )
    for phase, profile, crossover in (
        ("climb", climb, climb_crossover_feet),
        ("descent", descent, descent_crossover_feet),
    ):
        if crossover > 10000.0:
            constraints.append(
                SpeedConstraint(
                    SpeedTarget(
                        "CAS",
                        profile.v2_cas_knots,
                        source,
                        source_logical_id=provenance.logical_id,
                        source_sha256=provenance.sha256,
                        source_generator_version=provenance.generator_version,
                        source_role="apf",
                    ),
                    10000.0,
                    crossover,
                    (phase,),
                    20,
                )
            )
    return tuple(constraints)


def build_speed_schedule(
    procedure: AirlineProcedureData | None,
    *,
    current_mass: float | None = None,
    reference_mass: float | None = None,
    minimum_mass: float | None = None,
    maximum_mass: float | None = None,
    mass_category: MassCategory | str | None = None,
    fallback_reason: str | None = None,
    engine_type: str = "JET",
    arpm_band_speeds_knots: Mapping[str, Mapping[str, object]] | None = None,
    gpf_data: BadaGpfData | None = None,
    opf_stall_speeds_knots: Mapping[str, float] | None = None,
) -> SpeedScheduleResult:
    """Build an ARPM schedule; legacy OPF mass arguments are intentionally ignored."""
    del reference_mass, minimum_mass, maximum_mass
    selection_reason = None
    if mass_category is not None:
        category = MassCategory(mass_category)
    elif procedure is not None:
        category, selection_reason = _select_mass_category(procedure, current_mass)
    else:
        category = MassCategory.AV
        selection_reason = "apf-unavailable-default-av"

    if gpf_data is not None and arpm_band_speeds_knots is not None:
        raise ValueError("GPF authority and synthetic low-altitude fixtures are mutually exclusive")
    if gpf_data is not None:
        if opf_stall_speeds_knots is None:
            raise ValueError("production GPF rules require OPF stall speeds")
        generated = {}
        for band_id, rule in gpf_data.rules.items():
            stall = opf_stall_speeds_knots.get(rule.opf_configuration)
            if stall is None or not math.isfinite(stall) or stall <= 0.0:
                raise ValueError(
                    f"OPF stall speed unavailable for GPF configuration {rule.opf_configuration}"
                )
            generated[band_id] = {
                "target_cas_knots": stall + rule.increment_knots,
                "source_role": gpf_data.provenance.source_role,
                "ruleset_id": gpf_data.provenance.logical_id,
                "ruleset_family": gpf_data.provenance.family,
                "ruleset_version": gpf_data.provenance.version,
                "source_sha256": gpf_data.provenance.sha256,
                "parser_version": gpf_data.provenance.parser_version,
                "source_authority": gpf_data.provenance.source_authority,
            }
        arpm_band_speeds_knots = generated

    if procedure is None:
        reason = fallback_reason or "apf-unavailable"
        message = f"using generic BADA 3 speed schedule: {reason}"
        warnings.warn(message, RuntimeWarning, stacklevel=2)
        provenance = Provenance(
            "generic-bada3-fallback",
            reason=reason,
            warning=message,
            logical_id=FALLBACK_RULESET_ID,
            generator_version=APF_GENERATOR_VERSION,
        )
        climb, cruise, descent = _fallback_profile()
    else:
        provenance = procedure.provenance
        climb, cruise, descent = procedure.profile(category)
        if selection_reason:
            message = f"defaulting APF mass category to AV: {selection_reason}"
            warnings.warn(message, RuntimeWarning, stacklevel=2)
            provenance = Provenance(
                provenance.source,
                provenance.path,
                selection_reason,
                message,
                provenance.logical_id,
                provenance.sha256,
                provenance.generator_version,
            )

    climb_cross = _crossover_altitude_feet(climb.v2_cas_knots, climb.mach)
    descent_cross = _crossover_altitude_feet(descent.v2_cas_knots, descent.mach)
    targets = {
        "climb": SpeedTarget(
            "MACH",
            climb.mach,
            provenance.source,
            provenance.reason,
            source_logical_id=provenance.logical_id,
            source_sha256=provenance.sha256,
            source_generator_version=provenance.generator_version,
            source_role="apf",
        ),
        "climb-CAS": SpeedTarget(
            "CAS",
            climb.v2_cas_knots,
            provenance.source,
            provenance.reason,
            source_logical_id=provenance.logical_id,
            source_sha256=provenance.sha256,
            source_generator_version=provenance.generator_version,
            source_role="apf",
        ),
        "cruise": SpeedTarget(
            "MACH",
            cruise.mach,
            provenance.source,
            provenance.reason,
            source_logical_id=provenance.logical_id,
            source_sha256=provenance.sha256,
            source_generator_version=provenance.generator_version,
            source_role="apf",
        ),
        "cruise-CAS": SpeedTarget(
            "CAS",
            cruise.v2_cas_knots,
            provenance.source,
            provenance.reason,
            source_logical_id=provenance.logical_id,
            source_sha256=provenance.sha256,
            source_generator_version=provenance.generator_version,
            source_role="apf",
        ),
        "descent": SpeedTarget(
            "MACH",
            descent.mach,
            provenance.source,
            provenance.reason,
            source_logical_id=provenance.logical_id,
            source_sha256=provenance.sha256,
            source_generator_version=provenance.generator_version,
            source_role="apf",
        ),
        "descent-CAS": SpeedTarget(
            "CAS",
            descent.v2_cas_knots,
            provenance.source,
            provenance.reason,
            source_logical_id=provenance.logical_id,
            source_sha256=provenance.sha256,
            source_generator_version=provenance.generator_version,
            source_role="apf",
        ),
    }
    engine = engine_type.upper()
    if engine == "JET":
        constraints = _jet_constraints(
            climb,
            descent,
            provenance,
            arpm_band_speeds_knots,
            climb_cross,
            descent_cross,
        )
    else:
        reason = f"arpm-engine-type-unsupported:{engine.lower()}"
        warnings.warn(reason, RuntimeWarning, stacklevel=2)
        provenance = Provenance(
            "arpm-unavailable",
            provenance.path,
            reason,
            reason,
            provenance.logical_id,
            provenance.sha256,
            provenance.generator_version,
        )
        constraints = ()
        targets = {
            phase: SpeedTarget(
                "UNAVAILABLE",
                None,
                provenance.source,
                reason,
                phase,
                provenance.logical_id,
                provenance.sha256,
                provenance.generator_version,
            )
            for phase in ("climb", "cruise", "descent")
        }
    schedule = SpeedSchedule(
        phase_targets=targets,
        crossover_altitude_feet=climb_cross,
        crossover_altitudes_feet={"climb": climb_cross, "descent": descent_cross},
        constraints=constraints,
    )
    missing_bands = tuple(
        constraint.target.band
        for constraint in constraints
        if constraint.target.mode == "UNAVAILABLE" and constraint.target.band is not None
    )
    return SpeedScheduleResult(
        schedule, category, climb_cross, descent_cross, provenance, missing_bands
    )


def load_airline_procedure_schedule(
    apf_path: str | Path,
    *,
    expected_opf_stem: str | None = None,
    **schedule_options,
) -> SpeedScheduleResult:
    """Load an APF and return a schedule with machine-readable fallback reasons."""
    path = Path(apf_path).expanduser()
    if not path.exists():
        return build_speed_schedule(None, fallback_reason="apf-missing", **schedule_options)
    try:
        procedure = parse_airline_procedure_file(path, expected_opf_stem=expected_opf_stem)
    except ValueError as exc:
        reason = (
            "apf-unreadable" if str(exc).startswith("cannot read APF file") else "apf-parse-error"
        )
        return build_speed_schedule(None, fallback_reason=reason, **schedule_options)
    return build_speed_schedule(procedure, **schedule_options)

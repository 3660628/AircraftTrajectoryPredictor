"""Strict, local-only parsers for BADA PTD/PTF acceptance evidence."""

from __future__ import annotations

import math
import os
import re
import stat
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path


class BadaTableParseError(ValueError):
    """Base error for malformed BADA table evidence."""


class MalformedRowError(BadaTableParseError):
    """A row contains a token that cannot be interpreted."""


class RowWidthError(BadaTableParseError):
    """A row has a different width than the table contract."""


@dataclass(frozen=True)
class Quantity:
    value: float
    unit: str
    resolution: float


@dataclass(frozen=True)
class SourceExpectation:
    logical_filename: str
    version: str
    sha256: str
    trusted_root: Path


@dataclass(frozen=True)
class TrustedBadaEvidence:
    logical_filename: str
    version: str | None
    sha256: str
    trusted_root: Path | None = field(repr=False)
    reported_version: str
    verified: bool


# Compatibility name for callers that only need to inspect evidence metadata.
SourceEvidence = TrustedBadaEvidence


@dataclass(frozen=True)
class PtdRecord:
    mass_category: str
    section: str
    fl: Quantity
    temperature: Quantity
    pressure: Quantity
    density: Quantity
    speed_of_sound: Quantity
    tas: Quantity
    cas: Quantity
    mach: Quantity
    mass: Quantity
    thrust: Quantity
    drag: Quantity
    fuel: Quantity
    esf: Quantity
    roc_rod: Quantity
    tdc: Quantity
    pwc: Quantity | None
    gamma: Quantity | None


@dataclass(frozen=True)
class PtdTable:
    aircraft: str
    records: tuple[PtdRecord, ...]
    evidence: TrustedBadaEvidence


@dataclass(frozen=True)
class CruiseRecord:
    tas: Quantity
    fuel_low: Quantity
    fuel_nominal: Quantity
    fuel_high: Quantity


@dataclass(frozen=True)
class ClimbRecord:
    tas: Quantity
    roc_low: Quantity | None
    roc_nominal: Quantity | None
    roc_high: Quantity | None
    fuel: Quantity | None


@dataclass(frozen=True)
class DescentRecord:
    tas: Quantity
    rod_low: Quantity | None
    rod_nominal: Quantity | None
    rod_high: Quantity | None
    fuel: Quantity | None


@dataclass(frozen=True)
class PtfRecord:
    fl: Quantity
    cruise: CruiseRecord | None
    climb: ClimbRecord | None
    descent: DescentRecord | None


@dataclass(frozen=True)
class PtfTable:
    aircraft: str
    records: tuple[PtfRecord, ...]
    evidence: TrustedBadaEvidence


_VERSION = re.compile(r"BADA\s+VERSION\s*:\s*(\S+)", re.IGNORECASE)
_AIRCRAFT = re.compile(r"AIRCRAFT\s*:\s*(\S+)", re.IGNORECASE)
_SECTION = re.compile(
    r"^(?:\[MASS\s+(LOW|NOMINAL|HIGH)\s+(CLIMBS|DESCENTS)\]|"
    r"(LOW|MEDIUM|NOMINAL|HIGH)\s+MASS\s+(CLIMBS|DESCENTS))$",
    re.IGNORECASE,
)

_PTD_UNITS = (
    "FL",
    "K",
    "Pa",
    "kg/m^3",
    "m/s",
    "m/s",
    "m/s",
    "1",
    "kg",
    "N",
    "N",
    "kg/min",
    "1",
    "m/s",
    "1",
    "1",
    "deg",
)
_PTF_HEADER = (
    "FL",
    "cruise_tas",
    "cruise_fuel_low",
    "cruise_fuel_nominal",
    "cruise_fuel_high",
    "climb_tas",
    "climb_roc_low",
    "climb_roc_nominal",
    "climb_roc_high",
    "climb_fuel",
    "descent_tas",
    "descent_rod_low",
    "descent_rod_nominal",
    "descent_rod_high",
    "descent_fuel",
)


def _reject_symlinks(root: Path, source: Path) -> tuple[Path, Path]:
    root = root.expanduser().absolute()
    source = source.expanduser().absolute()
    try:
        root_mode = os.lstat(root).st_mode
    except FileNotFoundError:
        raise
    if stat.S_ISLNK(root_mode):
        raise ValueError("trusted_root must not be a symlink")
    resolved_root = root.resolve(strict=True)
    if not resolved_root.is_dir():
        raise NotADirectoryError(resolved_root)
    try:
        relative = source.relative_to(root)
    except ValueError as exc:
        raise ValueError("source must be beneath trusted_root") from exc
    current = root
    for component in relative.parts:
        current = current / component
        mode = os.lstat(current).st_mode
        if stat.S_ISLNK(mode):
            raise ValueError(f"symlinks are not allowed in trusted evidence paths: {current}")
    resolved_source = source.resolve(strict=True)
    try:
        resolved_source.relative_to(resolved_root)
    except ValueError as exc:
        raise ValueError("source escapes trusted_root") from exc
    if stat.S_ISLNK(os.lstat(resolved_source).st_mode) or not resolved_source.is_file():
        raise ValueError("source must be a regular non-symlink file")
    return resolved_root, resolved_source


def _read(
    path: str | Path, suffix: str, expectation: SourceExpectation | None
) -> tuple[list[str], TrustedBadaEvidence]:
    source = Path(path)
    if expectation is None and source.exists() and (
        not source.is_file() or source.is_symlink()
    ):
        raise ValueError("source must be a regular file")
    if source.suffix.upper() != suffix:
        raise ValueError(f"expected an explicit {suffix} path")
    trusted_root: Path | None = None
    if expectation is None:
        if not source.exists():
            raise FileNotFoundError(source)
        source = source.resolve(strict=True)
    else:
        trusted_root, source = _reject_symlinks(Path(expectation.trusted_root), source)
    data = source.read_bytes()
    try:
        lines = data.decode("ascii").splitlines()
    except UnicodeDecodeError as exc:
        raise BadaTableParseError("table must be ASCII text") from exc
    reported_version = _metadata(lines, _VERSION, "version", required=False) or "unspecified"
    fingerprint = sha256(data).hexdigest()
    if expectation is not None:
        if source.name != expectation.logical_filename:
            raise ValueError("logical filename does not match trusted expectation")
        if fingerprint.lower() != expectation.sha256.lower():
            raise ValueError("SHA-256 does not match trusted expectation")
        if reported_version != expectation.version:
            raise ValueError("reported version does not match trusted expectation")
    evidence = TrustedBadaEvidence(
        source.name,
        expectation.version if expectation is not None else None,
        fingerprint,
        trusted_root,
        reported_version,
        expectation is not None,
    )
    return lines, evidence


def _metadata(
    lines: list[str], pattern: re.Pattern[str], name: str, *, required: bool = True
) -> str | None:
    for line in lines:
        match = pattern.search(line)
        if match:
            return match.group(1)
    if required:
        raise BadaTableParseError(f"missing {name} metadata")
    return None


def _quantity(token: str, unit: str, *, sign: int = 1) -> Quantity:
    if token in {"-", "--"}:
        raise MalformedRowError("blank token is not valid in this field")
    try:
        value = float(token) * sign
    except ValueError as exc:
        raise MalformedRowError("non-numeric table token") from exc
    if not math.isfinite(value):
        raise MalformedRowError("non-finite table token")
    mantissa = token.lower().split("e", 1)[0]
    exponent = int(token.lower().split("e", 1)[1]) if "e" in token.lower() else 0
    decimals = len(mantissa.rsplit(".", 1)[1]) if "." in mantissa else 0
    return Quantity(value, unit, 10.0 ** (exponent - decimals))


def _optional(token: str, unit: str, *, sign: int = 1) -> Quantity | None:
    return None if token in {"-", "--"} else _quantity(token, unit, sign=sign)


def _converted(token: str, unit: str, factor: float) -> Quantity:
    source = _quantity(token, unit)
    return Quantity(source.value * factor, unit, source.resolution * factor)


def parse_ptd(path: str | Path, expectation: SourceExpectation) -> PtdTable:
    lines, evidence = _read(path, ".PTD", expectation)
    return _parse_ptd_lines(lines, evidence)


def _parse_ptd_lines(lines: list[str], evidence: TrustedBadaEvidence) -> PtdTable:
    aircraft = _metadata(lines, _AIRCRAFT, "aircraft", required=False)
    aircraft = aircraft or Path(evidence.logical_filename).stem.rstrip("_")
    records: list[PtdRecord] = []
    current: tuple[str, str] | None = None
    legacy_units = False
    for line_number, line in enumerate(lines, 1):
        stripped = line.strip()
        section = _SECTION.match(stripped)
        if section:
            mass = section.group(1) or section.group(3)
            phase = section.group(2) or section.group(4)
            current = ("NOMINAL" if mass.upper() == "MEDIUM" else mass.upper(), phase.upper())
            continue
        if stripped.startswith("FL"):
            legacy_units = (
                "TAS[kt]" in stripped and "ROC[fpm]" in stripped or "ROD[fpm]" in stripped
            )
            continue
        if not stripped or stripped.startswith("#") or set(stripped) == {"="}:
            continue
        tokens = stripped.split()
        if not tokens[0].lstrip("+-").replace(".", "", 1).isdigit():
            continue
        if current is None:
            raise MalformedRowError(f"data outside section at line {line_number}")
        if len(tokens) not in {16, 17}:
            raise RowWidthError(f"PTD row width at line {line_number}")
        if len(tokens) == 17:
            quantities = [
                _quantity(token, unit) for token, unit in zip(tokens, _PTD_UNITS, strict=True)
            ]
            if current[1] == "DESCENTS":
                q = quantities[13]
                quantities[13] = Quantity(-abs(q.value), q.unit, q.resolution)
            records.append(PtdRecord(current[0], current[1], *quantities))
            continue
        q = [_quantity(token, unit) for token, unit in zip(tokens, _PTD_UNITS[:16], strict=True)]
        if legacy_units:
            q[5] = _converted(tokens[5], "m/s", 0.5144444444444445)
            q[6] = _converted(tokens[6], "m/s", 0.5144444444444445)
            q[13] = _converted(tokens[13], "m/s", 0.00508)
        q[13] = Quantity(
            q[13].value if current[1] == "CLIMBS" else -abs(q[13].value), "m/s", q[13].resolution
        )
        records.append(
            PtdRecord(
                current[0],
                current[1],
                *q[:15],
                q[15] if current[1] == "CLIMBS" else None,
                q[15] if current[1] == "DESCENTS" else None,
            )
        )
    if not records:
        raise BadaTableParseError("PTD contains no records")
    return PtdTable(aircraft, tuple(records), evidence)


def _phase_present(tokens: list[str]) -> bool:
    return any(token not in {"-", "--"} for token in tokens)


def parse_ptf(path: str | Path, expectation: SourceExpectation) -> PtfTable:
    lines, evidence = _read(path, ".PTF", expectation)
    return _parse_ptf_lines(lines, evidence)


def _parse_ptf_lines(lines: list[str], evidence: TrustedBadaEvidence) -> PtfTable:
    aircraft = _metadata(lines, _AIRCRAFT, "aircraft", required=False)
    if aircraft is None:
        for line in lines:
            if line.strip().lower().startswith("ac/type:"):
                aircraft = line.split(":", 1)[1].strip().rstrip("_")
                break
    aircraft = aircraft or Path(evidence.logical_filename).stem.rstrip("_")
    records: list[PtfRecord] = []
    saw_header = False
    for line_number, line in enumerate(lines, 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        first_group = stripped.split("|", 1)[0].strip()
        if "|" in stripped and (not first_group or first_group.replace(".", "", 1).isdigit()):
            if not first_group:
                continue
            groups = [group.split() for group in stripped.split("|")]
            flat_width = sum(len(group) for group in groups)
            if len(groups) != 4 or flat_width not in {9, 13}:
                raise RowWidthError(f"PTF row width at line {line_number}")
            fl_tokens, cruise_tokens, climb_tokens, descent_tokens = groups
            fl = _quantity(fl_tokens[0], "FL")
            cruise = (
                None
                if not cruise_tokens
                else CruiseRecord(
                    _converted(cruise_tokens[0], "m/s", 0.5144444444444445),
                    *(_quantity(token, "kg/min") for token in cruise_tokens[1:]),
                )
            )
            climb = (
                None
                if not climb_tokens
                else ClimbRecord(
                    _converted(climb_tokens[0], "m/s", 0.5144444444444445),
                    *(_converted(token, "m/s", 0.00508) for token in climb_tokens[1:4]),
                    _quantity(climb_tokens[4], "kg/min"),
                )
            )
            descent = (
                None
                if not descent_tokens
                else DescentRecord(
                    _converted(descent_tokens[0], "m/s", 0.5144444444444445),
                    None,
                    Quantity(
                        -abs(_converted(descent_tokens[1], "m/s", 0.00508).value),
                        "m/s",
                        _converted(descent_tokens[1], "m/s", 0.00508).resolution,
                    ),
                    None,
                    _quantity(descent_tokens[2], "kg/min"),
                )
            )
            records.append(PtfRecord(fl, cruise, climb, descent))
            saw_header = True
            continue
        if set(stripped) == {"="}:
            continue
        tokens = stripped.split()
        if tokens[0].upper() == "FL":
            if tuple(tokens) == _PTF_HEADER:
                saw_header = True
            elif "|" not in stripped:
                raise RowWidthError(f"unsupported PTF header at line {line_number}")
            continue
        if not saw_header:
            continue
        if len(tokens) != len(_PTF_HEADER):
            raise RowWidthError(f"PTF row width at line {line_number}")
        cruise_tokens, climb_tokens, descent_tokens = tokens[1:5], tokens[5:10], tokens[10:15]
        cruise = None
        if _phase_present(cruise_tokens):
            values = [
                _optional(token, unit)
                for token, unit in zip(
                    cruise_tokens, ("m/s", "kg/min", "kg/min", "kg/min"), strict=True
                )
            ]
            if any(value is None for value in values):
                raise MalformedRowError(f"partial cruise row at line {line_number}")
            cruise = CruiseRecord(*values)  # type: ignore[arg-type]
        climb = None
        if _phase_present(climb_tokens):
            climb = ClimbRecord(
                _quantity(climb_tokens[0], "m/s"),
                _optional(climb_tokens[1], "m/s"),
                _optional(climb_tokens[2], "m/s"),
                _optional(climb_tokens[3], "m/s"),
                _optional(climb_tokens[4], "kg/min"),
            )
        descent = None
        if _phase_present(descent_tokens):
            descent = DescentRecord(
                _quantity(descent_tokens[0], "m/s"),
                _optional(descent_tokens[1], "m/s", sign=-1),
                _optional(descent_tokens[2], "m/s", sign=-1),
                _optional(descent_tokens[3], "m/s", sign=-1),
                _optional(descent_tokens[4], "kg/min"),
            )
        records.append(PtfRecord(_quantity(tokens[0], "FL"), cruise, climb, descent))
    if not records:
        raise BadaTableParseError("PTF contains no records")
    return PtfTable(aircraft, tuple(records), evidence)


def parse_ptd_unverified(path: str | Path) -> PtdTable:
    """Parse PTD structure without making scientific provenance claims."""
    lines, evidence = _read(path, ".PTD", None)
    return _parse_ptd_lines(lines, evidence)


def parse_ptf_unverified(path: str | Path) -> PtfTable:
    """Parse PTF structure without making scientific provenance claims."""
    lines, evidence = _read(path, ".PTF", None)
    return _parse_ptf_lines(lines, evidence)


def require_verified(table: PtdTable | PtfTable) -> None:
    """Reject structural-only evidence at an acceptance boundary."""
    if not table.evidence.verified:
        raise ValueError("scientific acceptance requires verified BADA evidence")

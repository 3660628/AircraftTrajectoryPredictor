"""Strict parser for the explicitly supported BADA 3.8.1 GPF subset.

The licensed file is never bundled.  This parser accepts only an auditable,
line-oriented subset whose records spell out the low-altitude stall increments.
Unknown production rules fail closed instead of being inferred.
"""
from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Mapping

GPF_PARSER_VERSION = "bada3-381-gpf-parser-v1"
GPF_LOGICAL_ID = "BADA.GPF"
GPF_FAMILY = "BADA3"
GPF_VERSION = "3.8.1"
GPF_SOURCE_ROLE = "runtime-authority"

SUPPORTED_BANDS = (
    "climb-below-1500",
    "climb-1500-3000",
    "climb-3000-4000",
    "climb-4000-5000",
    "climb-5000-6000",
    "descent-below-1000",
    "descent-1000-1500",
    "descent-1500-2000",
    "descent-2000-3000",
)


class BadaGpfError(ValueError):
    """Base class for typed fail-closed GPF failures."""


class BadaGpfSourceError(BadaGpfError):
    """The supplied source identity or frozen bytes are not authoritative."""


class BadaGpfParseError(BadaGpfError):
    """The GPF bytes do not satisfy the supported explicit grammar."""


class BadaGpfRuleUnavailableError(BadaGpfError):
    """A production rule is absent or outside the supported grammar."""


@dataclass(frozen=True, slots=True)
class GpfProvenance:
    logical_id: str
    family: str
    version: str
    source_authority: str
    source_role: str
    sha256: str
    parser_version: str = GPF_PARSER_VERSION


@dataclass(frozen=True, slots=True)
class GpfLowAltitudeRule:
    opf_configuration: str
    increment_knots: float


@dataclass(frozen=True, slots=True)
class BadaGpfData:
    rules: Mapping[str, GpfLowAltitudeRule]
    provenance: GpfProvenance

    def __post_init__(self) -> None:
        object.__setattr__(self, "rules", MappingProxyType(dict(self.rules)))


def parse_bada_gpf_bytes(
    source_bytes: bytes,
    *,
    logical_id: str,
    family: str,
    version: str,
    source_authority: str,
    source_role: str,
    expected_sha256: str,
) -> BadaGpfData:
    """Parse frozen bytes using the minimal verified ``CD LOW_ALT ...`` grammar.

    Grammar: ``CD LOW_ALT <band-id> STALL_PLUS <OPF-config> <positive-knots> /``.  Comments
    (``CC``), blank lines and the final ``FI /`` are allowed.  Every supported
    band must occur exactly once; every other data record is unsupported.
    """
    if not isinstance(source_bytes, bytes):
        raise TypeError("source_bytes must be bytes")
    if (logical_id, family.upper(), version, source_role) != (
        GPF_LOGICAL_ID, GPF_FAMILY, GPF_VERSION, GPF_SOURCE_ROLE
    ):
        raise BadaGpfSourceError(
            "GPF production authority must be BADA.GPF/BADA3/3.8.1/runtime-authority"
        )
    if not source_authority:
        raise BadaGpfSourceError("GPF source authority must be explicit")
    digest = hashlib.sha256(source_bytes).hexdigest()
    if not expected_sha256 or digest.lower() != expected_sha256.lower():
        raise BadaGpfSourceError("GPF SHA256 mismatch")
    try:
        text = source_bytes.decode("ascii", errors="strict")
    except UnicodeDecodeError as exc:
        raise BadaGpfParseError("BADA.GPF must contain strict ASCII only") from exc

    values: dict[str, GpfLowAltitudeRule] = {}
    saw_final = False
    for line_number, raw in enumerate(text.splitlines(), 1):
        if "\t" in raw:
            raise BadaGpfParseError(f"line {line_number}: tabs are not supported")
        line = raw.strip()
        if not line or line.startswith("CC"):
            continue
        if line == "FI /":
            if saw_final:
                raise BadaGpfParseError("duplicate FI record")
            saw_final = True
            continue
        if saw_final:
            raise BadaGpfParseError(f"line {line_number}: data follows FI record")
        fields = line.split()
        if len(fields) != 7 or fields[:2] != ["CD", "LOW_ALT"] or fields[3] != "STALL_PLUS" or fields[-1] != "/":
            raise BadaGpfRuleUnavailableError(
                f"line {line_number}: unsupported BADA 3.8.1 GPF production rule"
            )
        band = fields[2]
        if band not in SUPPORTED_BANDS:
            raise BadaGpfRuleUnavailableError(f"line {line_number}: unsupported low-altitude band {band!r}")
        if band in values:
            raise BadaGpfParseError(f"duplicate low-altitude band {band}")
        configuration = fields[4]
        if configuration not in {"CR", "IC", "TO", "AP", "LD"}:
            raise BadaGpfParseError(f"line {line_number}: invalid OPF configuration")
        try:
            increment = float(fields[5])
        except ValueError as exc:
            raise BadaGpfParseError(f"line {line_number}: invalid stall increment") from exc
        if not math.isfinite(increment) or increment <= 0.0:
            raise BadaGpfParseError(f"line {line_number}: stall increment must be finite and positive")
        values[band] = GpfLowAltitudeRule(configuration, increment)
    missing = tuple(band for band in SUPPORTED_BANDS if band not in values)
    if missing:
        raise BadaGpfRuleUnavailableError("missing supported GPF rules: " + ", ".join(missing))
    return BadaGpfData(
        values,
        GpfProvenance(
            GPF_LOGICAL_ID, GPF_FAMILY, GPF_VERSION, source_authority,
            GPF_SOURCE_ROLE, digest,
        ),
    )


def parse_bada_gpf_file(path: str | Path, **authority) -> BadaGpfData:
    file_path = Path(path)
    return parse_bada_gpf_bytes(file_path.read_bytes(), **authority)


def load_bada_gpf_from_registry(registry, source_id: str) -> BadaGpfData:
    """Bind exactly one registry-fingerprinted GPF from the 3.8.1 authority."""
    try:
        source = registry.select(source_id, GPF_FAMILY, GPF_VERSION)
    except KeyError as exc:
        raise BadaGpfSourceError("BADA3 3.8.1 GPF source is not registered") from exc
    if source.role != GPF_SOURCE_ROLE:
        raise BadaGpfSourceError("registered GPF source is not runtime authority")
    records = [
        item for item in registry.filesFor(source_id, GPF_FAMILY, GPF_VERSION)
        if item.kind == "GPF" and item.fileName.upper() == GPF_LOGICAL_ID
    ]
    if len(records) != 1:
        raise BadaGpfSourceError(f"runtime authority must register exactly one {GPF_LOGICAL_ID}")
    record = records[0]
    return parse_bada_gpf_file(
        source.root / record.relativePath, logical_id=GPF_LOGICAL_ID,
        family=source.family, version=source.version, source_authority=source.sourceId,
        source_role=source.role, expected_sha256=record.sha256,
    )

"""Strict, privacy-minimizing Mictronics ICAO24-to-typecode catalog loading."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from Home.Data.acquisition import AcquisitionError, extract_declared_zip, tree_digest

_ICAO24 = re.compile(r"^[0-9a-f]{6}$")
_TYPECODE = re.compile(r"^[A-Z0-9][A-Z0-9-]{1,7}$")
_LICENSE_SHA256 = "11a6d83734845ad09d809667aa219857a5b985b28c258a2eebf5677668a6bd3b"


class AircraftTypeCatalogError(ValueError):
    """Raised when aircraft metadata cannot be trusted or minimized safely."""


@dataclass(frozen=True)
class AircraftTypeCatalog:
    typecodes: dict[str, str]
    digest: str
    provenance: dict[str, Any]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_aircraft_type_catalog(
    source: dict[str, Any], raw_root: Path, private_raw: Path
) -> AircraftTypeCatalog:
    """Extract and strictly load only ICAO24 and typecode from a pinned indexedDB ZIP."""
    if source.get("license", {}).get("spdx") != "ODC-By-1.0":
        raise AircraftTypeCatalogError("aircraft catalog must declare ODC-By-1.0")
    archive = raw_root / source["include"][0]["path"]
    if not archive.is_file() or _sha256(archive) != source["include"][0]["sha256"]:
        raise AircraftTypeCatalogError("aircraft catalog archive digest mismatch")
    try:
        receipt = extract_declared_zip(source, archive, private_raw)
    except AcquisitionError as exc:
        raise AircraftTypeCatalogError(str(exc)) from exc
    extracted = private_raw / receipt["contentKey"]
    license_path = extracted / "LICENSE"
    if _sha256(license_path) != _LICENSE_SHA256:
        raise AircraftTypeCatalogError("embedded aircraft catalog LICENSE mismatch")
    try:
        value = json.loads((extracted / "aircrafts.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise AircraftTypeCatalogError("invalid aircrafts.json") from exc
    if not isinstance(value, dict):
        raise AircraftTypeCatalogError("aircrafts.json must be an object")
    typecodes: dict[str, str] = {}
    missing_typecode = 0
    for key, record in value.items():
        if not isinstance(key, str) or not _ICAO24.fullmatch(key.lower()):
            raise AircraftTypeCatalogError("aircrafts.json contains invalid ICAO24 key")
        icao24 = key.lower()
        if not isinstance(record, list) or len(record) < 2:
            raise AircraftTypeCatalogError("aircrafts.json contains invalid record")
        raw_typecode = record[1]
        if raw_typecode in (None, ""):
            missing_typecode += 1
            continue
        if not isinstance(raw_typecode, str):
            raise AircraftTypeCatalogError("aircrafts.json contains non-string typecode")
        typecode = raw_typecode.strip().upper()
        if not _TYPECODE.fullmatch(typecode):
            raise AircraftTypeCatalogError(
                f"aircrafts.json contains invalid typecode: {typecode!r}"
            )
        previous = typecodes.get(icao24)
        if previous is not None and previous != typecode:
            raise AircraftTypeCatalogError("aircrafts.json contains conflicting duplicate ICAO24")
        typecodes[icao24] = typecode
    aircrafts_digest = _sha256(extracted / "aircrafts.json")
    digest = hashlib.sha256(
        json.dumps(typecodes, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return AircraftTypeCatalog(
        typecodes=typecodes,
        digest=digest,
        provenance={
            "source": source["id"],
            "revision": source["revision"],
            "treeSha256": tree_digest(source["include"]),
            "archiveSha256": source["include"][0]["sha256"],
            "aircraftsJsonSha256": aircrafts_digest,
            "licenseSpdx": "ODC-By-1.0",
            "licenseSha256": _LICENSE_SHA256,
            "recordCount": len(value),
            "typedRecordCount": len(typecodes),
            "missingTypecodeCount": missing_typecode,
            "fieldsLoaded": ["icao24", "typecode"],
        },
    )

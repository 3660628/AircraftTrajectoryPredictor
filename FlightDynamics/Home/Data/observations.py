"""Metadata-only normalization for direct observational datasets."""

from __future__ import annotations

import hashlib
import json
import os
from collections import Counter
from pathlib import Path

from .acquisition import AcquisitionError, atomic_write

DEFAULT_LAKE_CAP_BYTES = 2 * 1024**3
LAKE_CAP_ENV = "AIRCRAFT_TRAJECTORY_OBSERVATION_LAKE_CAP_BYTES"


def observation_lake_cap(explicit: int | None = None) -> int:
    """Resolve the configurable lake budget; explicit values override the environment."""
    raw = explicit if explicit is not None else os.environ.get(LAKE_CAP_ENV, DEFAULT_LAKE_CAP_BYTES)
    try:
        cap = int(raw)
    except (TypeError, ValueError) as exc:
        raise AcquisitionError(f"invalid observation lake cap: {raw!r}") from exc
    if cap <= 0:
        raise AcquisitionError("observation lake cap must be positive")
    return cap


def directory_size(root: Path) -> int:
    return sum(p.stat().st_size for p in root.rglob("*") if p.is_file() and not p.is_symlink())


def enforce_lake_cap(root: Path, cap: int | None = None) -> int:
    cap = observation_lake_cap(cap)
    size = directory_size(root) if root.exists() else 0
    if size > cap:
        raise AcquisitionError(f"observation data lake exceeds configured {cap} bytes: {size}")
    return size


def inventory_binary_logs(source, raw: Path, normalized: Path) -> dict[str, object]:
    files = []
    groups: Counter[str] = Counter()
    for item in source["include"]:
        rel = str(item["path"])
        if "_log" not in rel:
            continue
        parts = Path(rel).parts
        category = parts[1] if len(parts) > 1 else "unknown"
        run = parts[2] if len(parts) > 2 else "unknown"
        groups[f"{category}/{run}"] += 1
        files.append({"path": rel, "size": item["size"], "sha256": item["sha256"]})
    result = {
        "schemaVersion": "1.0.0",
        "source": source["id"],
        "dataType": source["descriptor"]["dataType"],
        "evidenceGrade": "direct-observational",
        "automaticPass": False,
        "decoded": False,
        "decoderStatus": "preserved upstream tools; no decoding asserted",
        "rawLogicalPath": os.fspath(raw),
        "fileCount": len(files),
        "totalBytes": sum(i["size"] for i in files),
        "runGroups": dict(sorted(groups.items())),
        "files": files,
    }
    normalized.mkdir(parents=True, exist_ok=True)
    atomic_write(
        normalized / "binary-log-inventory.json",
        (json.dumps(result, indent=2, sort_keys=True) + "\n").encode(),
    )
    return result


def parquet_metadata(source, raw_file: Path, normalized: Path) -> dict[str, object]:
    try:
        import pyarrow.compute as pc
        import pyarrow.parquet as pq
    except ImportError as exc:
        raise AcquisitionError("pyarrow is required for Parquet metadata") from exc
    parquet = pq.ParquetFile(raw_file)
    columns = parquet.schema_arrow.names
    missing = {name: 0 for name in columns}
    time_min = time_max = None
    source_counts: Counter[str] = Counter()
    for batch in parquet.iter_batches(batch_size=262_144):
        for name in columns:
            missing[name] += batch.column(name).null_count
        if "ts" in columns:
            values = batch.column("ts")
            lo, hi = pc.min(values).as_py(), pc.max(values).as_py()
            time_min = lo if time_min is None or (lo is not None and lo < time_min) else time_min
            time_max = hi if time_max is None or (hi is not None and hi > time_max) else time_max
        if "src" in columns:
            counts = pc.value_counts(batch.column("src"))
            for row in counts.to_pylist():
                source_counts[str(row["values"])] += row["counts"]
    rows = parquet.metadata.num_rows
    result = {
        "schemaVersion": "1.0.0",
        "source": source["id"],
        "dataType": source["descriptor"]["dataType"],
        "evidenceGrade": "direct-observational",
        "automaticPass": False,
        "sparseDiffSemantics": True,
        "reconstruction": "sort by (hex, ts); reset from is_snapshot; forward-fill null fields per hex; honor is_removed; sparse null means unchanged",
        "rawLogicalPath": raw_file.name,
        "rawSha256": hashlib.sha256(raw_file.read_bytes()).hexdigest(),
        "rowCount": rows,
        "schema": str(parquet.schema_arrow),
        "timeMin": time_min.isoformat() if hasattr(time_min, "isoformat") else str(time_min),
        "timeMax": time_max.isoformat() if hasattr(time_max, "isoformat") else str(time_max),
        "sourceCounts": dict(sorted(source_counts.items())),
        "missingness": {
            name: {"nullCount": count, "fraction": count / rows if rows else None}
            for name, count in missing.items()
        },
    }
    normalized.mkdir(parents=True, exist_ok=True)
    atomic_write(
        normalized / "parquet-metadata.json",
        (json.dumps(result, indent=2, sort_keys=True) + "\n").encode(),
    )
    return result

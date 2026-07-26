#!/usr/bin/env python3
"""List, fetch, manifest, and verify immutable public observational evidence."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from Home.Data.acquisition import (
    AcquisitionError,
    fetch_source,
    load_catalog,
    tree_digest,
    verify_source,
)
from Home.Data.observations import enforce_lake_cap, inventory_binary_logs, parquet_metadata
from Home.security import ensure_private_directory, user_state_directory

DEFAULT_CATALOG = Path("docs/uas-public-data-sources.json")
DEFAULT_LAKE_CAP = 1_000_000_000


def state_root(path: Path | None) -> Path:
    return ensure_private_directory(
        path or user_state_directory() / "observation-data", explicit=path is not None
    )


def source_root(root: Path, source) -> Path:
    return (
        root / "raw" / str(source["id"]) / str(source["revision"]) / tree_digest(source["include"])
    )


def manifest(catalog, root):
    entries = []
    for source in catalog["sources"]:
        path = source_root(root, source)
        receipt = None
        if path.exists():
            receipt = verify_source(source, path)
        entries.append(
            {
                "id": source["id"],
                "revision": source["revision"],
                "treeSha256": tree_digest(source["include"]),
                "download": source["download"],
                "present": path.exists(),
                "receipt": receipt,
            }
        )
    return {"schemaVersion": "1.0.0", "catalogId": catalog["catalogId"], "sources": entries}


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("command", choices=("list", "fetch", "manifest", "verify", "normalize"))
    p.add_argument("--project-root", type=Path, default=Path.cwd())
    p.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    p.add_argument("--state-root", type=Path)
    p.add_argument("--source", action="append", default=[])
    return p


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        project = args.project_root.expanduser().resolve(strict=True)
        catalog_path = args.catalog if args.catalog.is_absolute() else project / args.catalog
        catalog = load_catalog(catalog_path)
        root = state_root(args.state_root)
        selected = set(args.source)
        known = {s["id"] for s in catalog["sources"]}
        if selected - known:
            raise AcquisitionError("unknown source id(s): " + ", ".join(sorted(selected - known)))
        sources = [s for s in catalog["sources"] if not selected or s["id"] in selected]
        if args.command == "list":
            output = [
                {
                    "id": s["id"],
                    "revision": s["revision"],
                    "download": s["download"],
                    "spdx": s["license"]["spdx"],
                    "present": source_root(root, s).exists(),
                }
                for s in sources
            ]
        elif args.command == "fetch":
            declared = sum(i["size"] for s in sources if s["download"] for i in s["include"])
            if enforce_lake_cap(root) + declared > DEFAULT_LAKE_CAP:
                raise AcquisitionError("fetch would exceed 1,000,000,000-byte observation lake cap")
            output = [fetch_source(s, root / "raw") for s in sources if s["download"]]
            enforce_lake_cap(root)
        elif args.command == "manifest":
            output = manifest({**catalog, "sources": sources}, root)
        elif args.command == "normalize":
            output = []
            for source in sources:
                raw = source_root(root, source)
                if not raw.exists():
                    raise AcquisitionError(f"source not fetched: {source['id']}")
                normalized = (
                    root
                    / "normalized"
                    / str(source["id"])
                    / str(source["revision"])
                    / tree_digest(source["include"])
                )
                if source["descriptor"]["dataType"] == "Crazyflie binary logs":
                    output.append(inventory_binary_logs(source, raw.relative_to(root), normalized))
                elif source["descriptor"]["sparseDiffSemantics"]:
                    output.append(
                        parquet_metadata(source, raw / source["include"][0]["path"], normalized)
                    )
            enforce_lake_cap(root)
        else:
            output = []
            for s in sources:
                path = source_root(root, s)
                if s["download"] and not path.exists():
                    raise AcquisitionError(f"source not fetched: {s['id']}")
                if path.exists():
                    output.append(verify_source(s, path))
        print(json.dumps(output, indent=2, sort_keys=True) + "\n", end="")
    except (AcquisitionError, OSError, json.JSONDecodeError) as exc:
        print(f"Observation data error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

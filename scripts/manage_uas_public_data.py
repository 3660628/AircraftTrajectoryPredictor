#!/usr/bin/env python3
"""List, fetch, manifest, and verify immutable Crazyflie public evidence."""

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
from Home.security import ensure_private_directory, user_state_directory

DEFAULT_CATALOG = Path("docs/uas-public-data-sources.json")


def state_root(path: Path | None) -> Path:
    return ensure_private_directory(
        path or user_state_directory() / "uas-public-data", explicit=path is not None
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
    p.add_argument("command", choices=("list", "fetch", "manifest", "verify"))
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
            output = [fetch_source(s, root / "raw") for s in sources if s["download"]]
        elif args.command == "manifest":
            output = manifest({**catalog, "sources": sources}, root)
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
        print(f"UAS public data error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

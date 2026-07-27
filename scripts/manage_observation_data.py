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
from Home.Data.observations import (
    enforce_lake_cap,
    inventory_binary_logs,
    observation_lake_cap,
    parquet_metadata,
)
from Home.security import ensure_private_directory, ensure_private_file, user_state_directory
from Home.Simulation.civil_open_loop import CivilModel, ModelPolicy
from Home.UAS.Observational.crazypad import normalize_crazypad
from Home.Validation.adsbiq import ADSBiqError, ReconstructionConfig, reconstruct_adsbiq
from Home.Validation.aircraft_types import AircraftTypeCatalogError, load_aircraft_type_catalog
from Home.Validation.civil_prediction import evaluate_civil_artifact
from Home.Validation.civil_statistics import build_civil_statistics
from Home.Validation.flight_segments import build_flight_segments

DEFAULT_CATALOG = Path("docs/uas-public-data-sources.json")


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
    p.add_argument(
        "command",
        choices=(
            "list",
            "fetch",
            "manifest",
            "verify",
            "normalize",
            "normalize-crazypad",
            "decode-crazypad",
            "segment",
            "evaluate-civil",
            "civil-statistics",
        ),
    )
    p.add_argument("--project-root", type=Path, default=Path.cwd())
    p.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    p.add_argument("--state-root", type=Path)
    p.add_argument(
        "--lake-cap-bytes",
        type=int,
        help="observation lake budget; overrides AIRCRAFT_TRAJECTORY_OBSERVATION_LAKE_CAP_BYTES (default 2 GiB)",
    )
    p.add_argument("--source", action="append", default=[])
    p.add_argument("--metadata-only", action="store_true")
    p.add_argument("--decode-output", type=Path, help="explicit private CrazyPAD Parquet output")
    p.add_argument("--salt-file", type=Path, help="private HMAC salt file (never copied)")
    p.add_argument("--salt-id", help="non-secret identifier for the selected salt")
    p.add_argument("--aircraft-type-catalog", help="source id for pinned ICAO24/typecode catalog")
    p.add_argument("--publication-mode", action="store_true")
    p.add_argument("--segment-after-normalize", action="store_true")
    p.add_argument(
        "--expected-key-fingerprint",
        help="non-secret expected HMAC key fingerprint for cross-date segmentation",
    )
    p.add_argument(
        "--expected-salt-id",
        help="expected non-secret salt identifier for cross-date segmentation",
    )
    p.add_argument(
        "--normalization-receipt",
        type=Path,
        help="trusted JSON receipt authorizing the normalized input set",
    )
    p.add_argument("--normalized-artifact", type=Path, action="append", default=[])
    p.add_argument(
        "--normalized-map",
        action="append",
        default=[],
        help="CONTENT_KEY=PATH allowlisted replay mapping",
    )
    p.add_argument("--segment-artifact", type=Path)
    p.add_argument("--model", action="append", choices=[model.value for model in CivilModel])
    p.add_argument("--limit", type=int)
    p.add_argument("--prehistory-seconds", type=float, default=120.0)
    p.add_argument("--horizon-seconds", type=int, action="append")
    p.add_argument("--step-seconds", type=float, default=5.0)
    p.add_argument("--bada-dir", type=Path)
    p.add_argument("--mass-category", action="append", choices=("LO", "AV", "HI"))
    p.add_argument("--replay-artifact", type=Path)
    p.add_argument("--bootstrap-samples", type=int, default=10_000)
    p.add_argument("--seed", type=int, default=20260726)
    return p


def _load_normalization_receipt(path: Path | None) -> dict[str, object] | None:
    if path is None:
        return None
    value = json.loads(path.expanduser().resolve(strict=True).read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise AcquisitionError("--normalization-receipt must contain a JSON object")
    return value


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        project = args.project_root.expanduser().resolve(strict=True)
        catalog_path = args.catalog if args.catalog.is_absolute() else project / args.catalog
        catalog = load_catalog(catalog_path)
        root = state_root(args.state_root)
        lake_cap = observation_lake_cap(args.lake_cap_bytes)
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
            current = enforce_lake_cap(root, lake_cap)
            if current + declared > lake_cap:
                raise AcquisitionError(
                    f"fetch would exceed configured {lake_cap}-byte observation lake cap"
                )
            output = [fetch_source(s, root / "raw") for s in sources if s["download"]]
            enforce_lake_cap(root, lake_cap)
        elif args.command == "manifest":
            output = manifest({**catalog, "sources": sources}, root)
        elif args.command in {"normalize", "normalize-crazypad", "decode-crazypad"}:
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
                    if args.command == "normalize":
                        output.append(
                            inventory_binary_logs(source, raw.relative_to(root), normalized)
                        )
                    else:
                        decode_output = args.decode_output
                        if args.command == "decode-crazypad" and decode_output is None:
                            raise AcquisitionError("decode-crazypad requires --decode-output")
                        if args.command == "normalize-crazypad" and decode_output is not None:
                            raise AcquisitionError(
                                "normalize-crazypad writes a content-addressed persistent artifact; do not use --decode-output"
                            )
                        output.append(
                            normalize_crazypad(
                                source,
                                raw,
                                decode_output,
                                persist_root=normalized,
                                lake_root=root,
                                cap=lake_cap,
                            )
                        )
                elif source["descriptor"]["sparseDiffSemantics"]:
                    raw_file = raw / source["include"][0]["path"]
                    if args.metadata_only:
                        output.append(parquet_metadata(source, raw_file, normalized))
                    else:
                        salt = None
                        if args.salt_file:
                            salt_path = ensure_private_file(args.salt_file, explicit=True)
                            salt = salt_path.read_bytes()
                        if args.salt_file and not args.salt_id:
                            raise AcquisitionError("--salt-id is required with --salt-file")
                        if args.publication_mode and not args.salt_file:
                            raise AcquisitionError("--publication-mode requires --salt-file")
                        type_catalog = None
                        if args.aircraft_type_catalog:
                            catalog_source = next(
                                (
                                    candidate
                                    for candidate in catalog["sources"]
                                    if candidate["id"] == args.aircraft_type_catalog
                                ),
                                None,
                            )
                            if catalog_source is None:
                                raise AcquisitionError("unknown aircraft type catalog source")
                            catalog_raw = source_root(root, catalog_source)
                            if not catalog_raw.exists():
                                raise AcquisitionError("aircraft type catalog source not fetched")
                            type_catalog = load_aircraft_type_catalog(
                                catalog_source,
                                catalog_raw,
                                root
                                / "private-raw"
                                / catalog_source["id"]
                                / catalog_source["revision"],
                            )
                        normalized_metadata = reconstruct_adsbiq(
                            source,
                            raw_file,
                            normalized,
                            config=ReconstructionConfig(
                                salt_id=args.salt_id, publication_mode=args.publication_mode
                            ),
                            salt=salt,
                            aircraft_type_catalog=type_catalog,
                        )
                        output.append(normalized_metadata)
                        if args.segment_after_normalize:
                            artifact = normalized / normalized_metadata["contentKey"]
                            output.append(
                                build_flight_segments(
                                    artifact,
                                    root / "derived" / "civil-flight-segments",
                                    expected_key_fingerprint=args.expected_key_fingerprint,
                                    expected_salt_id=args.expected_salt_id,
                                    normalization_receipt=_load_normalization_receipt(
                                        args.normalization_receipt
                                    ),
                                )
                            )
            enforce_lake_cap(root, lake_cap)
        elif args.command == "segment":
            if not args.normalized_artifact:
                raise AcquisitionError("segment requires --normalized-artifact")
            artifacts = [
                value.expanduser().resolve(strict=True) for value in args.normalized_artifact
            ]
            output = build_flight_segments(
                artifacts,
                root / "derived" / "civil-flight-segments",
                expected_key_fingerprint=args.expected_key_fingerprint,
                expected_salt_id=args.expected_salt_id,
                normalization_receipt=_load_normalization_receipt(args.normalization_receipt),
            )
            enforce_lake_cap(root, lake_cap)
        elif args.command == "evaluate-civil":
            if (
                not args.normalized_artifact and not args.normalized_map
            ) or not args.segment_artifact:
                raise AcquisitionError(
                    "evaluate-civil requires normalized artifact mapping and --segment-artifact"
                )
            mapping = {}
            for value in args.normalized_map:
                key, separator, path = value.partition("=")
                if not separator or key in mapping:
                    raise AcquisitionError("--normalized-map requires unique CONTENT_KEY=PATH")
                mapping[key] = Path(path).expanduser().resolve(strict=True)
            if mapping and args.normalized_artifact:
                raise AcquisitionError("use either --normalized-map or --normalized-artifact")
            normalized = mapping or {
                path.resolve().name: path.resolve() for path in args.normalized_artifact
            }
            segments = args.segment_artifact.expanduser().resolve(strict=True)
            models = args.model or ["cv-gs", "cvvr", "ctrv-vr"]
            mass_categories = tuple(args.mass_category or ("AV",))
            policies = [
                ModelPolicy(
                    CivilModel(model),
                    step_seconds=args.step_seconds,
                    mass_sensitivity=mass_categories if model.startswith("bada-") else ("AV",),
                    bada_dir=args.bada_dir,
                )
                for model in models
            ]
            output = evaluate_civil_artifact(
                normalized,
                segments,
                root / "derived" / "civil-replay",
                policies,
                limit=args.limit,
                prehistory_seconds=args.prehistory_seconds,
                horizon_seconds=tuple(args.horizon_seconds or ()),
            )
            enforce_lake_cap(root, lake_cap)
        elif args.command == "civil-statistics":
            if not args.replay_artifact:
                raise AcquisitionError("civil-statistics requires --replay-artifact")
            mapping = {}
            for value in args.normalized_map:
                key, separator, path = value.partition("=")
                if not separator or key in mapping:
                    raise AcquisitionError("--normalized-map requires unique CONTENT_KEY=PATH")
                mapping[key] = Path(path).expanduser().resolve(strict=True)
            if not mapping or not args.segment_artifact:
                raise AcquisitionError("civil-statistics requires --normalized-map and --segment-artifact")
            output = build_civil_statistics(
                args.replay_artifact.expanduser().resolve(strict=True),
                root / "derived" / "civil-statistics",
                normalized_artifacts=mapping,
                segment_artifact=args.segment_artifact.expanduser().resolve(strict=True),
                bootstrap_samples=args.bootstrap_samples,
                seed=args.seed,
            )
            enforce_lake_cap(root, lake_cap)
        else:
            output = []
            for s in sources:
                path = source_root(root, s)
                if s["download"] and not path.exists():
                    raise AcquisitionError(f"source not fetched: {s['id']}")
                if path.exists():
                    output.append(verify_source(s, path))
        print(json.dumps(output, indent=2, sort_keys=True) + "\n", end="")
    except (
        AcquisitionError,
        ADSBiqError,
        AircraftTypeCatalogError,
        OSError,
        json.JSONDecodeError,
        PermissionError,
    ) as exc:
        print(f"Observation data error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

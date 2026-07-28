#!/usr/bin/env python3
"""List, fetch, manifest, and verify immutable public observational evidence."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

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

CATALOG_PATHS = {
    "uas": Path("docs/uas-public-data-sources.json"),
    "civil": Path("docs/civil-observation-data-sources.json"),
}
CIVIL_COMMANDS = frozenset({"segment", "evaluate-civil", "civil-statistics"})
UAS_COMMANDS = frozenset({"normalize-crazypad", "decode-crazypad"})
AMBIGUOUS_COMMANDS = frozenset({"list", "fetch", "manifest", "verify", "normalize"})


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
    catalog = p.add_mutually_exclusive_group()
    catalog.add_argument("--catalog", type=Path)
    catalog.add_argument("--catalog-family", choices=tuple(CATALOG_PATHS))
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


@dataclass(frozen=True)
class CommandContext:
    args: argparse.Namespace
    project: Path
    catalog_path: Path
    catalog_family: str
    catalog: dict[str, Any]
    root: Path
    lake_cap: int
    sources: list[dict[str, Any]]


def _default_catalog_family(command: str) -> str:
    if command in CIVIL_COMMANDS:
        return "civil"
    return "uas"


def _catalog_family_from_path(path: Path, project: Path) -> str:
    resolved = path.resolve()
    for family, candidate in CATALOG_PATHS.items():
        if resolved == (project / candidate).resolve():
            return family
    return "custom"


def _resolve_catalog(args: argparse.Namespace, project: Path) -> tuple[Path, str, bool]:
    explicit = args.catalog is not None or args.catalog_family is not None
    family = args.catalog_family or _default_catalog_family(args.command)
    requested = args.catalog or CATALOG_PATHS[family]
    path = requested if requested.is_absolute() else project / requested
    if args.catalog is not None:
        family = _catalog_family_from_path(path, project)
    return path, family, explicit


def _catalog_identity(context: CommandContext) -> dict[str, str]:
    try:
        path = context.catalog_path.relative_to(context.project).as_posix()
    except ValueError:
        path = str(context.catalog_path)
    return {
        "catalogFamily": context.catalog_family,
        "catalogId": str(context.catalog["catalogId"]),
        "catalogPath": path,
    }


def _parse_normalized_map(values: list[str]) -> dict[str, Path]:
    mapping = {}
    for value in values:
        key, separator, path = value.partition("=")
        if not separator or key in mapping:
            raise AcquisitionError("--normalized-map requires unique CONTENT_KEY=PATH")
        mapping[key] = Path(path).expanduser().resolve(strict=True)
    return mapping


def _handle_list(context: CommandContext) -> list[dict[str, Any]]:
    return [
        {
            "id": source["id"],
            "revision": source["revision"],
            "download": source["download"],
            "spdx": source["license"]["spdx"],
            "present": source_root(context.root, source).exists(),
        }
        for source in context.sources
    ]


def _handle_fetch(context: CommandContext) -> list[dict[str, Any]]:
    declared = sum(
        item["size"]
        for source in context.sources
        if source["download"]
        for item in source["include"]
    )
    current = enforce_lake_cap(context.root, context.lake_cap)
    if current + declared > context.lake_cap:
        raise AcquisitionError(
            f"fetch would exceed configured {context.lake_cap}-byte observation lake cap"
        )
    output = [
        fetch_source(source, context.root / "raw")
        for source in context.sources
        if source["download"]
    ]
    enforce_lake_cap(context.root, context.lake_cap)
    return output


def _handle_manifest(context: CommandContext) -> dict[str, Any]:
    return manifest({**context.catalog, "sources": context.sources}, context.root)


def _normalize_source(context: CommandContext, source: dict[str, Any]) -> list[dict[str, Any]]:
    args = context.args
    raw = source_root(context.root, source)
    if not raw.exists():
        raise AcquisitionError(f"source not fetched: {source['id']}")
    normalized = (
        context.root
        / "normalized"
        / str(source["id"])
        / str(source["revision"])
        / tree_digest(source["include"])
    )
    if source["descriptor"]["dataType"] == "Crazyflie binary logs":
        if args.command == "normalize":
            return [inventory_binary_logs(source, raw.relative_to(context.root), normalized)]
        if args.command == "decode-crazypad" and args.decode_output is None:
            raise AcquisitionError("decode-crazypad requires --decode-output")
        if args.command == "normalize-crazypad" and args.decode_output is not None:
            raise AcquisitionError(
                "normalize-crazypad writes a content-addressed persistent artifact; do not use --decode-output"
            )
        return [
            normalize_crazypad(
                source,
                raw,
                args.decode_output,
                persist_root=normalized,
                lake_root=context.root,
                cap=context.lake_cap,
            )
        ]
    if not source["descriptor"]["sparseDiffSemantics"]:
        return []
    raw_file = raw / source["include"][0]["path"]
    if args.metadata_only:
        return [parquet_metadata(source, raw_file, normalized)]
    salt = None
    if args.salt_file:
        salt = ensure_private_file(args.salt_file, explicit=True).read_bytes()
    if args.salt_file and not args.salt_id:
        raise AcquisitionError("--salt-id is required with --salt-file")
    if args.publication_mode and not args.salt_file:
        raise AcquisitionError("--publication-mode requires --salt-file")
    type_catalog = None
    if args.aircraft_type_catalog:
        catalog_source = next(
            (
                candidate
                for candidate in context.catalog["sources"]
                if candidate["id"] == args.aircraft_type_catalog
            ),
            None,
        )
        if catalog_source is None:
            raise AcquisitionError("unknown aircraft type catalog source")
        catalog_raw = source_root(context.root, catalog_source)
        if not catalog_raw.exists():
            raise AcquisitionError("aircraft type catalog source not fetched")
        type_catalog = load_aircraft_type_catalog(
            catalog_source,
            catalog_raw,
            context.root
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
    output = [normalized_metadata]
    if args.segment_after_normalize:
        output.append(
            build_flight_segments(
                normalized / normalized_metadata["contentKey"],
                context.root / "derived" / "civil-flight-segments",
                expected_key_fingerprint=args.expected_key_fingerprint,
                expected_salt_id=args.expected_salt_id,
                normalization_receipt=_load_normalization_receipt(
                    args.normalization_receipt
                ),
            )
        )
    return output


def _handle_normalize(context: CommandContext) -> list[dict[str, Any]]:
    output = []
    for source in context.sources:
        output.extend(_normalize_source(context, source))
    enforce_lake_cap(context.root, context.lake_cap)
    return output


def _handle_segment(context: CommandContext) -> dict[str, Any]:
    args = context.args
    if not args.normalized_artifact:
        raise AcquisitionError("segment requires --normalized-artifact")
    artifacts = [value.expanduser().resolve(strict=True) for value in args.normalized_artifact]
    output = build_flight_segments(
        artifacts,
        context.root / "derived" / "civil-flight-segments",
        expected_key_fingerprint=args.expected_key_fingerprint,
        expected_salt_id=args.expected_salt_id,
        normalization_receipt=_load_normalization_receipt(args.normalization_receipt),
    )
    enforce_lake_cap(context.root, context.lake_cap)
    return output


def _handle_evaluate_civil(context: CommandContext) -> dict[str, Any]:
    args = context.args
    if (not args.normalized_artifact and not args.normalized_map) or not args.segment_artifact:
        raise AcquisitionError(
            "evaluate-civil requires normalized artifact mapping and --segment-artifact"
        )
    mapping = _parse_normalized_map(args.normalized_map)
    if mapping and args.normalized_artifact:
        raise AcquisitionError("use either --normalized-map or --normalized-artifact")
    normalized = mapping or {
        path.resolve().name: path.resolve() for path in args.normalized_artifact
    }
    policies = [
        ModelPolicy(
            CivilModel(model),
            step_seconds=args.step_seconds,
            mass_sensitivity=tuple(args.mass_category or ("AV",))
            if model.startswith("bada-")
            else ("AV",),
            bada_dir=args.bada_dir,
        )
        for model in (args.model or ["cv-gs", "cvvr", "ctrv-vr"])
    ]
    output = evaluate_civil_artifact(
        normalized,
        args.segment_artifact.expanduser().resolve(strict=True),
        context.root / "derived" / "civil-replay",
        policies,
        limit=args.limit,
        prehistory_seconds=args.prehistory_seconds,
        horizon_seconds=tuple(args.horizon_seconds or ()),
    )
    enforce_lake_cap(context.root, context.lake_cap)
    return output


def _handle_civil_statistics(context: CommandContext) -> dict[str, Any]:
    args = context.args
    if not args.replay_artifact:
        raise AcquisitionError("civil-statistics requires --replay-artifact")
    mapping = _parse_normalized_map(args.normalized_map)
    if not mapping or not args.segment_artifact:
        raise AcquisitionError("civil-statistics requires --normalized-map and --segment-artifact")
    output = build_civil_statistics(
        args.replay_artifact.expanduser().resolve(strict=True),
        context.root / "derived" / "civil-statistics",
        normalized_artifacts=mapping,
        segment_artifact=args.segment_artifact.expanduser().resolve(strict=True),
        bootstrap_samples=args.bootstrap_samples,
        seed=args.seed,
    )
    enforce_lake_cap(context.root, context.lake_cap)
    return output


def _handle_verify(context: CommandContext) -> list[dict[str, Any]]:
    output = []
    for source in context.sources:
        path = source_root(context.root, source)
        if source["download"] and not path.exists():
            raise AcquisitionError(f"source not fetched: {source['id']}")
        if path.exists():
            output.append(verify_source(source, path))
    return output


COMMAND_HANDLERS: dict[str, Callable[[CommandContext], Any]] = {
    "list": _handle_list,
    "fetch": _handle_fetch,
    "manifest": _handle_manifest,
    "verify": _handle_verify,
    "normalize": _handle_normalize,
    "normalize-crazypad": _handle_normalize,
    "decode-crazypad": _handle_normalize,
    "segment": _handle_segment,
    "evaluate-civil": _handle_evaluate_civil,
    "civil-statistics": _handle_civil_statistics,
}


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        project = args.project_root.expanduser().resolve(strict=True)
        catalog_path, catalog_family, explicit_catalog = _resolve_catalog(args, project)
        catalog = load_catalog(catalog_path)
        root = state_root(args.state_root)
        selected = set(args.source)
        known = {source["id"] for source in catalog["sources"]}
        if selected - known:
            raise AcquisitionError("unknown source id(s): " + ", ".join(sorted(selected - known)))
        context = CommandContext(
            args=args,
            project=project,
            catalog_path=catalog_path,
            catalog_family=catalog_family,
            catalog=catalog,
            root=root,
            lake_cap=observation_lake_cap(args.lake_cap_bytes),
            sources=[
                source
                for source in catalog["sources"]
                if not selected or source["id"] in selected
            ],
        )
        if args.command in AMBIGUOUS_COMMANDS and not explicit_catalog:
            print(
                f"Deprecation warning: '{args.command}' currently defaults to the UAS catalog; "
                "pass --catalog-family uas or --catalog explicitly. A future major release will require it.",
                file=sys.stderr,
            )
        output = {
            "catalog": _catalog_identity(context),
            "result": COMMAND_HANDLERS[args.command](context),
        }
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

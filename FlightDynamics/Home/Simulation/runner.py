"""One-run-per-directory simulation orchestration."""

from __future__ import annotations

import importlib.metadata
import platform
import re
import shutil
import subprocess
import sys
import uuid
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from Home import __version__, __version_source__
from Home.Data import data_selection_to_dict
from Home.Guidance.SimulationResultFile import SimulationResult
from Home.Research import Artifact, DataFingerprint, RunManifest, SimulationContext
from Home.security import (
    create_private_directory,
    ensure_private_directory,
    make_private_file,
    user_state_directory,
)
from Home.UAS.Platforms.model import RunProvenance

from .cancellation import CancellationToken, SimulationCancelled
from .exporters import DEFAULT_EXPORTERS, ExporterRegistry
from .models import ExportContext, SimulationRequest, SimulationRun, utc_now
from .physics import PhysicsConfig

ComputeFunction = Callable[[SimulationRequest], SimulationResult]


class SimulationRunner:
    def __init__(
        self,
        exporter_registry: ExporterRegistry | None = None,
        repository: object | None = None,
        compute: ComputeFunction | None = None,
    ):
        self.exporters = exporter_registry or DEFAULT_EXPORTERS
        self.repository = repository
        self.compute = compute or self._compute
        self.compute_provider = "injected" if compute is not None else "production"

    def run(
        self,
        request: SimulationRequest,
        *,
        attempt: int = 1,
        cancellation_token: CancellationToken | None = None,
    ) -> SimulationRun:
        default_physics = PhysicsConfig()
        if (
            request.physics is not None
            and request.physics.mode == "legacy"
            and request.physics != default_physics
        ):
            raise ValueError("physics tuning parameters require the corrected kernel")
        run_id = _run_id(request.run_id)
        requested_root = Path(request.output_root).expanduser()
        default_root = user_state_directory() / "runs"
        root = ensure_private_directory(requested_root, explicit=requested_root != default_root)
        run_directory = root / run_id
        create_private_directory(run_directory)
        if request.data_bundle is not None:
            request.data_bundle.validate()
        request = replace(
            request,
            run_id=run_id,
            output_root=Path(request.output_root),
            physics=None if request.vehicle_family == "uas" else request.physics,
        )
        started = utc_now()
        running = SimulationRun(run_id, request, run_directory, "running", started, started)
        if self.repository is not None:
            self.repository.start(running, attempt)
        try:
            if cancellation_token is not None:
                cancellation_token.raise_if_cancelled()
            provenance = _run_provenance(request)
            result = (
                self._compute(request, cancellation_token=cancellation_token)
                if self.compute_provider == "production"
                else self.compute(request)
            )
            if cancellation_token is not None:
                cancellation_token.raise_if_cancelled()
            completed = bool(getattr(result, "completed", False))
            context = ExportContext(
                run_id, run_directory, request, result, provenance, cancellation_token
            )
            artifacts = self.exporters.export(request.exporters, context) if completed else ()
            for artifact in artifacts:
                make_private_file(artifact.path)
            finished = utc_now()
            status = "completed" if completed else "incomplete"
            run = SimulationRun(
                run_id,
                request,
                run_directory,
                status,
                started,
                finished,
                result,
                artifacts,
                tuple(getattr(result, "warnings", ())),
                provenance=provenance,
            )
        except SimulationCancelled:
            shutil.rmtree(run_directory, ignore_errors=True)
            raise
        except Exception as exception:
            run = SimulationRun(
                run_id,
                request,
                run_directory,
                "failed",
                started,
                utc_now(),
                error=f"{type(exception).__name__}: {exception}",
            )
            self._write_manifest(run)
            if self.repository is not None:
                self.repository.finish(run)
            raise
        self._write_manifest(run)
        if self.repository is not None:
            self.repository.finish(run)
        return run

    def _compute(
        self,
        request: SimulationRequest,
        cancellation_token: CancellationToken | None = None,
    ) -> SimulationResult:
        if request.vehicle_family == "uas":
            from .uas import compute_uas

            return compute_uas(request, cancellation_token=cancellation_token)

        from Home.Guidance.FlightPathFile import FlightPath

        context = _context_for(request, datetime.now(timezone.utc))
        bada_dir = request.bada_dir
        if bada_dir is None:
            import os

            from Home.BadaAircraftPerformance.BadaAircraftDatabaseFile import BADA_DIRECTORY_ENV

            configured = os.environ.get(BADA_DIRECTORY_ENV)
            bada_dir = Path(configured) if configured else None
        from .providers import build_provider_bundle, legacy_provider_bundle

        providers = (
            build_provider_bundle(
                request.data_bundle,
                boundary_policy=request.weather_boundary_policy,
                missing_data_policy=request.weather_missing_data_policy,
            )
            if request.data_bundle is not None
            else legacy_provider_bundle(
                bada_dir=bada_dir,
                weather_path=request.weather_path,
                weather_format=request.weather_format,
                boundary_policy=request.weather_boundary_policy,
                missing_data_policy=request.weather_missing_data_policy,
            )
        )
        wind_field = providers.wind_field
        flight_path = FlightPath(
            route=request.route,
            aircraftICAOcode=request.aircraft,
            RequestedFlightLevel=request.flight_level,
            cruiseMach=request.cruise_mach,
            takeOffMassKilograms=request.mass_kg,
            bada_dir=bada_dir,
            initialAltitudeMeters=request.initial_altitude_m,
            initialTrueAirSpeedMetersSecond=request.initial_speed_mps,
            simulationContext=context,
            windField=wind_field,
            physics_config=request.physics,
            provider_bundle=providers,
            cancellation_token=cancellation_token,
        )
        return flight_path.computeFlight(deltaTimeSeconds=request.time_step_seconds)

    def _write_manifest(self, run: SimulationRun) -> Path:
        request = run.request
        context = _context_for(request, run.started_at)
        fingerprints = []
        for name, path in (("bada", request.bada_dir), ("weather", request.weather_path)):
            if path is None:
                continue
            candidate = Path(path).expanduser().resolve()
            if candidate.is_file():
                fingerprints.append(
                    DataFingerprint.fromFile(name, candidate, source=candidate.name)
                )
            elif candidate.is_dir():
                fingerprints.append(
                    DataFingerprint(
                        name=name,
                        sha256=_directory_fingerprint(candidate),
                        sizeBytes=sum(
                            item.stat().st_size for item in candidate.rglob("*") if item.is_file()
                        ),
                        source=candidate.name,
                    )
                )
        artifacts = tuple(
            Artifact(
                str(item.path.relative_to(run.directory)),
                item.media_type,
                item.sha256,
                item.size_bytes,
            )
            for item in run.artifacts
        )
        runtime_dependencies = {
            "python": platform.python_version(),
            "implementation": sys.implementation.name,
        }
        for distribution in ("numpy", "fastapi", "pydantic"):
            try:
                runtime_dependencies[distribution] = importlib.metadata.version(distribution)
            except importlib.metadata.PackageNotFoundError:
                runtime_dependencies[distribution] = "unknown"
        dependencies = {
            "build": {"project": __version__},
            "runtime": runtime_dependencies,
        }
        code = _code_identity()
        bundle = request.data_bundle
        descriptors = (
            tuple(
                {
                    "key": {
                        "domain": item.descriptor.key.domain,
                        "source_id": item.descriptor.key.source_id,
                        "dataset_id": item.descriptor.key.dataset_id,
                        "version": item.descriptor.key.version,
                    },
                    "role": item.descriptor.role.value,
                    "format": item.descriptor.format,
                    "schema": item.descriptor.schema,
                    "claimed_version": item.descriptor.key.version,
                    "reported_version": item.descriptor.quality.get("reported_version", "unknown"),
                    "verified_version": item.descriptor.quality.get("verified_version", "unknown"),
                    "source_revision": item.descriptor.source_revision,
                    "evidence_completeness": (
                        "complete"
                        if item.descriptor.quality.get("reported_version")
                        and item.descriptor.quality.get("verified_version")
                        else "partial"
                    ),
                    "authority": item.descriptor.role.value,
                    "file_digests": {
                        "content": item.descriptor.content_digest,
                        **({"records": item.records_digest} if item.records_digest else {}),
                    },
                    "parser_version": next(
                        binding.parser_version for binding in bundle.bindings
                        if binding.key == item.descriptor.key
                    ),
                    "content_digest": item.descriptor.content_digest,
                    "file_count": item.descriptor.file_count,
                    "size_bytes": item.descriptor.size_bytes,
                    "license": {
                        "identifier": item.descriptor.license.identifier,
                        "runtime_use": item.descriptor.license.runtime_use.value,
                    },
                }
                for item in bundle.resolved.datasets
            )
            if bundle
            else ()
        )
        manifest = RunManifest(
            context=context,
            runId=run.run_id,
            status=run.status,
            termination=(
                getattr(run.result, "terminationReason", None) if run.result else run.error
            ),
            dataFingerprints=tuple(fingerprints),
            artifacts=artifacts,
            code=code,
            dependencies=dependencies,
            environment=_environment_manifest(request),
            dataSelection=data_selection_to_dict(bundle.resolved.selection) if bundle else None,
            dataDescriptors=descriptors,
            dataBundleDigest=bundle.digest if bundle else None,
            overlayDigests=tuple(
                item.records_digest
                for item in bundle.resolved.datasets
                if item.records_digest is not None
            )
            if bundle
            else (),
            parserVersions={item.key.domain: item.parser_version for item in bundle.bindings}
            if bundle
            else {},
            metadata={
                "request": {
                    "vehicleFamily": request.vehicle_family,
                    "route": request.route,
                    "aircraft": request.aircraft,
                    "flightLevel": request.flight_level,
                    "cruiseMach": request.cruise_mach,
                    "massKg": request.mass_kg,
                    "exporters": list(request.exporters),
                    "metadata": dict(request.metadata),
                    "uas": _uas_manifest(request),
                    "seed": request.seed,
                    "environment": _environment_manifest(request),
                    **(
                        {"physics": {
                            **request.physics.to_dict(),
                            "actualImplementations": sorted({
                                sample.kernelImplementation
                                for sample in getattr(run.result, "samples", ())
                                if sample.kernelImplementation
                            }),
                        }}
                        if request.vehicle_family == "commercial"
                        else {}
                    ),
                    "computeProvider": self.compute_provider,
                },
                "warnings": list(run.warnings),
                "runProvenance": run.provenance.to_dict() if run.provenance else None,
            },
        )
        return manifest.writeAtomic(run.directory / "manifest.json")


def _context_for(request: SimulationRequest, default_start: datetime) -> SimulationContext:
    if request.context is None:
        return SimulationContext(
            default_start, seed=request.seed, numericalSettings=_numerical_settings(request)
        )
    settings = dict(request.context.numericalSettings)
    settings.update(_numerical_settings(request))
    return replace(request.context, numericalSettings=settings)


def _numerical_settings(request: SimulationRequest) -> dict:
    settings = {"timeStepSeconds": request.time_step_seconds}
    if request.uas is not None and request.uas.dynamics == "six_dof_v1":
        from Home.UAS.SixDOF.scheduler import RateConfig

        effective = request.uas_integration_step_seconds
        rates = RateConfig.from_time_contract(effective, output_hz=request.uas_output_hz)
        settings["sixDofTimeContract"] = {
            "requestedIntegrationStepSeconds": (
                request.uas.integration_step_seconds
                if request.uas.integration_step_seconds is not None
                else request.time_step_seconds
            ),
            "effectiveIntegrationStepSeconds": effective,
            "outputHz": request.uas_output_hz,
            "baseHz": rates.base_hz,
            "maxTicks": round(request.uas.max_duration_s * rates.base_hz),
        }
    if request.vehicle_family == "commercial":
        settings["physics"] = request.physics.to_dict()
    return settings


def _run_id(requested: str | None) -> str:
    if requested is not None:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", requested):
            raise ValueError("run_id must contain only letters, digits, dot, underscore, or hyphen")
        return requested
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    return f"{stamp}-{uuid.uuid4().hex[:8]}"


def _directory_fingerprint(root: Path) -> str:
    from hashlib import sha256

    digest = sha256()
    for path in sorted(item for item in root.rglob("*") if item.is_file()):
        digest.update(path.relative_to(root).as_posix().encode("utf-8"))
        digest.update(b"\0")
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
    return digest.hexdigest()


def _uas_manifest(request: SimulationRequest) -> dict | None:
    if request.uas is None:
        return None
    from dataclasses import asdict

    return asdict(request.uas)


def _environment_manifest(request: SimulationRequest) -> dict:
    if request.uas is not None:
        anchor = request.uas.anchor
        return {
            "anchor": {
                "latitude_degrees": anchor.latitude_deg,
                "longitude_degrees": anchor.longitude_deg,
                "orthometric_height_m": anchor.orthometric_height_m,
                "geoid_offset_m": anchor.geoid_offset_m,
            },
            "crs": anchor.horizontal_datum,
            "verticalDatum": anchor.vertical_datum,
            "frame": "local-ENU",
            "units": {"position": "m", "speed": "m/s", "mass": "kg", "time": "s"},
            "windEastMps": request.uas.wind_east_mps,
            "windNorthMps": request.uas.wind_north_mps,
            "terrainElevationM": request.uas.terrain_elevation_m,
        }
    return {
        "anchor": None,
        "crs": "EPSG:4326",
        "verticalDatum": "unknown",
        "units": {"position": "m", "speed": "m/s", "mass": "kg", "time": "s"},
        "weatherPathConfigured": request.weather_path is not None,
        "boundaryPolicy": request.weather_boundary_policy,
        "missingDataPolicy": request.weather_missing_data_policy,
    }


def _code_identity() -> dict[str, str | bool]:
    identity: dict[str, str | bool] = {
        "projectVersion": __version__,
        "versionSource": __version_source__,
        "commit": "unknown",
        "dirty": "unknown",
        "sourceIdentity": "unknown",
    }
    root = Path(__file__).resolve().parents[3]
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=root, check=True, capture_output=True,
            text=True, timeout=2,
        ).stdout.strip()
        status = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=normal"], cwd=root,
            check=True, capture_output=True, text=True, timeout=2,
        ).stdout
    except (FileNotFoundError, subprocess.SubprocessError):
        return identity
    if re.fullmatch(r"[0-9a-f]{40}", commit):
        identity.update(commit=commit, dirty=bool(status), sourceIdentity=f"git:{commit}")
    return identity


def _run_provenance(request: SimulationRequest) -> RunProvenance | None:
    if request.uas is None:
        return None
    from .platforms import resolve_request_platform

    resolved = resolve_request_platform(request)
    definition = resolved.definition
    rates = {}
    if resolved.parameters is not None:
        rates = {
            key.removeprefix("controller."): record["value"]
            for key, record in resolved.parameters.records.items()
            if key.startswith("controller.")
            and key.endswith("_rate_hz")
            and record["effective"]["enabled"]
        }
    return RunProvenance(
        platform_id=definition.platform_id,
        dynamics=definition.dynamics,
        model_id=definition.model_id,
        model_digest=resolved.model_digest,
        model_card_digest=resolved.model_card_digest,
        data_card_digest=resolved.data_card_digest,
        platform_digest=resolved.platform_digest,
        implementation=definition.implementation,
        experimental=definition.experimental,
        parameter_digest=resolved.parameter_digest,
        overlay_digests=resolved.overlay_digests,
        data_bundle_digest=request.data_bundle.digest if request.data_bundle else None,
        controller_rates_hz=rates,
        numerical_settings={
            "requested_time_step_seconds": request.time_step_seconds,
            "integration_step_seconds": request.uas_integration_step_seconds,
            "output_hz": request.uas_output_hz,
            "seed": request.seed,
            "truth_in_loop": request.uas.truth_in_loop,
        },
    )

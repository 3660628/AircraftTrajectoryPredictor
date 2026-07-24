"""One-run-per-directory simulation orchestration."""

from __future__ import annotations

import importlib.metadata
import platform
import re
import sys
import uuid
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from Home.Guidance.SimulationResultFile import SimulationResult
from Home.Research import Artifact, DataFingerprint, RunManifest, SimulationContext
from Home.security import ensure_private_directory, make_private_file, user_state_directory

from .exporters import DEFAULT_EXPORTERS, ExporterRegistry
from .models import ExportContext, SimulationRequest, SimulationRun, utc_now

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

    def run(self, request: SimulationRequest, *, attempt: int = 1) -> SimulationRun:
        run_id = _run_id(request.run_id)
        requested_root = Path(request.output_root).expanduser().resolve()
        default_root = (user_state_directory() / "runs").resolve()
        root = ensure_private_directory(requested_root, explicit=requested_root != default_root)
        run_directory = root / run_id
        run_directory.mkdir(mode=0o700, exist_ok=False)
        request = replace(request, run_id=run_id, output_root=Path(request.output_root))
        started = utc_now()
        running = SimulationRun(run_id, request, run_directory, "running", started, started)
        if self.repository is not None:
            self.repository.start(running, attempt)
        try:
            result = self.compute(request)
            completed = bool(getattr(result, "completed", False))
            context = ExportContext(run_id, run_directory, request, result)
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
            )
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

    def _compute(self, request: SimulationRequest) -> SimulationResult:
        if request.vehicle_family == "uas":
            from .uas import compute_uas

            return compute_uas(request)

        from Home.Guidance.FlightPathFile import FlightPath

        context = request.context or SimulationContext(
            datetime.now(timezone.utc),
            seed=request.seed,
            numericalSettings={"timeStepSeconds": request.time_step_seconds},
        )
        wind_field = None
        if request.weather_path is not None:
            from Home.Environment.weather import (
                CfgribWeatherSource,
                GriddedWindField,
                NetCDFWeatherSource,
            )

            weather_format = (
                request.weather_format or request.weather_path.suffix.lstrip(".")
            ).lower()
            source = (
                CfgribWeatherSource()
                if weather_format in {"grib", "grib2", "grb", "grb2"}
                else NetCDFWeatherSource()
            )
            wind_field = GriddedWindField(
                source.load(request.weather_path),
                boundaryPolicy=request.weather_boundary_policy,
                missingDataPolicy=request.weather_missing_data_policy,
            )
        flight_path = FlightPath(
            route=request.route,
            aircraftICAOcode=request.aircraft,
            RequestedFlightLevel=request.flight_level,
            cruiseMach=request.cruise_mach,
            takeOffMassKilograms=request.mass_kg,
            bada_dir=request.bada_dir,
            initialAltitudeMeters=request.initial_altitude_m,
            initialTrueAirSpeedMetersSecond=request.initial_speed_mps,
            simulationContext=context,
            windField=wind_field,
        )
        return flight_path.computeFlight(deltaTimeSeconds=request.time_step_seconds)

    @staticmethod
    def _write_manifest(run: SimulationRun) -> Path:
        request = run.request
        context = request.context or SimulationContext(
            run.started_at, seed=request.seed, numericalSettings={"timeStepSeconds": request.time_step_seconds}
        )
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
        dependencies = {
            "python": platform.python_version(),
            "implementation": sys.implementation.name,
        }
        for distribution in ("aircraft-trajectory-predictor", "numpy", "fastapi", "pydantic"):
            try:
                dependencies[distribution] = importlib.metadata.version(distribution)
            except importlib.metadata.PackageNotFoundError:
                pass
        manifest = RunManifest(
            context=context,
            runId=run.run_id,
            status=run.status,
            termination=(
                getattr(run.result, "terminationReason", None) if run.result else run.error
            ),
            dataFingerprints=tuple(fingerprints),
            artifacts=artifacts,
            dependencies=dependencies,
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
                },
                "warnings": list(run.warnings),
            },
        )
        return manifest.writeAtomic(run.directory / "manifest.json")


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
        return {
            "frame": "local-ENU", "units": "SI",
            "windEastMps": request.uas.wind_east_mps,
            "windNorthMps": request.uas.wind_north_mps,
            "terrainElevationM": request.uas.terrain_elevation_m,
        }
    return {
        "datum": "WGS84", "weatherPathConfigured": request.weather_path is not None,
        "boundaryPolicy": request.weather_boundary_policy,
        "missingDataPolicy": request.weather_missing_data_policy,
    }

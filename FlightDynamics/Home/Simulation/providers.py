"""Explicit runtime provider bundle built from validated dataset bindings."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from Home.Data import (
    DataCatalog,
    DataSelection,
    DatasetKey,
    DatasetRole,
    DomainSelection,
    LicenseGrant,
    Permission,
    RuntimeDataBundle,
    descriptor_from_path,
    resolve_runtime_bundle,
)
from Home.Environment.AirportDatabaseFile import AirportsDatabase
from Home.Environment.GroundSpeedWind import StillAirWindField
from Home.Environment.RunWaysDatabaseFile import RunWayDataBase
from Home.Environment.terrain import SyntheticFlatTerrainProvider
from Home.Environment.WayPointsDatabaseFile import WayPointsDatabase


@dataclass(frozen=True)
class ProviderBundle:
    data: RuntimeDataBundle
    performance_path: Path | None
    airports: AirportsDatabase
    runways: RunWayDataBase
    waypoints: WayPointsDatabase
    wind_field: object
    terrain: object | None = None
    obstacles: object | None = None
    airspace: object | None = None
    near_surface_wind: object | None = None
    environment_manifest: tuple[str, ...] = ()


def build_provider_bundle(
    data: RuntimeDataBundle, *, boundary_policy="error", missing_data_policy="error"
) -> ProviderBundle:
    data.validate()
    by_domain = {binding.key.domain: binding for binding in data.bindings}
    airports = AirportsDatabase(_required(by_domain, "airports").path)
    runways = RunWayDataBase(_required(by_domain, "runways").path)
    waypoint = _required(by_domain, "waypoints")
    supplements = [
        item.path
        for item in data.bindings
        if item.key.domain == "waypoints" and item is not waypoint
    ]
    waypoints = WayPointsDatabase(waypoint.path, supplements[0] if supplements else None)
    for database in (airports, runways, waypoints):
        if not database.read():
            raise ValueError(f"failed to load bound provider {database.__class__.__name__}")
    performance = by_domain.get("aircraft-performance")
    weather = by_domain.get("weather")
    wind = StillAirWindField()
    if weather is not None:
        from Home.Environment.weather import (
            CfgribWeatherSource,
            GriddedWindField,
            NetCDFWeatherSource,
        )

        parser = weather.parser.lower()
        if parser in {"grib", "grib2", "grb", "grb2", "cfgrib"}:
            source = CfgribWeatherSource()
        elif parser in {"netcdf", "nc", "netcdf4"}:
            source = NetCDFWeatherSource()
        else:
            raise ValueError(f"unsupported bound weather parser: {weather.parser}")
        wind = GriddedWindField(
            source.load(weather.path),
            boundaryPolicy=boundary_policy,
            missingDataPolicy=missing_data_policy,
        )
    terrain = SyntheticFlatTerrainProvider()
    manifest = ("terrain:synthetic-flat-legacy-v1",)
    return ProviderBundle(
        data,
        performance.path if performance else None,
        airports,
        runways,
        waypoints,
        wind,
        terrain,
        None,
        None,
        None,
        manifest,
    )


def legacy_provider_bundle(
    *,
    bada_dir: Path | None = None,
    weather_path: Path | None = None,
    weather_format: str | None = None,
    boundary_policy="error",
    missing_data_policy="error",
) -> ProviderBundle:
    root = Path(__file__).parents[1] / "Environment"
    specs = [
        ("airports", root / "Airports.csv", "csv", "legacy-airports-csv-v1"),
        ("runways", root / "RunWays.csv", "csv", "legacy-runways-csv-v1"),
        ("waypoints", root / "WayPoints.csv", "csv", "legacy-waypoints-csv-v1"),
    ]
    if bada_dir is not None:
        specs.append(
            ("aircraft-performance", Path(bada_dir), "EUROCONTROL-BADA", "bada-file-set-v1")
        )
    if weather_path is not None:
        specs.append(("weather", Path(weather_path), weather_format or "auto", "weather-source-v1"))
    grant = LicenseGrant(
        "legacy-local",
        Permission.ALLOWED,
        Permission.ALLOWED,
        Permission.PROHIBITED,
        Permission.UNKNOWN,
    )
    descriptors = []
    bindings = {}
    selections = []
    for domain, path, fmt, schema in specs:
        from Home.Data import tree_digest

        digest, _, _ = tree_digest(path)
        key = DatasetKey(domain, "legacy-local", path.name, digest[:12])
        descriptors.append(
            descriptor_from_path(
                key=key,
                path=path,
                role=DatasetRole.RUNTIME_AUTHORITY,
                format=fmt,
                schema=schema,
                source_revision=digest,
                license=grant,
                uri=path.name,
            )
        )
        bindings[key] = path
        selections.append(DomainSelection(domain, (key,)))
    data = resolve_runtime_bundle(
        DataCatalog(descriptors), DataSelection(tuple(selections)), bindings
    )
    return build_provider_bundle(
        data, boundary_policy=boundary_policy, missing_data_policy=missing_data_policy
    )


def _required(bindings, domain):
    try:
        return bindings[domain]
    except KeyError as exc:
        raise ValueError(f"runtime data bundle requires {domain!r}") from exc

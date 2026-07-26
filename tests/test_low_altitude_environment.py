from datetime import datetime, timezone

import numpy as np
import pytest
from Home.Data import SpatialReference
from Home.Environment.airspace import AirspaceVolume, PressureModel, VerticalLimit
from Home.Environment.geodesy import ScenarioAnchor, ecef_to_geodetic, geodetic_to_ecef
from Home.Environment.near_surface_wind import (
    CompositeNearSurfaceWind,
    NearSurfaceWindDataset,
    NearSurfaceWindSample,
)
from Home.Environment.obstacles import AviationPoint, ObstacleIndex
from Home.Environment.terrain import GridTerrainProvider
from Home.UAS.SixDOF.collision import Capsule, Cylinder, VehicleBounds, swept_collision
from Home.UAS.SixDOF.frames import quaternion_slerp

WGS84_MSL = SpatialReference(
    "EPSG:4326",
    vertical_reference="orthometric",
    vertical_crs="EPSG:5773",
    geoid_model="EGM96",
    nodata=-9999,
)


@pytest.mark.parametrize("lat,lon,h", [(0, 0, 0), (89.999, 45, 100), (-45, 179.999, 1234)])
def test_geodesy_roundtrip(lat, lon, h):
    got = ecef_to_geodetic(*geodetic_to_ecef(lat, lon, h))
    assert got == pytest.approx((lat, lon, h), abs=1e-6)


def test_anchor_output_wgs84_dateline():
    anchor = ScenarioAnchor(10, 179.999, 50, 30)
    lat, lon, msl = anchor.enu_to_wgs84(1000, 0, 25)
    assert (
        -180 <= lon < 180
        and lat == pytest.approx(10, abs=1e-4)
        and msl == pytest.approx(75, abs=0.2)
    )


def test_unknown_datum_rejected_for_authority():
    with pytest.raises(ValueError):
        SpatialReference("EPSG:4326").require_runtime_authority("terrain")


def test_dem_bilinear_nodata_and_coverage():
    grid = GridTerrainProvider(
        [[0, 10, 20], [10, 20, 30], [20, 30, -9999]],
        west_deg=0,
        south_deg=0,
        longitude_step_deg=1,
        latitude_step_deg=1,
        spatial_reference=WGS84_MSL,
    )
    assert grid.elevation_msl(0.5, 0.5).elevation_msl_m == pytest.approx(10)
    with pytest.raises(ValueError):
        grid.elevation_msl(1.5, 1.5)
    with pytest.raises(ValueError):
        grid.elevation_msl(5, 5)


def test_obstacle_height_and_index():
    with pytest.raises(ValueError):
        AviationPoint("x", WGS84_MSL, None, longitude_deg=2, latitude_deg=3)
    o = AviationPoint("x", WGS84_MSL, 20, longitude_deg=2, latitude_deg=3)
    assert ObstacleIndex([o]).query_bbox(1, 2, 3, 4) == (o,)


def test_airspace_time_vertical_contract():
    now = datetime.now(timezone.utc)
    volume = AirspaceVolume(
        "x",
        (),
        VerticalLimit(10, "AGL"),
        VerticalLimit(50, "FL", "FL"),
        False,
        WGS84_MSL,
        valid_from=now,
    )
    assert volume.valid_at(now) and volume.lower.msl_m(100) == 110
    with pytest.raises(ValueError):
        volume.upper.msl_m()
    assert volume.upper.msl_m(pressure_model=PressureModel.ISA) == pytest.approx(1524)


def test_near_wind_mean_not_duplicated():
    wind = CompositeNearSurfaceWind(
        NearSurfaceWindDataset([NearSurfaceWindSample(1, 2, 3)]), (1, 0, 0)
    )
    assert wind.value((0, 0, 10), 0, (0.5, 0, 0)) == pytest.approx((2.5, 2, 3))


def test_capsule_and_finite_cylinder_counterexamples():
    bounds = VehicleBounds(0.1)
    capsule = Capsule((0, 0, 0), (10, 0, 0), 0.1)
    assert swept_collision((5, -2, 0), (5, 2, 0), bounds, capsule) is not None
    cylinder = Cylinder((0, 0, 0), 1, 5, 6)
    assert swept_collision((-2, 0, 0), (2, 0, 0), bounds, cylinder) is None
    assert swept_collision((-2, 0, 5.5), (2, 0, 5.5), bounds, cylinder) is not None


def test_terminal_slerp_normalized():
    q = quaternion_slerp((1, 0, 0, 0), (0, 0, 0, 1), 0.5)
    assert np.linalg.norm(q) == pytest.approx(1)

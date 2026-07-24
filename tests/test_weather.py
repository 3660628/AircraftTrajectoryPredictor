from __future__ import annotations

import hashlib

import numpy as np
import pytest
from Home.Environment.weather import (
    BoundaryPolicy,
    ContentAddressedCache,
    GriddedWindField,
    MissingDataPolicy,
    NetCDFWeatherSource,
    WeatherDataset,
)


class ExponentialPressure:
    def pressurePascalsAtAltitude(self, altitudeMeters):
        return float(np.exp(altitudeMeters))


def linear_weather():
    time = np.array([0.0, 10.0])
    pressure = np.exp(np.array([1.0, 3.0]))
    latitude = np.array([-10.0, 10.0])
    longitude = np.array([0.0, 120.0, 240.0])
    t, z, y, x = np.meshgrid(time, np.log(pressure), latitude, longitude, indexing="ij")
    return WeatherDataset(
        time,
        pressure,
        latitude,
        longitude,
        2 * t + 3 * z + 4 * y + 0.5 * x,
        -t + z - 2 * y + 0.25 * x,
    )


def test_pure_numpy_four_dimensional_linear_interpolation():
    field = GriddedWindField(linear_weather(), ExponentialPressure())
    east, north = field.componentsAt(2.0, 5.0, 60.0, 4.0)
    assert (east, north) == pytest.approx((64.0, 3.0))
    assert field.windAt(2.0, 5.0, 60.0, 4.0).componentsMetersPerSecond() == pytest.approx(
        (east, north)
    )


def test_longitude_is_periodic_across_dateline():
    field = GriddedWindField(linear_weather(), ExponentialPressure())
    assert field.componentsAt(2.0, 0.0, -60.0, 0.0) == pytest.approx(
        field.componentsAt(2.0, 0.0, 300.0, 0.0)
    )


def test_boundary_and_missing_policies_are_explicit():
    dataset = linear_weather()
    with pytest.raises(ValueError, match="latitude"):
        GriddedWindField(dataset, ExponentialPressure()).componentsAt(2.0, 20.0, 0.0, 0.0)
    clamped = GriddedWindField(dataset, ExponentialPressure(), BoundaryPolicy.CLAMP)
    assert clamped.componentsAt(2.0, 20.0, 0.0, 0.0) == pytest.approx(
        clamped.componentsAt(2.0, 10.0, 0.0, 0.0)
    )
    u = dataset.uMetersPerSecond.copy()
    u[0, 0, 0, 0] = np.nan
    missing = WeatherDataset(
        dataset.timeSeconds,
        dataset.pressurePascals,
        dataset.latitudeDegrees,
        dataset.longitudeDegrees,
        u,
        dataset.vMetersPerSecond,
    )
    with pytest.raises(ValueError, match="missing"):
        GriddedWindField(missing, ExponentialPressure()).componentsAt(1.0, -10.0, 0.0, 0.0)
    nearest = GriddedWindField(
        missing, ExponentialPressure(), missingDataPolicy=MissingDataPolicy.NEAREST
    )
    assert np.isfinite(nearest.componentsAt(2.0, 0.0, 60.0, 5.0)).all()


def test_content_addressed_cache_is_idempotent(tmp_path):
    cache = ContentAddressedCache(tmp_path)
    first = cache.put(b"weather", ".nc")
    second = cache.put(b"weather", ".nc")
    assert (
        first == second
        and first.name == hashlib.sha256(b"weather").hexdigest() + ".nc"
        and first.read_bytes() == b"weather"
    )


def test_runtime_generated_netcdf_import(tmp_path):
    xr = pytest.importorskip("xarray")
    pytest.importorskip("netCDF4")
    dataset = linear_weather()
    path = tmp_path / "weather.nc"
    xr.Dataset(
        {
            "eastward_wind": (("time", "level", "lat", "lon"), dataset.uMetersPerSecond),
            "northward_wind": (("time", "level", "lat", "lon"), dataset.vMetersPerSecond),
        },
        coords={
            "time": np.array(["2026-01-01T00:00", "2026-01-01T00:00:10"], dtype="datetime64[s]"),
            "level": ("level", dataset.pressurePascals / 100.0, {"units": "hPa"}),
            "lat": dataset.latitudeDegrees,
            "lon": np.array([-120.0, 0.0, 120.0]),
        },
    ).to_netcdf(path)
    imported = NetCDFWeatherSource().load(path)
    assert imported.uMetersPerSecond.shape == (
        2,
        2,
        2,
        3,
    ) and imported.timeSeconds.tolist() == pytest.approx([0.0, 10.0])
    assert imported.pressurePascals == pytest.approx(dataset.pressurePascals)
    assert imported.longitudeDegrees.tolist() == pytest.approx([0.0, 120.0, 240.0])

"""Conversion of CF-like xarray datasets to the canonical weather model."""

from __future__ import annotations

from datetime import datetime, timezone

import numpy as np

from .models import WeatherDataset

_COORDINATES = {
    "time": ("time", "valid_time"),
    "pressure": ("pressure", "air_pressure", "isobaricInhPa", "isobaric", "level", "plev"),
    "latitude": ("latitude", "lat"),
    "longitude": ("longitude", "lon"),
}
_VARIABLES = {
    "u": ("u", "ua", "eastward_wind", "u_component_of_wind"),
    "v": ("v", "va", "northward_wind", "v_component_of_wind"),
}


def _find(dataset, candidates, kind):
    for name in candidates:
        if name in dataset:
            return name
    for name, variable in dataset.variables.items():
        standard = variable.attrs.get("standard_name")
        axis = variable.attrs.get("axis")
        if standard in candidates or axis == kind:
            return name
    raise ValueError(f"CF dataset has no recognizable {kind.lower()} coordinate/variable")


def _time_seconds(values):
    values = np.asarray(values)
    if np.issubdtype(values.dtype, np.datetime64):
        origin = values.reshape(-1)[0].astype("datetime64[ns]")
        seconds = (values.astype("datetime64[ns]") - origin) / np.timedelta64(1, "s")
        stamp = int(origin.astype(np.int64)) / 1e9
        return np.asarray(seconds, dtype=float), datetime.fromtimestamp(stamp, timezone.utc)
    return np.asarray(values, dtype=float), None


def normalize_cf_dataset(
    dataset,
    *,
    dataset_key=None,
    parent_digest=None,
    importer_recipe="cf-normalize",
    importer_version="1",
) -> WeatherDataset:
    """Normalize an xarray-compatible CF dataset without importing xarray here."""
    names = {key: _find(dataset, values, key.upper()[0]) for key, values in _COORDINATES.items()}
    u_name = _find(dataset, _VARIABLES["u"], "U")
    v_name = _find(dataset, _VARIABLES["v"], "V")
    order = [names[key] for key in ("time", "pressure", "latitude", "longitude")]
    try:
        u = np.asarray(dataset[u_name].transpose(*order).values, dtype=float)
        v = np.asarray(dataset[v_name].transpose(*order).values, dtype=float)
    except ValueError as error:
        raise ValueError(
            "wind variables must use time, pressure, latitude and longitude"
        ) from error
    time, reference = _time_seconds(dataset[names["time"]].values)
    pressure_variable = dataset[names["pressure"]]
    pressure = np.array(pressure_variable.values, dtype=float, copy=True)
    units = str(pressure_variable.attrs.get("units", "")).lower()
    if units in {"hpa", "hectopascal", "hectopascals", "millibar", "mbar"} or (
        not units and np.nanmax(pressure) < 2000.0
    ):
        pressure *= 100.0
    elif units not in {"pa", "pascal", "pascals", ""}:
        raise ValueError(f"unsupported pressure units: {units}")
    latitude_variable = dataset[names["latitude"]]
    longitude_variable = dataset[names["longitude"]]
    latitude_units = str(latitude_variable.attrs.get("units", "degrees_north")).lower()
    longitude_units = str(longitude_variable.attrs.get("units", "degrees_east")).lower()
    if latitude_units not in {"degree_north", "degrees_north", "degree", "degrees"}:
        raise ValueError(f"unsupported latitude units: {latitude_units}")
    if longitude_units not in {"degree_east", "degrees_east", "degree", "degrees"}:
        raise ValueError(f"unsupported longitude units: {longitude_units}")
    latitude = np.asarray(latitude_variable.values, dtype=float)
    longitude = np.mod(np.asarray(longitude_variable.values, dtype=float), 360.0)
    for variable_name, values in ((u_name, u), (v_name, v)):
        wind_units = str(dataset[variable_name].attrs.get("units", "m s-1")).lower()
        if wind_units not in {"m s-1", "m/s", "meter second-1", "metre second-1"}:
            raise ValueError(f"unsupported wind units for {variable_name}: {wind_units}")
    axes = [time, pressure, latitude, longitude]
    arrays = [u, v]
    for dimension, axis in enumerate(axes):
        indices = np.argsort(axis, kind="stable")
        axis = axis[indices]
        if np.any(np.diff(axis) <= 0.0):
            raise ValueError(f"duplicate values in normalized {order[dimension]} coordinate")
        axes[dimension] = axis
        arrays = [np.take(array, indices, axis=dimension) for array in arrays]
    return WeatherDataset(
        *axes,
        *arrays,
        referenceTime=reference,
        datasetKey=dataset_key,
        parentDigest=parent_digest,
        importerRecipe=importer_recipe,
        importerVersion=importer_version,
    )

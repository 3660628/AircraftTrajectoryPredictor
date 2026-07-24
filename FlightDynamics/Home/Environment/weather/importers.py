"""Optional NetCDF and GRIB2 weather importers."""

from __future__ import annotations

from pathlib import Path

from .models import WeatherDataset
from .normalize import normalize_cf_dataset


def _xarray():
    try:
        import xarray as xr
    except ImportError as error:
        raise ImportError("weather import requires the 'weather' extra") from error
    return xr


class NetCDFWeatherSource:
    def load(self, location: str | Path) -> WeatherDataset:
        xr = _xarray()
        with xr.open_dataset(location, decode_cf=True) as dataset:
            return normalize_cf_dataset(dataset.load())


class CfgribWeatherSource:
    """GRIB2 importer; cfgrib and its ecCodes runtime are optional."""

    def __init__(self, backendKwargs: dict | None = None):
        self.backendKwargs = dict(backendKwargs or {})

    def load(self, location: str | Path) -> WeatherDataset:
        xr = _xarray()
        try:
            with xr.open_dataset(
                location, engine="cfgrib", backend_kwargs=self.backendKwargs
            ) as dataset:
                return normalize_cf_dataset(dataset.load())
        except (ImportError, ValueError) as error:
            if "cfgrib" in str(error).lower() or isinstance(error, ImportError):
                raise ImportError("GRIB2 import requires cfgrib and ecCodes") from error
            raise

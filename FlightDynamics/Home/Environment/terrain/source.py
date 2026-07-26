"""Optional raster sources and metadata-only reference bindings."""

from dataclasses import dataclass
from pathlib import Path

from Home.Data.spatial import SpatialReference

from .provider import GridTerrainProvider


@dataclass(frozen=True, slots=True)
class LocalDemBinding:
    path: Path
    spatial_reference: SpatialReference
    source_id: str

    def __post_init__(self):
        self.spatial_reference.require_runtime_authority("terrain")


class GeoTiffTerrainSource:
    def load(self, binding: LocalDemBinding):
        try:
            import rasterio
        except ImportError as exc:
            raise RuntimeError("GeoTIFF/COG terrain requires optional 'rasterio'") from exc
        with rasterio.open(binding.path) as src:
            values = src.read(1)
            transform = src.transform
            return GridTerrainProvider(
                values,
                west_deg=transform.c,
                south_deg=transform.f + transform.e * (src.height - 1),
                longitude_step_deg=transform.a,
                latitude_step_deg=abs(transform.e),
                spatial_reference=binding.spatial_reference,
                source_id=binding.source_id,
            )


@dataclass(frozen=True, slots=True)
class NasaBsfReference:
    metadata: dict
    role: str = "reference-only"

    def as_runtime_authority(self):
        raise ValueError("NASA BSF datum is unknown; reference parser cannot be runtime authority")

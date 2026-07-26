from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class TerrainSample:
    elevation_msl_m: float
    uncertainty_m: float | None = None
    source_id: str = "unknown"

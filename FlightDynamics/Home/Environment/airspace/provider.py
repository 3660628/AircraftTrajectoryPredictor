from __future__ import annotations

from datetime import datetime

from Home.Data.spatial import SpatialReference

from .models import AirspaceVolume, VerticalLimit


class GeoJsonAirspaceProvider:
    def __init__(self, volumes):
        self.volumes = tuple(volumes)

    @classmethod
    def from_geojson(cls, document, spatial_reference: SpatialReference):
        volumes = []
        for feature in document.get("features", []):
            geometry = feature["geometry"]
            kind = geometry["type"]
            if kind not in {"Polygon", "MultiPolygon"}:
                raise ValueError("airspace requires Polygon or MultiPolygon")
            coords = (
                geometry["coordinates"] if kind == "MultiPolygon" else [geometry["coordinates"]]
            )
            p = feature.get("properties", {})

            def limit(name):
                v = p[name]
                return VerticalLimit(float(v["value"]), v["reference"], v.get("unit", "m"))

            volumes.append(
                AirspaceVolume(
                    str(p.get("id", len(volumes))),
                    tuple(
                        tuple(tuple(tuple(x) for x in ring) for ring in polygon)
                        for polygon in coords
                    ),
                    limit("lower"),
                    limit("upper"),
                    bool(p["allowed"]),
                    spatial_reference,
                    _time(p.get("valid_from")),
                    _time(p.get("valid_until")),
                )
            )
        return cls(volumes)

    def active(self, when):
        return tuple(v for v in self.volumes if v.valid_at(when))


def _time(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None

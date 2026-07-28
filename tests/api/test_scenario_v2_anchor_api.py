from __future__ import annotations

import pytest
from Home.api.schemas import UASMissionConfig
from pydantic import ValidationError

pytestmark = pytest.mark.api


def test_api_keeps_legacy_local_only_default_and_validates_wgs84_anchor():
    legacy = UASMissionConfig(
        vehicle_type="multirotor",
        waypoints=[{"east_m": 0, "north_m": 0, "up_m": 20}],
    )
    assert legacy.frame_mode == "local-only" and legacy.anchor is None

    with pytest.raises(ValidationError, match="requires anchor"):
        UASMissionConfig(
            vehicle_type="multirotor",
            frame_mode="wgs84",
            waypoints=[{"east_m": 0, "north_m": 0, "up_m": 20}],
        )
    with pytest.raises(ValidationError, match="finite"):
        UASMissionConfig(
            vehicle_type="multirotor",
            frame_mode="wgs84",
            anchor={
                "latitude_degrees": 43.6,
                "longitude_degrees": 1.44,
                "orthometric_height_m": float("inf"),
                "geoid_offset_m": 0,
                "horizontal_datum": "WGS84",
                "vertical_datum": "EGM96",
            },
            waypoints=[{"east_m": 0, "north_m": 0, "up_m": 20}],
        )

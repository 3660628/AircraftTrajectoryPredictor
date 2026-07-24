from __future__ import annotations

import pytest

from Home.Guidance.GraphFile import Graph
from Home.Guidance.WayPointFile import WayPoint


@pytest.fixture
def synthetic_trajectory() -> Graph:
    """Small trajectory fixture with no dependency on redistributable BADA data."""
    graph = Graph()
    points = [
        WayPoint("DEPARTURE", 43.60, 1.40, 150.0),
        WayPoint("TOP-OF-CLIMB", 44.00, 2.00, 3_000.0),
        WayPoint("ARRIVAL", 44.40, 2.60, 180.0),
    ]
    for elapsed, point in zip((0.0, 300.0, 620.0), points):
        point.setElapsedTimeSeconds(elapsed)
        graph.addVertex(point)
    return graph

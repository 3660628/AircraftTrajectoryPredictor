"""Pluggable route providers; no network access is performed by default."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from Home.Environment.AirportDatabaseFile import AirportsDatabase
from Home.Environment.WayPointsDatabaseFile import WayPointsDatabase


@dataclass(frozen=True)
class RoutePoint:
    name: str
    latitudeDegrees: float
    longitudeDegrees: float

    def asLegacyDict(self):
        return {"Name": self.name, "latitude": self.latitudeDegrees,
                "longitude": self.longitudeDegrees}


@dataclass(frozen=True)
class PlannedRoute:
    departure: str
    destination: str
    requestedFlightLevel: str
    points: tuple[RoutePoint, ...]
    source: str


class RouteProvider(ABC):
    @abstractmethod
    def findRoute(self, departure, destination, requestedFlightLevel):
        raise NotImplementedError


class OfflineTeachingRouteProvider(RouteProvider):
    """A deterministic nearest-to-great-circle planner for teaching/offline use."""

    def __init__(self, waypointDatabase=None, airportDatabase=None,
                 corridorWidthDegrees=1.5, maximumFixes=12):
        self.waypointDatabase = waypointDatabase or WayPointsDatabase()
        self.airportDatabase = airportDatabase or AirportsDatabase()
        self.corridorWidthDegrees = float(corridorWidthDegrees)
        self.maximumFixes = int(maximumFixes)

    def findRoute(self, departure, destination, requestedFlightLevel):
        if not str(requestedFlightLevel).startswith("FL"):
            raise ValueError("requested flight level must use FLxxx syntax")
        if not self.airportDatabase.read() or not self.waypointDatabase.read():
            raise ValueError("offline navigation databases are unavailable")
        start = self.airportDatabase.getAirportFromICAOCode(str(departure).upper())
        end = self.airportDatabase.getAirportFromICAOCode(str(destination).upper())
        if start is None or end is None:
            raise ValueError("unknown departure or destination airport")
        candidates = []
        for waypoint in self.waypointDatabase.getWayPoints():
            progress, crossTrack = _project(start, end, waypoint)
            if 0.0 < progress < 1.0 and crossTrack <= self.corridorWidthDegrees:
                candidates.append((progress, waypoint))
        candidates.sort(key=lambda item: item[0])
        if len(candidates) > self.maximumFixes:
            step = len(candidates) / float(self.maximumFixes)
            candidates = [candidates[int(i*step)] for i in range(self.maximumFixes)]
        points = tuple(RoutePoint(w.getName(), w.getLatitudeDegrees(),
                                  w.getLongitudeDegrees()) for _, w in candidates)
        return PlannedRoute(str(departure).upper(), str(destination).upper(),
                            str(requestedFlightLevel), points, "offline-teaching")


def _project(start, end, point):
    x1, y1 = start.getLongitudeDegrees(), start.getLatitudeDegrees()
    x2, y2 = end.getLongitudeDegrees(), end.getLatitudeDegrees()
    px, py = point.getLongitudeDegrees(), point.getLatitudeDegrees()
    dx, dy = x2-x1, y2-y1
    denominator = dx*dx + dy*dy
    if denominator == 0.0:
        return 0.0, float("inf")
    progress = ((px-x1)*dx + (py-y1)*dy) / denominator
    projectedX, projectedY = x1+progress*dx, y1+progress*dy
    return progress, ((px-projectedX)**2 + (py-projectedY)**2) ** 0.5


class RouteFinder:
    """Compatibility facade around a RouteProvider."""

    def __init__(self, provider=None):
        self.provider = provider or OfflineTeachingRouteProvider()
        self.route = None
        self.Adep = None
        self.Ades = None

    def isConnected(self):
        return True  # means the selected local provider is available

    def findRoute(self, Adep, Ades, RFL):
        self.Adep, self.Ades = Adep, Ades
        self.route = self.provider.findRoute(Adep, Ades, RFL)
        return True

    def getRouteAsList(self):
        return [] if self.route is None else [point.asLegacyDict() for point in self.route.points]

    def insertWayPointsInDatabase(self, wayPointsDb):
        for fix in self.getRouteAsList():
            wayPointsDb.insertWayPoint(fix["Name"], fix["latitude"], fix["longitude"])

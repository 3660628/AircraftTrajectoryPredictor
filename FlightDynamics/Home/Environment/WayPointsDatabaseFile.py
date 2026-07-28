# -*- coding: UTF-8 -*-
"""OurAirports navaids adapter plus a small project route-fix supplement."""

from __future__ import annotations

import re
from pathlib import Path

from Home.Environment.data_sources import read_csv_rows, resolve_data_path
from Home.exceptions import AmbiguousWaypointError, UnknownWaypointError
from Home.Guidance.WayPointFile import WayPoint

fieldNames = ["ident", "name", "type", "latitude_deg", "longitude_deg"]
_FIX_FIELDS = ["ident", "name", "type", "latitude_deg", "longitude_deg", "source"]


def convertDegreeMinuteSecondToDecimal(DegreeMinuteSecond="43-40-51.00-N"):
    """Convert a DMS value with a leading or trailing compass direction."""
    if not isinstance(DegreeMinuteSecond, str):
        raise TypeError("Degrees Minutes Seconds value must be a string")
    value = DegreeMinuteSecond.strip().upper().replace("°", "-").replace("'", "-").replace('"', "")
    match = re.fullmatch(r"([NSEW])?([0-9]+)-([0-9]+)-([0-9]+(?:\.[0-9]+)?)-?([NSEW])?", value)
    if match is None or bool(match.group(1)) == bool(match.group(5)):
        raise ValueError("unexpected Degrees Minutes Seconds format")
    direction = match.group(1) or match.group(5)
    degrees, minutes, seconds = float(match.group(2)), float(match.group(3)), float(match.group(4))
    if minutes >= 60 or seconds >= 60:
        raise ValueError("unexpected Degrees Minutes Seconds format")
    decimal = degrees + minutes / 60.0 + seconds / 3600.0
    return -decimal if direction in ("S", "W") else decimal


def _coordinate(value):
    text = str(value).strip()
    try:
        return float(text)
    except ValueError:
        return convertDegreeMinuteSecondToDecimal(text)


class WayPointsDatabase(object):
    """Read all navaid candidates and resolve duplicate identifiers safely."""

    DISAMBIGUATION_MARGIN_METERS = 50_000.0

    def __init__(
        self,
        file_path: str | Path | None = None,
        supplemental_path: str | Path | None = None,
    ):
        self.className = self.__class__.__name__
        self.FilePath = str(resolve_data_path(file_path, "WayPoints.csv"))
        self.SupplementalFilePath = str(resolve_data_path(supplemental_path, "route_fixes.csv"))
        self.FilesFolder = str(Path(self.FilePath).parent)
        self.WayPointsDict = {}
        self.WayPointCandidates = {}
        self.ColumnNames = {name: index for index, name in enumerate(fieldNames)}
        self.lastResolutionWorkUnits = 0

    def _load(self, path, required_fields):
        for row in read_csv_rows(Path(path), required_fields):
            ident = row["ident"].strip().upper()
            if not ident:
                continue
            try:
                latitude = float(row["latitude_deg"])
                longitude = float(row["longitude_deg"])
            except (TypeError, ValueError):
                continue
            waypoint = WayPoint(ident, latitude, longitude)
            self.WayPointCandidates.setdefault(ident, []).append(waypoint)
            self.WayPointsDict.setdefault(ident, waypoint)

    def read(self):
        self.WayPointsDict.clear()
        self.WayPointCandidates.clear()
        try:
            supplement = Path(self.SupplementalFilePath)
            # Curated regional fixes load first so globally duplicated navaid identifiers
            # cannot select an unrelated station from another country.
            if supplement.is_file():
                self._load(supplement, _FIX_FIELDS)
            self._load(self.FilePath, fieldNames)
            return True
        except (OSError, ValueError):
            self.WayPointsDict.clear()
            self.WayPointCandidates.clear()
            return False

    def getWayPointCandidates(self, Name):
        if not isinstance(Name, str) or not Name.strip():
            raise AssertionError("way point name must be a non-empty string")
        return tuple(self.WayPointCandidates.get(Name.strip().upper(), ()))

    def getWayPoint(self, Name, previous=None, following=None):
        """Resolve an ident using route continuity, never source ordering."""
        ident = Name.strip().upper() if isinstance(Name, str) else ""
        if not ident:
            raise AssertionError("way point name must be a non-empty string")
        candidates = self.getWayPointCandidates(ident)
        if not candidates:
            return None
        if len(candidates) == 1:
            return candidates[0]
        anchors = [point for point in (previous, following) if point is not None]
        if not anchors:
            raise AmbiguousWaypointError(
                f"ambiguous waypoint {ident!r}: {len(candidates)} candidates and no route context"
            )
        ranked = sorted(
            (sum(candidate.getDistanceMetersTo(anchor) for anchor in anchors), candidate)
            for candidate in candidates
        )
        if len(ranked) > 1 and ranked[1][0] - ranked[0][0] < self.DISAMBIGUATION_MARGIN_METERS:
            raise AmbiguousWaypointError(
                f"ambiguous waypoint {ident!r}: route context does not select a unique candidate"
            )
        return ranked[0][1]


    def resolveWayPoints(self, names, start=None, end=None):
        """Resolve a route with layered dynamic programming and global ambiguity checks."""
        normalized = [name.strip().upper() for name in names]
        candidate_sets = []
        for ident in normalized:
            candidates = self.getWayPointCandidates(ident)
            if not candidates:
                raise UnknownWaypointError(f"unknown waypoint {ident!r}")
            candidate_sets.append(candidates)
        self.lastResolutionWorkUnits = 0
        if not candidate_sets:
            return []

        distance_cache = {}

        def distance(first, second):
            key = (id(first), id(second))
            if key not in distance_cache:
                distance_cache[key] = first.getDistanceMetersTo(second)
            return distance_cache[key]

        # Each node retains the two cheapest complete, distinct paths ending there.
        # Candidate indexes form a deterministic tie-break independent of object ordering.
        layer = []
        for candidate_index, candidate in enumerate(candidate_sets[0]):
            initial_cost = distance(start, candidate) if start is not None else 0.0
            layer.append([(initial_cost, (candidate_index,), (candidate,))])
            if start is not None:
                self.lastResolutionWorkUnits += 1

        for candidates in candidate_sets[1:]:
            next_layer = []
            for candidate_index, candidate in enumerate(candidates):
                alternatives = []
                for previous_paths in layer:
                    for previous_cost, previous_key, previous_path in previous_paths:
                        alternatives.append((
                            previous_cost + distance(previous_path[-1], candidate),
                            previous_key + (candidate_index,),
                            previous_path + (candidate,),
                        ))
                        self.lastResolutionWorkUnits += 1
                alternatives.sort(key=lambda item: (item[0], item[1]))
                next_layer.append(alternatives[:2])
            layer = next_layer

        complete_paths = []
        for alternatives in layer:
            for cost, path_key, path in alternatives:
                if end is not None:
                    cost += distance(path[-1], end)
                    self.lastResolutionWorkUnits += 1
                complete_paths.append((cost, path_key, path))
        complete_paths.sort(key=lambda item: (item[0], item[1]))

        if (len(complete_paths) > 1 and
                complete_paths[1][0] - complete_paths[0][0] < self.DISAMBIGUATION_MARGIN_METERS):
            ambiguous = next(
                (name for name, candidates in zip(normalized, candidate_sets) if len(candidates) > 1),
                normalized[0],
            )
            raise AmbiguousWaypointError(
                f"ambiguous waypoint {ambiguous!r}: route context does not select a unique candidate"
            )
        return list(complete_paths[0][2])

    def hasWayPoint(self, Name):
        if not isinstance(Name, str) or not Name:
            raise AssertionError("way point name must be a non-empty string")
        return Name.strip().upper() in self.WayPointsDict

    def getWayPoints(self):
        yield from self.WayPointsDict.values()

    def insertWayPoint(self, wayPointName, Latitude, Longitude):
        """Insert a waypoint in memory; source CSV files are never modified."""
        if not isinstance(wayPointName, str) or not wayPointName.strip():
            raise AssertionError("way point name must be a non-empty string")
        ident = wayPointName.strip().upper()
        if ident in self.WayPointCandidates:
            return False
        waypoint = WayPoint(ident, _coordinate(Latitude), _coordinate(Longitude))
        self.WayPointsDict[ident] = waypoint
        self.WayPointCandidates[ident] = [waypoint]
        return True

    def getNumberOfWayPoints(self):
        return len(self.WayPointsDict)

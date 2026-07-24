# -*- coding: UTF-8 -*-
"""OurAirports navaids adapter plus a small project route-fix supplement."""

from __future__ import annotations

import re
from pathlib import Path

from Home.Environment.data_sources import read_csv_rows, resolve_data_path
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
    """Read navaids in source order; the first duplicate ident wins."""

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
        self.ColumnNames = {name: index for index, name in enumerate(fieldNames)}

    def _load(self, path, required_fields):
        for row in read_csv_rows(Path(path), required_fields):
            ident = row["ident"].strip().upper()
            if not ident or ident in self.WayPointsDict:
                continue
            try:
                latitude = float(row["latitude_deg"])
                longitude = float(row["longitude_deg"])
            except (TypeError, ValueError):
                continue
            self.WayPointsDict[ident] = WayPoint(ident, latitude, longitude)

    def read(self):
        self.WayPointsDict.clear()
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
            return False

    def getWayPoint(self, Name):
        if not isinstance(Name, str) or not Name:
            raise AssertionError("way point name must be a non-empty string")
        return self.WayPointsDict.get(Name.strip().upper())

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
        if ident in self.WayPointsDict:
            return False
        self.WayPointsDict[ident] = WayPoint(ident, _coordinate(Latitude), _coordinate(Longitude))
        return True

    def getNumberOfWayPoints(self):
        return len(self.WayPointsDict)

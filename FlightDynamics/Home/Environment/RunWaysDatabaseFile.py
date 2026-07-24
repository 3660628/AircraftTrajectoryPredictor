"""OurAirports runways CSV adapter."""

from __future__ import annotations

from pathlib import Path

from Home.Environment.data_sources import read_csv_rows, resolve_data_path
from Home.exceptions import RunwayNotFoundError

fieldNames = [
    "id", "airport_ref", "airport_ident", "length_ft", "width_ft", "surface",
    "lighted", "closed", "le_ident", "le_latitude_deg", "le_longitude_deg",
    "le_elevation_ft", "le_heading_degT", "le_displaced_threshold_ft",
    "he_ident", "he_latitude_deg", "he_longitude_deg", "he_elevation_ft",
    "he_heading_degT", "he_displaced_threshold_ft",
]
Feet2Meter = 0.3048


class RunWay(object):
    def __init__(self, Name, airportICAOcode, LengthFeet, TrueHeadingDegrees,
                 LatitudeDegrees, LongitudeDegrees):
        self.className = self.__class__.__name__
        self.Name = str(Name)
        self.airportICAOcode = str(airportICAOcode)
        self.LengthFeet = float(LengthFeet)
        self.TrueHeadingDegrees = float(TrueHeadingDegrees)
        self.LatitudeDegrees = float(LatitudeDegrees)
        self.LongitudeDegrees = float(LongitudeDegrees)
        assert self.Name and self.airportICAOcode and self.LengthFeet > 0.0
        assert -360.0 <= self.TrueHeadingDegrees <= 360.0
        assert -90.0 <= self.LatitudeDegrees <= 90.0
        assert -180.0 <= self.LongitudeDegrees <= 180.0

    def getName(self): return self.Name
    def getAirportICAOcode(self): return self.airportICAOcode
    def getLengthMeters(self): return self.LengthFeet * Feet2Meter
    def getTrueHeadingDegrees(self): return self.TrueHeadingDegrees
    def getLatitudeDegrees(self): return self.LatitudeDegrees
    def getLongitudeDegrees(self): return self.LongitudeDegrees

    def __str__(self):
        return (f"{self.className}: runway= {self.Name} airport ICAO code= {self.airportICAOcode} "
                f"length= {self.LengthFeet:.2f} feet true heading= {self.TrueHeadingDegrees:.2f} degrees "
                f"latitude= {self.LatitudeDegrees:.2f} degrees longitude= {self.LongitudeDegrees:.2f} degrees")


def _runway_name(value):
    name = str(value or "").strip().split(".")[0].upper()
    if name and name[0].isdigit():
        index = 0
        while index < len(name) and name[index].isdigit():
            index += 1
        numeric, suffix = name[:index], name[index:]
        if numeric:
            name = numeric.zfill(2) + suffix
    return name


class RunWayDataBase(object):
    def __init__(self, file_path: str | Path | None = None):
        self.className = self.__class__.__name__
        self.FilePath = str(resolve_data_path(file_path, "RunWays.csv"))
        self.FilesFolder = str(Path(self.FilePath).parent)
        self.ColumnNames = {name: index for index, name in enumerate(fieldNames)}
        self.runWaysDb = {}
        self.sheet = None  # Compatibility marker: non-None after read().

    @staticmethod
    def _make_end(row, prefix):
        required = (f"{prefix}_ident", f"{prefix}_latitude_deg", f"{prefix}_longitude_deg", f"{prefix}_heading_degT")
        if not row.get("airport_ident", "").strip() or not row.get("length_ft", "").strip():
            return None
        if any(not row.get(name, "").strip() for name in required):
            return None
        return RunWay(
            _runway_name(row[f"{prefix}_ident"]), row["airport_ident"].strip().upper(),
            float(row["length_ft"]), float(row[f"{prefix}_heading_degT"]),
            float(row[f"{prefix}_latitude_deg"]), float(row[f"{prefix}_longitude_deg"]),
        )

    def getInternalRunWays(self, rowValues):
        if not isinstance(rowValues, dict):
            rowValues = {name: str(rowValues[index]) for name, index in self.ColumnNames.items()}
        result = {}
        for prefix in ("le", "he"):
            try:
                runway = self._make_end(rowValues, prefix)
            except (TypeError, ValueError, AssertionError):
                runway = None
            if runway is not None:
                result[runway.getName()] = runway
        return result

    def read(self):
        self.runWaysDb.clear()
        try:
            for row in read_csv_rows(Path(self.FilePath), fieldNames):
                if row.get("closed", "").strip() == "1":
                    continue
                airport = row["airport_ident"].strip().upper()
                if not airport:
                    continue
                destination = self.runWaysDb.setdefault(airport, {})
                for name, runway in self.getInternalRunWays(row).items():
                    destination.setdefault(name, runway)
            self.sheet = True
            return True
        except (OSError, ValueError):
            self.runWaysDb.clear()
            self.sheet = None
            return False

    def _airport(self, airportICAOcode):
        if self.sheet is None:
            raise AssertionError("runway database must be read first")
        if not isinstance(airportICAOcode, str) or not airportICAOcode:
            raise AssertionError("airport ICAO code must be a non-empty string")
        return self.runWaysDb.get(airportICAOcode.strip().upper(), {})

    def getAirportRunways(self, airportICAOcode, runwayLengthFeet=0.0):
        return self.findAirportRunWays(airportICAOcode, runwayLengthFeet)

    def hasRunWays(self, airportICAOcode):
        return bool(self._airport(airportICAOcode))

    def getRunWaysAsDict(self, airportICAOcode):
        return dict(self._airport(airportICAOcode))

    def getRunWays(self, airportICAOcode):
        yield from self._airport(airportICAOcode).values()

    def findAirportRunWays(self, airportICAOcode, runwayLengthFeet=0.0):
        return {
            name: runway for name, runway in self._airport(airportICAOcode).items()
            if runwayLengthFeet <= 0.0 or runway.LengthFeet > runwayLengthFeet
        }

    def getFilteredRunWays(self, airportICAOcode, runwayName=""):
        runways = self._airport(airportICAOcode)
        normalized = _runway_name(runwayName)
        if normalized:
            if normalized in runways:
                return runways[normalized]
            raise RunwayNotFoundError(
                f"runway {normalized!r} not found at airport {airportICAOcode.strip().upper()!r}"
            )
        return next(iter(runways.values()), None)

    def __getitem__(self, key):
        return self.runWaysDb.get(str(key).strip().upper())

    def __str__(self):
        return f"{self.className}:RunWay DataBase= {self.FilePath}"

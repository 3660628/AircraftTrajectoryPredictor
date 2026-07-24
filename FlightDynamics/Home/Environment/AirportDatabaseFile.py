# -*- coding: UTF-8 -*-
"""OpenFlights airport database adapter."""

from __future__ import annotations

from pathlib import Path

from Home.Environment.data_sources import resolve_data_path
from Home.Guidance.WayPointFile import Airport

fieldNames = [
    "Airport ID", "Airport Name", "City", "Country", "IATA/FAA", "ICAO Code",
    "LatitudeDegrees", "LongitudeDegrees", "AltitudeFeet", "TimeZone", "DST",
]
feetToMeters = 0.3048


class AirportsDatabase(object):
    """Read the legacy OpenFlights CSV while preserving the public API."""

    def __init__(self, file_path: str | Path | None = None):
        self.className = self.__class__.__name__
        self.FilePath = str(resolve_data_path(file_path, "Airports.csv"))
        self.airportsFilesFolder = str(Path(self.FilePath).parent)
        self.airportsDb = {}
        self.countriesDb = []

    def read(self):
        self.airportsDb.clear()
        self.countriesDb.clear()
        try:
            # Airports.csv has no header, so assign the documented OpenFlights fields.
            import csv
            with Path(self.FilePath).open("r", encoding="utf-8-sig", newline="") as stream:
                rows = csv.DictReader(stream, fieldnames=fieldNames)
                for row in rows:
                    code = row["ICAO Code"].strip().upper()
                    normalized = {key: (value or "").strip() for key, value in row.items()}
                    normalized["ICAO Code"] = code
                    self.airportsDb[code] = normalized
                    country = normalized["Country"]
                    if country not in self.countriesDb:
                        self.countriesDb.append(country)
            return True
        except (OSError, csv.Error, TypeError, ValueError):
            self.airportsDb.clear()
            self.countriesDb.clear()
            return False

    @staticmethod
    def _to_airport(row):
        return Airport(
            Name=row["City"] + "-" + row["Airport Name"],
            LatitudeDegrees=row["LatitudeDegrees"],
            LongitudeDegrees=row["LongitudeDegrees"],
            fieldElevationAboveSeaLevelMeters=float(row["AltitudeFeet"]) * feetToMeters,
            ICAOcode=row["ICAO Code"],
            Country=row["Country"],
        )

    def getAirportsFromCountry(self, Country=""):
        for row in self.airportsDb.values():
            if row["Country"] == Country and row["ICAO Code"]:
                yield self._to_airport(row)

    def getAirports(self):
        for row in self.airportsDb.values():
            if row["ICAO Code"] and row["Country"]:
                yield self._to_airport(row)

    def dump(self):
        for row in self.airportsDb:
            print(row)

    def getNumberOfAirports(self):
        return len(self.airportsDb)

    def dumpCountry(self, Country="France"):
        for key, airport in self.airportsDb.items():
            if key.startswith("LF") and airport["Country"] == Country:
                print(airport)

    def getICAOCode(self, airportName=""):
        matches = [
            key for key, airport in self.airportsDb.items()
            if str(airportName).lower() in airport["Airport Name"].lower()
        ]
        return matches[0] if len(matches) == 1 else matches

    def getAirportFromICAOCode(self, ICAOcode=""):
        row = self.airportsDb.get(str(ICAOcode).strip().upper())
        return self._to_airport(row) if row is not None else None

    def getCountries(self):
        yield from self.countriesDb

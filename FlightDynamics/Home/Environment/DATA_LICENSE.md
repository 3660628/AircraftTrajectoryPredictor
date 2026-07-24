# Environment data sources

This directory contains adapters for several independently sourced data files.

- `Airports.csv` is the legacy OpenFlights airport database. OpenFlights publishes
  its database under the Open Database License (ODbL); consult
  <https://openflights.org/data.php> for attribution and current terms.
- `RunWays.csv` is an unmodified OurAirports `runways.csv` download.
- `WayPoints.csv` is an unmodified OurAirports `navaids.csv` download despite its
  historical local filename. OurAirports data is published in the public domain;
  see <https://ourairports.com/data/>.
- No third-party route-fix supplement is redistributed. Callers may inject their own
  compatible CSV through `WayPointsDatabase(..., supplemental_path=...)` when they
  have an appropriately licensed source.

These datasets are for software testing and trajectory examples only. They are not
certified aeronautical information and must not be used for real-world navigation.

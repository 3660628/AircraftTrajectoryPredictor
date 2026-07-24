# Environment data sources

This directory contains adapters for several independently sourced data files.

- `Airports.csv` is the legacy OpenFlights airport database. OpenFlights publishes
  its database under the Open Database License (ODbL); consult
  <https://openflights.org/data.php> for attribution and current terms.
- `RunWays.csv` is an unmodified OurAirports `runways.csv` download.
- `WayPoints.csv` is an unmodified OurAirports `navaids.csv` download despite its
  historical local filename. OurAirports data is published in the public domain;
  see <https://ourairports.com/data/>.
- `route_fixes.csv` is deliberately a tiny test/example supplement, not a complete
  or current global route-fix database. Its coordinates are minimal fixtures
  transcribed from the linked OpenNav records in each row for routes exercised by
  this project. Do not use it as an operational navigation source.

These datasets are for software testing and trajectory examples only. They are not
certified aeronautical information and must not be used for real-world navigation.

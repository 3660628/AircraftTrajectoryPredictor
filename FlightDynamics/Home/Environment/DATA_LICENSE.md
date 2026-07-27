# Environment Data Sources and Licenses

[English](DATA_LICENSE.md) | [简体中文](DATA_LICENSE.zh-CN.md)

> Scope: authoritative compliance notice for navigation data distributed in this package.

## Bundled files

- `Airports.csv` is a historical copy of the OpenFlights airport database. OpenFlights publishes the database under the Open Database License (ODbL); attribution and terms are available at <https://openflights.org/data.php>.
- `RunWays.csv` is a local copy derived from OurAirports `runways.csv`.
- `WayPoints.csv` retains a historical filename and contains data derived from OurAirports `navaids.csv`.

OurAirports states that its downloadable data are public domain. Source information and current terms are available at <https://ourairports.com/data/>. Users who redistribute a database or a derived database must evaluate and preserve all applicable attribution, notice, and database-right obligations, including the ODbL obligations that apply to the OpenFlights-derived file.

## External data

The project does not distribute a third-party route-fix supplement. A caller with appropriate rights may inject a compatible CSV through `WayPointsDatabase(..., supplemental_path=...)`. External BADA, weather, terrain, obstacle, airspace, and observational UAS data retain their original licenses. Loading, normalizing, calibrating against, or referencing them from this software does not grant redistribution rights or change their terms.

Do not commit licensed or access-controlled datasets merely because a local test can read them. Keep raw assets outside distributable package paths, record source and version, and include license metadata in dataset descriptors and run manifests where supported.

## Fitness and evidence limits

Bundled navigation files support software tests, research, and trajectory examples. They are not certified aeronautical information and carry no guarantee of completeness, currency, positional accuracy, or fitness for operational navigation. A parser pass or successful route calculation verifies software behavior only; it does not validate the physical or operational truth of the records.

See [`docs/EXTERNAL_DATA.md`](../../../docs/EXTERNAL_DATA.md) for acquisition, storage, and isolation rules.

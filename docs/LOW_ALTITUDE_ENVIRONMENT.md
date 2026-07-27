# Low-Altitude Environment Data Contract

[English](LOW_ALTITUDE_ENVIRONMENT.md) | [简体中文](LOW_ALTITUDE_ENVIRONMENT.zh-CN.md)

> Scope: spatial, provenance, runtime, and licensing boundaries for terrain, obstacles, airspace, and near-surface wind.

## Coordinates and vertical references

Horizontal geodetic output uses WGS 84; local dynamics use ENU. `ScenarioAnchor` states latitude, longitude, orthometric height, and geoid offset for WGS84/ECEF/ENU conversion. Trajectory altitude output is orthometric MSL; terrain clearance and wind measurement height use AGL.

`SpatialReference` records CRS, axis order, longitude convention, vertical reference, datum/geoid, units, coverage, resolution, accuracy, and nodata policy. Ellipsoidal height, orthometric height, pressure altitude, and AGL are distinct quantities. A scenario anchor and a dataset must have compatible vertical semantics.

## Provider boundaries

Validated data bindings construct independent providers:

- terrain returns MSL elevation and accuracy and rejects out-of-coverage or nodata-dependent interpolation;
- obstacles support spatial queries and do not replace terrain;
- airspace preserves horizontal geometry, lower and upper reference semantics, and effective time;
- near-surface wind remains separate from civil pressure-level weather; mean wind, observational correction, and frozen gust are composed once.

The distribution includes only the small [`synthetic_dem_v1.json`](../FlightDynamics/Home/Environment/terrain/data/synthetic_dem_v1.json) interpolation fixture. It verifies software behavior, not real terrain. Real DEM access requires a local data binding; GeoTIFF/COG support requires the `terrain` optional dependency.

## Fail-closed behavior

Authoritative terrain, obstacle, or airspace data without an explicit horizontal CRS and known vertical datum are rejected. Unknown licensing, invalid geometry, out-of-coverage queries, nodata, and unloadable bindings do not silently become real data. A legacy run without selected low-altitude data uses `terrain:synthetic-flat-legacy-v1`, an explicit compatibility plane with no terrain-realism claim.

## Manifests, evidence, and licensing

A run manifest should record provider and dataset selection, coordinates, units, anchor, wind and terrain sources, and boundary/missing-data policy. Consumers must use the manifest and machine dataset descriptor rather than infer datum, CRS, provenance, or license from plots and filenames.

Synthetic environment fixtures support contract and numerical tests. Observational weather or surveyed spatial data can support validation only within their recorded time, location, resolution, accuracy, and license. Calibration or bias correction does not convert an incomplete dataset into independently validated environmental truth.

The core spatial contract is [`Home.Data.spatial`](../FlightDynamics/Home/Data/spatial.py); the scenario contract is [`scenario-v2.schema.json`](../FlightDynamics/Home/Scenarios/schema/scenario-v2.schema.json). Acquisition and isolation rules are in [External Data](EXTERNAL_DATA.md), and bundled navigation-data terms are in [Environment Data License](../FlightDynamics/Home/Environment/DATA_LICENSE.md).

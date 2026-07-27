# Observation Data

[English](observation-data.md) | [简体中文](observation-data.zh-CN.md)

The repository tracks source catalogs and provenance contracts, not raw observations or normalized Parquet. Civil and UAS catalogs are [`civil-observation-data-sources.json`](civil-observation-data-sources.json) and [`uas-public-data-sources.json`](uas-public-data-sources.json). Data is stored under the user-state `observation-data/{raw,normalized}` tree and is excluded from Git, packages, and BADA directories.

## Acquisition and verification

Downloads are explicit opt-in. Catalog entries pin commit/tree/blob or release identifiers, file size, and SHA-256. Downloads enter a same-filesystem temporary location, pass all checks, and then replace the destination atomically. Unknown license, metadata drift, symlink, path traversal, archive expansion, digest mismatch, or storage-cap failure closes the operation.

```sh
PYTHONPATH=FlightDynamics python scripts/manage_observation_data.py list --catalog docs/civil-observation-data-sources.json
PYTHONPATH=FlightDynamics python scripts/manage_observation_data.py fetch --catalog docs/civil-observation-data-sources.json --source adsbiq-2026-06-28
PYTHONPATH=FlightDynamics python scripts/manage_observation_data.py normalize --catalog docs/civil-observation-data-sources.json --source adsbiq-2026-06-28
PYTHONPATH=FlightDynamics python scripts/manage_observation_data.py verify --catalog docs/civil-observation-data-sources.json
```

The default lake cap is 2 GiB. `AIRCRAFT_TRAJECTORY_OBSERVATION_LAKE_CAP_BYTES` or `--lake-cap-bytes` can set an explicit higher limit. Capacity checks occur before and after writing and do not delete existing evidence on failure.

## ADSBiq normalization

ADSBiq files are sparse state diffs ordered by `(hex, ts)`. A snapshot resets one aircraft's state; null in a diff means unchanged; removal ends that state. Rows at equal timestamps retain stable source order, with the later ordinal authoritative. State never crosses aircraft identifiers.

Normalization writes atomic, content-addressed `tracks.parquet` and `metadata.json` using the [`adsbiq-normalized-v2`](../FlightDynamics/Home/Validation/schema/adsbiq-normalized-v2.schema.json) contract. Time is UTC, position is WGS84 degrees, speed is knots, and vertical rate is ft/min. Barometric pressure altitude and geometric altitude remain separate. Unknown geometric datum remains unknown. Quality fields and source class are preserved; malformed schema, non-UTC time, disorder, impossible values, or raw digest mismatch fail closed.

Dataset-scoped SHA-256 groups are pseudonymous but not strong anonymization. Shared derivatives require `--salt-file` and `--salt-id` for HMAC-SHA256. The salt is private; metadata records only a non-secret salt identifier and key fingerprint. Callsigns are dropped.

## Licenses and attribution

ADSBiq catalog entries declare ODbL-1.0, attribution to the “ADSBiq feeder network,” and permitted access, runtime use, derivation, and redistribution. These permissions do not waive ODbL attribution, share-alike, notice, or database obligations. The pinned Mictronics aircraft catalog is ODC-By-1.0 and requires attribution to its contributors. Catalog fields and linked license text are authoritative; unknown or missing terms mean no permission.

CrazyPAD is MIT-licensed and requires the attribution recorded in the UAS catalog. Motor/PWM channels remain dimensionless raw values; unknown controller channels retain source-unit-unknown semantics. Availability of a direct-observational dataset does not automatically validate a model.

## Local checks

```sh
.venv/bin/pytest -m "local_raw and adsbiq" tests/test_adsbiq_reconstruction.py
PYTHONPATH=FlightDynamics .venv/bin/python scripts/manage_observation_data.py normalize --catalog docs/civil-observation-data-sources.json --source adsbiq-2026-06-28
```

Raw and normalized assets remain outside pull requests. Only permitted aggregate provenance and validation results may be published.

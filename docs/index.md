# Documentation

[English](index.md) | [简体中文](index.zh-CN.md)

This index is the entry point for project-maintained Markdown documentation.

## Getting started

- [Project README](../README.md): scope, capability status, installation, and baseline checks.
- [Tutorial](TUTORIAL.md): installation, Scenario v2, CLI, local Web operation, and advanced workflows.
- [Web development](../web/README.md): frontend installation, backend integration, testing, and static assets.

## Civil-flight science

- [BADA model assumptions](MODEL_ASSUMPTIONS.md): legacy and corrected model boundaries, fixed-ISA/energy-share/stall fail-closed rules, and state diagnostics.
- [Validation and regression](VALIDATION.md): evidence levels, pytest markers, baselines, thresholds, and scientific claim gates.
- [Civil observational validation](CIVIL_OBSERVATION_VALIDATION.md): replay, statistics, and observational-evidence limits.

## Data and environment

- [External data](EXTERNAL_DATA.md): source roles, licensing, acquisition, registries, catalogs, and overlays.
- [Observation data](observation-data.md): civil observation-data management and provenance.
- [Low-altitude environment](LOW_ALTITUDE_ENVIRONMENT.md): coordinate reference systems, datum, anchors, providers, AGL, and fail-closed rules.
- [Environment data licensing](../FlightDynamics/Home/Environment/DATA_LICENSE.md): authoritative compliance notes for bundled navigation data.

Machine-readable authorities:

- [`external-data-sources.json`](external-data-sources.json)
- [`uas-public-data-sources.json`](uas-public-data-sources.json)
- [Scenario v2 schema](../FlightDynamics/Home/Scenarios/schema/scenario-v2.schema.json)
- [Scientific baseline schema](../FlightDynamics/Home/Validation/schema/scientific-baseline-v1.schema.json)

## UAS

- [UAS platforms](UAS_PLATFORMS.md): platforms, models, base parameters, overlays, cards, and evidence entry points.
- [UAS SixDOF](UAS_SIX_DOF.md): frames, state, integration, scheduling, electrical systems, and outputs.
- [UAS calibration](UAS_CALIBRATION.md): data contracts, splits, stages, overlays, observations, and trusted replay.
- [UAS model-card compatibility index](UAS_MODEL_CARD.md)
- [UAS data-card compatibility index](UAS_DATA_CARD.md)

## Development and validation

- [Legacy test inventory](../tests/LEGACY_TEST_INVENTORY.md): purpose and migration rules for `aTest_*` files.
- [Web development](../web/README.md)
- [Validation and regression](VALIDATION.md)

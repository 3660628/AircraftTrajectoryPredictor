# Legacy `aTest_*` Development Inventory

[English](LEGACY_TEST_INVENTORY.md) | [简体中文](LEGACY_TEST_INVENTORY.zh-CN.md)

> Scope: status, evidence limits, and migration rules for historical scenario scripts.

`FlightDynamics/Home/Tests/aTest_*.py` contains 17 manually invoked development scenarios. The files do not match the `test_*.py` collection pattern declared in `pyproject.toml`. Many require local BADA data, run for extended periods, or write output files, so they are outside the default public CI suite. The committed scripts remain redistributable under the repository license; only validation results produced from licensed BADA inputs are subject to the applicable BADA license and must not be redistributed unless that license permits it.

## Current inventory

The inventory includes A310, A320, and A330 route scenarios between European and intercontinental airports, plus airport air-density and direct-route exploration scripts. The filenames in [`FlightDynamics/Home/Tests`](../FlightDynamics/Home/Tests) are authoritative. This document records the reviewed count for auditability; future additions or removals must update the count.

## Evidence interpretation

A legacy script demonstrates only the behavior observed with its local code, configuration, and data. Licensed BADA input is external evidence with separate terms; it is not bundled ground truth. Generated trajectories are neither observational data nor calibrated aircraft truth unless a separate manifest, reference, uncertainty statement, and evaluation establish those properties.

Synthetic fixtures may verify output contracts and numerical invariants. Project baselines may detect regression. Neither category establishes physical realism. Tests that use calibrated parameters must keep identification data separate from independent release evaluation.

## Migration rules

1. Add automated replacements under `tests/` with synthetic fixtures for output contracts, numerical invariants, segment boundaries, and invalid inputs.
2. Mark tests that require licensed local BADA data with `local_bada` and `licensed_data`; keep them opt-in.
3. Label deterministic scientific baselines `project-regression-not-ground-truth` in their evidence metadata.
4. Preserve historical scripts for manual reproduction unless a dedicated migration verifies equivalent coverage. Do not rename them into default pytest collection without controlling data, runtime, and filesystem side effects.
5. Record seeds, software version, input hashes, configuration, and output artifacts for any result cited in V&V.

Markers, commands, and scientific evidence categories are defined in [`docs/VALIDATION.md`](../docs/VALIDATION.md).

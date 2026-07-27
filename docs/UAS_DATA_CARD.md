# UAS Data Card Index

[English](UAS_DATA_CARD.md) | [简体中文](UAS_DATA_CARD.zh-CN.md)

> Scope: stable documentation entry point for the authoritative UAS data card.

The machine-readable card is [`uas.data-card.json`](../FlightDynamics/Home/UAS/Platforms/data/uas.data-card.json), validated by [`data-card-v1.schema.json`](../FlightDynamics/Home/UAS/Platforms/schema/data-card-v1.schema.json). It is also exposed at `/api/v2/cards/data/uas`. The JSON card and schema are authoritative for claims, limitations, and digests; this page does not duplicate mutable claim values.

The bundled dataset consists of redistributable platform parameter artifacts. Catalog metadata and public specifications are not observational evidence. The repository bundles no dataset that establishes physical reality accuracy.

Interpret evidence labels as follows:

- `synthetic`: generated fixtures or research baselines; suitable for software and numerical checks only;
- `observational`: measured records with auditable provenance and domain identity;
- `calibrated`: parameters fitted to an identified observational split; not independent validation.

A Crazyflie observational claim requires direct, independent release holdouts covering motor/propeller, battery, and at least two flight groups. Other-platform component references and synthetic fixtures cannot satisfy that requirement. See [UAS Calibration](UAS_CALIBRATION.md) for split and replay controls and [UAS Platforms](UAS_PLATFORMS.md) for card-to-platform relationships.

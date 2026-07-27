# UAS Model Card Index

[English](UAS_MODEL_CARD.md) | [简体中文](UAS_MODEL_CARD.zh-CN.md)

> Scope: stable documentation entry point for UAS model cards and their interpretation.

Machine-readable model cards are stored in [`FlightDynamics/Home/UAS/Platforms/data`](../FlightDynamics/Home/UAS/Platforms/data) and exposed at `/api/v2/models/{model_id}/card`. The cards and platform registry are authoritative for claims, limitations, experimental status, and digests.

A model card separates software capability from scientific evidence. `runnable` means the implementation can execute under its declared contract. Formula, model-consistency, external-consistency, observational, and reality-accuracy findings require their own tests and evidence. Passing one category does not imply another.

The Crazyflie 2.1 card marks the model experimental and intended for simulation, research, and teaching. It does not make a certification claim. Direct independent release holdouts are absent from the bundled distribution; therefore observational and reality-accuracy evidence remains insufficient. Synthetic fixtures and measurements from other platforms cannot be relabeled as Crazyflie evidence.

See [UAS Platforms](UAS_PLATFORMS.md) for identities and parameter resolution, [UAS Six-DOF](UAS_SIX_DOF.md) for model assumptions, and [Validation](VALIDATION.md) for evidence categories.

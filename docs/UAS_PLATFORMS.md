# UAS Platforms and Evidence Boundaries

[English](UAS_PLATFORMS.md) | [简体中文](UAS_PLATFORMS.zh-CN.md)

> Scope: platform selection, parameter resolution, card relationships, and evidence boundaries.

`Home.UAS.Platforms` is the public platform-selection boundary. A static allowlist maps untrusted identifiers to known factories; identifiers are not interpreted as module names or filesystem paths.

## Object model

```text
platform definition
  + dynamics implementation
  + platform artifact
  + model card and data card
  + immutable base parameter package
  + zero or more digest-bound overlays
  = ResolvedPlatform
```

A platform fixes vehicle family/type, dynamics ID, capabilities, and artifact references. A model identifies the dynamics implementation, such as `point_mass_v1` or `six_dof_v1`. The base package is immutable. An overlay applies explicit, path-limited parameter changes without changing platform identity, frames, or provenance. The resolved object records model, card, platform, parameter, and overlay digests in the run manifest.

## Registered platforms

| Platform ID | Vehicle type | Dynamics | Evidence boundary |
| --- | --- | --- | --- |
| `uas-point-mass-v1` | any | `point_mass_v1` | compatibility baseline |
| `research_fixed_wing_v1` | fixed-wing | `six_dof_v1` | synthetic research model; not a real aircraft |
| `research_quadrotor_v1` | multirotor | `six_dof_v1` | synthetic research model; not a real aircraft |
| `crazyflie_2_1_public_v1` | multirotor | `six_dof_v1` | experimental algorithm release |

The runtime registry and `/api/v2/platforms` are authoritative for current availability and capabilities.

## Cards and claim interpretation

Machine model cards and the UAS data card are stored in [`FlightDynamics/Home/UAS/Platforms/data`](../FlightDynamics/Home/UAS/Platforms/data). They distinguish runnable, formula, model consistency, external consistency, observational, and reality-accuracy evidence. Execution success or internal consistency cannot raise an observational or reality-accuracy verdict.

## Crazyflie boundary

The Crazyflie package separates mass properties, geometry, inertia, motors, propellers, ESC, battery, controllers, and sensors into auditable records. A pinned firmware reference supports only the associated target and source-code traceability; it does not establish airframe parameters or real-flight performance.

Records classified `calibration-required` are missing and disabled in the base package. The electrical plant fails closed unless a compatible overlay supplies permitted values and matches the base digest. Trusted replay is required for a numerical release. The bundled distribution lacks the direct, independent release holdouts needed for observational escalation, so observational, reality-accuracy, and overall claims remain `insufficient`.

See [UAS Calibration](UAS_CALIBRATION.md), [UAS Six-DOF](UAS_SIX_DOF.md), and [UAS Model Card](UAS_MODEL_CARD.md).

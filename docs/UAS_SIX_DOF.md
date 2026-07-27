# UAS Six-Degree-of-Freedom Research Model

[English](UAS_SIX_DOF.md) | [简体中文](UAS_SIX_DOF.zh-CN.md)

> Scope: runtime contract, physical assumptions, numerical method, and validation limits of `Home.UAS.SixDOF`.

The UAS implementation is isolated from civil `BadaAircraftPerformance`. Both `point_mass_v1` and `six_dof_v1` are selectable dynamics; the platform registry selects the implementation and parameter artifacts.

## Frames and state

All quantities use SI units. Position and ground velocity use local ENU. Body vectors, forces, moments, angular rates, and application points use FRD. Hamilton `wxyz` quaternions actively rotate body-FRD vectors into ENU and are normalized after each accepted step. The authoritative immutable state types are in [`Home.UAS.SixDOF.types`](../FlightDynamics/Home/UAS/SixDOF/types.py).

The `six_dof_state_v1` state includes time, ENU position and ground velocity, attitude, FRD angular rate, actuator states, rotor electrical states, and battery charge, RC, and temperature states.

## Equations and assumptions

The rigid body uses Newton-Euler translation and rotation. The implementation assumes a rigid vehicle, parameterized mass and inertia, a local Cartesian frame, and model-specific aerodynamic and propulsion maps. It does not model structural flexibility, damage, rotor wake interaction at CFD fidelity, electromagnetic effects, or certification-grade sensor and actuator behavior unless an explicit component implements them.

`ElectricQuadrotorSystem` couples the environment, local inflow, Thevenin battery, ESC, DC motor, CT/CQ maps, rigid-body loads, and electrical/thermal states at each RK4 stage. Ground effect is experimental and disabled by default; enabling it requires an explicit rotor radius and valid `h/R` envelope. Research fixed-wing and quadrotor parameter sets are synthetic baselines, not manufacturer-validated aircraft models.

## Integration and scheduling

The model uses fixed-step RK4 and recomputes derivatives at all four stages. Diagnostics are accumulated with RK4-consistent weights. An integer-tick multi-rate scheduler runs mission, guidance, position, attitude, sensor, estimator, and output channels with sample-and-hold behavior. Runtime rates come from `RateConfig` and resolved platform parameters.

Random sensor streams derive from `(run_seed, sensor_id, sample_index)`. Scheduler, mission, controller, estimator, sensors, and wind use checkpoint/commit/rollback semantics; rejected ticks do not advance their accepted state.

## Environment and outputs

An environment snapshot supplies wind, density, pressure, temperature, terrain, and frozen gust. Mean wind is applied once and gust is added separately. Low-frequency canonical trajectories and high-frequency full state are distinct outputs. The web API exposes paginated full state at `/api/v2/simulations/{id}/full-state` and supports JSONL download.

Typed gates cover non-finite states, continuous battery limits, propeller-map bounds, collision/event location, missing parameters, and platform capability. A gate demonstrates enforcement of a declared contract; it does not prove that its threshold or underlying physics is correct for a real vehicle.

## V&V limitations

Verification should cover equations, invariants, convergence, determinism, event handling, and artifact identity. Validation requires independent observations with uncertainty and domain coverage. Calibration uses observations to estimate parameters and therefore cannot serve as independent validation on the same split. For Crazyflie, missing calibrated electrical-plant values cause a fail-closed result, and bundled evidence remains insufficient for reality-accuracy claims.

See [UAS Platforms](UAS_PLATFORMS.md), [UAS Calibration](UAS_CALIBRATION.md), [Low-Altitude Environment](LOW_ALTITUDE_ENVIRONMENT.md), and [Validation](VALIDATION.md).

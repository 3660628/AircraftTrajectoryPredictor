# UAS Calibration, Data, and Release Evidence

[English](UAS_CALIBRATION.md) | [简体中文](UAS_CALIBRATION.zh-CN.md)

> Scope: the strict UAS calibration workflow, its data contracts, and the evidence required for release claims.

## Evidence classes

- **Synthetic** data are generated fixtures or research baselines. They can test parsers, algorithms, numerical behavior, and reproducibility, but cannot establish aircraft accuracy.
- **Observational** data are measurements with recorded provenance, units, frames, clocks, quality flags, and uncertainty. Measurements support only the platform, configuration, operating domain, and split represented by the records.
- **Calibrated** parameters are fitted from an identified observational split under a frozen experiment manifest. Calibration improves agreement with those data; it does not independently validate the model or establish out-of-sample physical fidelity.

These classes are not interchangeable. A runnable model, a synthetic regression pass, or a successful fit does not raise an observational or reality-accuracy claim.

## Calibration entry points

`Home.Experiments.calibration` provides lightweight, simulator-independent fitting utilities. `Home.UAS.Calibration.calibrate_platform` implements the auditable UAS artifact workflow: it freezes the base package, dataset and split hashes, random seed, stage dependencies, permitted parameter paths, overlay lineage, and source-data immutability. Outputs from the two entry points do not carry the same evidence status.

The machine contracts are in [`FlightDynamics/Home/UAS/Calibration/schema`](../FlightDynamics/Home/UAS/Calibration/schema), including [`experiment-manifest-v1.schema.json`](../FlightDynamics/Home/UAS/Calibration/schema/experiment-manifest-v1.schema.json) and [`observation-v1.schema.json`](../FlightDynamics/Home/UAS/Calibration/schema/observation-v1.schema.json).

## Dataset identity and splitting

A dataset manifest records file-relative paths and SHA-256 digests, channel definitions, SI units, frames, clocks, sample rates, sensor calibration, quality, saturation, dropout, and uncertainty. Generic untyped `values` payloads are rejected.

Each record is assigned once to `identification`, `development`, or `release`. Fitting and preprocessing estimates may use identification data; development data support model decisions; release data remain inaccessible to fitting code until final evaluation. Records sharing a raw parent, flight, experiment group, vehicle, or battery/cell identity must not cross splits. Derived records inherit the raw parent's split.

## Staged fitting and diagnostics

The strict workflow orders mass properties, motor/propeller, battery, hover/tethered, open-loop, and controller stages by declared dependencies. Each stage declares allowed parameter prefixes. Plant and controller parameters are not freely fitted together.

Fitting uses bounded, weighted, robust least squares with deterministic multi-start. Reports may include Jacobian rank and condition, covariance and correlation, profile results, residual diagnostics, and bootstrap intervals. A measurement floor above the target produces `insufficient`, not `pass`.

## Overlays and outputs

Calibration never modifies source telemetry or the base parameter package. A successful run writes `calibration-overlay.json`, `calibration-report.json`, and `SUPPLEMENT.json` atomically. An overlay is restricted to declared paths, binds the base digest and prior-value digest, and rejects conflicting edits to the same record. See [UAS Platforms](UAS_PLATFORMS.md) for base, overlay, and resolved identities.

## Crazyflie evidence boundary

`Home.UAS.Observational` normalizes bench motor/propeller, battery, and flight telemetry into strict observations. The repository distributes only a synthetic parser-contract fixture; raw and normalized observational assets remain in a user-controlled UAS data lake.

Evidence levels include `direct-crazyflie`, `component-method-other-platform`, and `synthetic`. Only direct, independent Crazyflie release holdouts can support a Crazyflie observational claim. Other-platform measurements can support method development or lineage; synthetic fixtures can support software-contract tests. Neither is Crazyflie truth.

Reality-accuracy evaluation requires motor/propeller data, battery data, and at least two independent flight run groups. Independence and split membership are derived from frozen manifests, not caller-supplied booleans. The bundled evidence does not meet these conditions, so the current observational, reality-accuracy, and overall claims remain `insufficient`.

## Trusted replay and V&V limits

A static digest proves artifact integrity, not numerical validity. Trusted release evidence must replay the actual base, overlays, normalized observations, evaluator source and configuration, thresholds, seed, and frozen manifests. The report generator recomputes required metrics and rejects missing or extra metrics, empty thresholds, identity leakage, inconsistent lineage, and caller-supplied claim escalation. The authoritative thresholds are [`thresholds-v1.json`](../FlightDynamics/Home/UAS/Observational/thresholds-v1.json).

```bash
python scripts/generate_crazyflie_vv_report.py --help
```

Calibration and replay provide traceability and repeatability. They do not replace independent validation, uncertainty characterization, domain-coverage analysis, or certification evidence.

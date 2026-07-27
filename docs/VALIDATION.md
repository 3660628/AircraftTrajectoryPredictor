# Scientific Validation and Regression

[English](VALIDATION.md) | [简体中文](VALIDATION.zh-CN.md)

This document defines the project's evidence levels, scientific test gates, and claim limits. A successful run establishes only the level actually exercised.

## Evidence levels

| Level | Meaning | Does not establish |
| --- | --- | --- |
| Implemented | Relevant code exists. | Executability or correctness. |
| Runnable | A declared input completes under its execution contract. | Numerical accuracy or physical validity. |
| Project regression | Formula, invariant, convergence, event, or golden tests preserve repository behavior. | Ground truth. |
| Cross-reference | Results agree with a declared BADA table or external implementation under matched semantics. | Reality accuracy; independence when assumptions or data are shared. |
| Observational | Predictions are evaluated against independent observations with provenance and uncertainty. | Acceptance unless coverage and thresholds are established. |

`insufficient`, `input-insufficient`, and `evidence-insufficient` are explicit outcomes, not passes. `not-established` means that an acceptance threshold has not been justified. The civil statistics schema currently requires `performanceAcceptance.status = "not-established"`. Scientific baselines declare `project-regression-not-ground-truth`; BADA convergence reports declare `local-licensed-model-verification-not-ground-truth`.

## Current claim boundary

- Legacy civil BADA is runnable only with local BADA data; reality evidence is insufficient. Project regression for fixed-ISA input rejection, energy-share selection, stall-envelope fail-closed steps, pressure-datum constraints, wind ground-distance bounds, and diagnostic provenance is covered by `tests/test_legacy_compatibility_boundaries.py` and related physics/API configuration tests.
- Corrected clean Mach cruise has synthetic golden, formula, event, closure, and convergence evidence. Full corrected phases are experimental-supported and do not inherit that evidence.
- The three-date ADSBiq derivation is development evidence. Its connected date-aircraft component leaves the identification and release splits empty, so the split status is `insufficient`.
- Civil replay artifacts state `replay evaluation; not observational validation`. Trusted replay verifies identity and derivation; it does not establish model accuracy.
- The current strict corrected replay has no release cohort, unknown geometric datum, and no established performance thresholds. Reported intervals are diagnostics only.

## Test markers and required gates

The authoritative marker list is in [`pyproject.toml`](../pyproject.toml). Relevant markers include `formula`, `invariant`, `convergence`, `golden`, `cross_reference`, `external_oracle`, `local_bada`, `licensed_data`, `observational`, `uncertainty`, `sixdof`, `rotorcraft`, `slow`, and `api`. `--scientific-no-skip` converts a skip among selected tests into a failure.

```sh
python -m pytest -m "formula or invariant or convergence or golden" --scientific-no-skip
python scripts/manage_scientific_baselines.py verify
python -m pytest -m observational
```

Core CI excludes local raw observations, licensed BADA, external oracles, slow tests, and nightly tests. Their absence must remain visible as insufficient evidence.

## Baselines and thresholds

The baseline contract is [`scientific-baseline-v1.schema.json`](../FlightDynamics/Home/Validation/schema/scientific-baseline-v1.schema.json). Baselines record scenario, model, data, numerics, events, metrics, and provenance; they reject non-finite values, absolute paths, and restricted BADA content.

```sh
python scripts/manage_scientific_baselines.py verify
python scripts/manage_scientific_baselines.py generate uas-point-mass-v1
python scripts/manage_scientific_baselines.py generate synthetic-corrected-high-altitude-cruise
```

Thresholds must have a scientific basis: scale-aware tolerances for formulas, dimensional residuals for events, refinement ratios or order for convergence, and declared input semantics plus quantization and floating-point terms for cross-reference. A failure must not be removed by widening a threshold without a documented model, data, or numerical reason.

## Licensed BADA evidence

Licensed runs stay outside the repository and publish only permitted aggregates, logical names, hashes, status, and provenance. A report or sidecar is not a trust root. Trusted validation reconstructs manifests and identities from explicit local data or matches a preregistered synthetic fixture digest.

```sh
export ATP_BADA_DIR="$HOME/private/bada"
python -m Home.Experiments.bada_convergence --bada-dir "$ATP_BADA_DIR" --output /tmp/bada-convergence-report.json
python -m Home.Experiments.bada_convergence --validate /tmp/bada-convergence-report.json --run-manifest /tmp/bada-convergence-report.json.manifest.json --bada-dir "$ATP_BADA_DIR"
python -m Home.Experiments.bada_cross_reference --bada-dir "$ATP_BADA_DIR" --output /tmp/bada-cross-reference.json
```

The convergence grid covers A319/A320/A321 and climb/cruise/descent at fixed masses, altitudes, durations, and three step sizes. Missing version-matched BADA 3.8.1 GPF rules or unavailable table resolution remains `input-insufficient`. Same-version cross-reference permits only semantically matched phase, actual mass, pressure altitude, ΔISA, configuration, and speed law. pyBADA 3.16 is a cross-version oracle for discrepancy trends only and cannot produce a BADA 3.8.1 correctness pass.

## Release claims

```sh
python scripts/check_scientific_claim.py --claim development --output scientific-limitations.json
python scripts/check_scientific_claim.py --claim observational-validation --statistics /private/trusted/statistics/report.json --civil-replay /private/trusted/replay --output scientific-limitations.json
```

The observational claim requires a non-empty release split, at least three dates in every reported cell, frozen thresholds, sufficient overall and phase coverage, zero hard anomalies, and replay/detail identity. Failure of that scientific claim does not block an ordinary software release, but it must block the scientific claim.

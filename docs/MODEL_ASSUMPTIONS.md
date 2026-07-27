# Civil BADA Model Assumptions and Boundaries

[English](MODEL_ASSUMPTIONS.md) | [简体中文](MODEL_ASSUMPTIONS.zh-CN.md)

This document covers the civil point-mass BADA paths. UAS assumptions are documented in [UAS_SIX_DOF.md](UAS_SIX_DOF.md). The project makes no airworthiness, navigation, certification-performance, or real-world accuracy claim.

## Shared assumptions

- Execution requires BADA data obtained and used under an applicable license.
- Input mass, altitude, speed, atmosphere, route, and envelope validity require independent review.
- Airport, runway, waypoint, and weather data can be incomplete or stale and do not replace authoritative aeronautical information.
- A point-mass engineering model omits structural loads, full flight controls, crew procedures, and certification calculations.
- Unresolved waypoints and unsupported capabilities fail explicitly.

## Legacy and corrected paths

| Property | Legacy | Corrected |
| --- | --- | --- |
| Default CLI mode | Yes | No; select `--physics-mode corrected` or scenario configuration. |
| Principal BADA inputs | `SYNONYM.NEW` and OPF | OPF and APF; version-matched GPF is required for dependent low-altitude rules. |
| Numerics | Existing segment propagation; descent/approach/landing are geometry-constrained compatibility models and do not claim total-energy closure. | Separate atmosphere, force/energy, midpoint/RK2, and event coordination. |
| Atmosphere | Fixed standard ISA only (`ΔISA = 0 K`, sea-level pressure `101325 Pa`); unsupported legacy/hybrid requests fail explicitly. | Configurable atmosphere contract; non-standard atmosphere remains supported. |
| Evidence | Traditional main path with known physical limitations | Strongest for Jet, clean, high-altitude Mach cruise; full phases are experimental-supported. |
| Fallback | Not applicable | No silent fallback; hybrid mode is forbidden in civil replay. |

Corrected execution can represent ground run, takeoff, climb, cruise, descent, approach, and landing when declared capabilities permit. Executability and deterministic project checks do not extend clean-cruise evidence to every phase. Turboprop, piston, incomplete-data, and out-of-envelope requests receive typed rejection when unsupported.

## Data authority

Runtime data is selected with `AIRCRAFT_TRAJECTORY_BADA_DIR` or `--bada-dir`. The registry identifies each source by `sourceId + family + version` and assigns one role:

- `runtime-authority`: eligible for runtime use;
- `reference-only`: inventory, fingerprint, coverage, or comparison only;
- `external-oracle`: an external implementation, never ground truth;
- `dummy-only`: placeholder coverage only.

Registry and manifest records, not prose, determine source, version, digest, and role. See [External Data, Registries, and Licensing](EXTERNAL_DATA.md). Wheels and source distributions do not contain BADA files.

## Low-altitude GPF boundary

The current local runtime-authority set does not establish availability of version-matched BADA 3.8.1 `BADA.GPF` rules. Requests that require CVmin, speed increments, or Hmax therefore fail with `BADA_GPF_RULES_UNAVAILABLE`. OPF, APF, BADA 4, or BADA 3.16 cannot substitute for that contract. Repository operational policies such as the 50 ft phase transition and 2,000/3,000 ft configuration transitions are not parsed BADA 3.8.1 GPF thresholds.

Legacy approach/landing speed targets use the mass/load-adjusted stall CAS only as a hard lower envelope boundary. They do not add an unauthoritative GPF increment and are not certification or nominal low-altitude BADA claims.

Synthetic `target_cas_knots` with `source_role=synthetic-fixture` and an explicit `ruleset_id` can test algorithms. It establishes project regression only and does not support nominal low-altitude BADA accuracy.

## Cross-reference boundary

A PTD/PTF comparison is admissible only when phase, actual mass, pressure altitude, ΔISA, configuration, and speed-law identity are semantically matched. Nearby altitude, interpolation, placeholder configuration, or an unmatched speed target cannot establish a pass. Tolerances require displayed resolution, propagated input quantization, and floating-point terms; missing terms produce insufficient evidence.

pyBADA 3.16 is a trusted, caller-approved, cross-version local oracle. An expected commit or source-tree digest must match. `python -I`, a reduced environment, and a temporary working directory provide environment hygiene only; they are not a sandbox, network isolation, or secret isolation. pyBADA discrepancies can support trend, sign, or ordering analysis, but not BADA 3.8.1 correctness.

ADSBiq is independent observational input, not BADA authority. Only verified replay/statistics digests, statuses, and aggregate counts may enter BADA cross-reference reports; observation rows do not. Agreement with ADSBiq-derived metrics remains insufficient for an acceptance claim while the release split is empty and thresholds are `not-established`.

# Civil ADS-B observation segmentation and frozen splits

`Home.Validation.flight_segments` consumes an immutable `adsbiq-normalized-v2` artifact. It does not modify or redistribute raw or normalized observations. Outputs are written atomically under a content key derived from the normalized Parquet digest, repository implementation digest, and fixed configuration digest:

- `segments.parquet`: bounded-memory per-aircraft segmentation. Equal-timestamp rows are resolved as one batch with the last input ordinal authoritative and boundary markers preserved. Periodic snapshots refresh sparse state without creating a segment boundary. Only removal restart, time gap, ground-state change, date change, or impossible position speed starts a new segment.
- `window-index.parquet`: eligible 60/300/900-second windows created only after segmentation. Each endpoint is the first sample at or after the requested horizon, with overshoot bounded by the 30-second continuity limit. Starts honor the configured stride. Every row must be ADS-B quality, scientifically non-anomalous, continuous, low-turn, and complete for barometric altitude, ground speed, track, and barometric vertical rate. Exact duplicate raw transport pairs are audited separately and do not invalidate a window; conflicting same-timestamp values remain a scientific anomaly and fail closed.
- `eligibility.json`: strict provenance, fixed thresholds, type coverage, phase-by-horizon eligibility funnels, window counts, and content digests. The funnel records endpoint, phase, type, quality, continuity, and accepted stages so zero 300/900-second results have an explicit cause.
- `split-manifest.json`: frozen identification/development/release membership and split digest.

Segment IDs contain only the anonymized aircraft group, observation date, start ordinal, and a deterministic hash. They never contain raw ICAO hex identifiers.

## Aircraft type policy

Raw `type` is a surveillance/message label and is emitted as `surveillance_type`. Raw sparse `t` is the aircraft typecode. Before pseudonymization, six-hex ICAO24 values may be joined to the pinned Mictronics catalog, producing `confirmed`, `raw_only`, `catalog_only`, `missing`, `conflict`, or `non_icao`. Conflicts resolve to no typecode; category never infers a model. Shared benchmark windows permit only `confirmed` and `raw_only`; `catalog_only` remains available for separate analysis. Military, PIA, and LADD state is excluded by fixed policy, and `~` identifiers never join. Privacy flags inherit through sparse diffs: protected diffs, snapshots, and removals are consumed but not emitted. When protection clears, the first complete reconstructed row is marked `privacy_gap`; position-jump checks restart so hidden displacement is not mislabeled. Callsigns are dropped.

## Phase policy

Vertical rates are feet/minute. Barometric rate is preferred. Geometric rate may classify a row only when barometric rate is absent; altitude values from barometric and geometric datums are never combined. Median smoothing, fixed enter/exit hysteresis, and minimum duration produce `climb`, `cruise`, and `descent`; `ground`, `level`, and `transition` remain separate and are not forced into flight phases. Release data never fits these repository-fixed thresholds.

## Split policy

`civil-eligibility-v2` and `civil-split-manifest-v2` consume a canonical, order-independent `adsbiq-normalized-input-set-v1` inventory. Every artifact binds raw, tracks, metadata, source catalog, reconstructor source/config, aircraft catalog, and privacy digests. Joint processing accepts only publication-mode HMAC-SHA256 artifacts with identical schema, config, type catalog, key fingerprint, salt ID, and privacy policy. Segment and window rows carry `artifact_content_key`; IDs bind that key so source-scoped row ordinals cannot collide.

The split is the connected-component partition of the date-aircraft bipartite graph. Requested roles are earliest date identification, middle date development, and latest date release. A component can never be divided across splits. If cross-date aircraft connect requested roles and prevent all three splits from being non-empty, status is `insufficient`; the manifest reports the component and overlap and never claims a frozen leak-free release. Release data is never used for configuration tuning.

## Commands

```sh
python scripts/manage_observation_data.py segment \
  --catalog docs/civil-observation-data-sources.json \
  --normalized-artifact /private/path/to/2026-06-28/content-key \
  --normalized-artifact /private/path/to/2026-06-29/content-key \
  --normalized-artifact /private/path/to/2026-07-09/content-key \
  --expected-key-fingerprint "$EXPECTED_KEY_FINGERPRINT" \
  --expected-salt-id civil-publication-2026-v1
```

Cross-date segmentation must supply both the non-secret expected key fingerprint and salt ID, or a trusted JSON `--normalization-receipt` containing the sorted `inventoryContentKeys`, `keyFingerprint`, and `saltId`. The HMAC salt itself is accepted only by normalization through `--salt-file`; it is never printed or written to metadata. Single-artifact segmentation remains compatible without trust arguments. `--segment-after-normalize` accepts the same trust arguments for scripted pipelines.

Replay uses explicit allowlisted mappings such as `--normalized-map CONTENT_KEY=/private/path`; a wrong, missing, or extra mapping is rejected before window loading.

The CI observational claim gate accepts a downloaded trusted bundle with this fixed layout: `bundle-manifest.json`, normalized artifact directories, one segment artifact directory, one replay artifact directory, and one statistics `report.json`. `bundle-manifest.json` uses schema `trusted-observational-bundle-v1` and relative paths only; its `normalizedArtifacts` object maps each 64-character content key to a directory whose basename is that key. The gate rejects absolute paths, traversal, globs, missing files, and incomplete mappings before constructing `--normalized-map` and `--segment-artifact` arguments. No downloaded bundle yields an `insufficient` claim, never validation.

## Local three-date report (2026-07-26)

The fixed raw assets were reverified and normalized with one owner-only 64-byte HMAC key (`saltId=civil-publication-2026-v1`) plus the pinned Mictronics catalog. Raw/output rows and pseudonymous groups were: 2026-06-28 1,384,160/1,256,798/7,123; 2026-06-29 10,839,460/9,758,072/23,227; 2026-07-09 22,124,748/19,848,610/35,303. The joint derivation produced 1,048,635 segments and 31,856 windows: 31,546 at 60 s and 310 at 300 s; 11,062 climb, 9,501 cruise, and 11,293 descent; A318/A319/A320/A321 windows were 12/7,235/16,240/8,369.

There were 17,040 aircraft groups observed across dates. All three dates formed one connected component containing 43,759 aircraft groups, so strict isolation assigned the component as development and left identification/release empty. Status is therefore honestly `insufficient`.

Final local migration verification reran all three dates with the hardened publication path and the same owner-only key identifier. The new immutable normalized content keys are `8e2b9b8a2aecf685e361f0b6fad2b6646cf4aee2bcce898b98331cfb114946cb` (2026-06-28), `63b88cf0e254ff1d02537c3131fa9a48577030a04dd3074825f9603ec3844c4b` (2026-06-29), and `f66783147b22c3505a6a468e83aebb5f3f5c69e5c7e043a293a7ebd64ec97795` (2026-07-09). Each records `geomDatum=unknown`, a metadata-manifest digest, strict source/catalog/privacy provenance, and a full content key; all three loaded and reverified successfully. The earlier three normalized artifacts remain retained as compatibility evidence and are not accepted by the current strict loader because they predate the metadata-manifest binding.

The 116,663,928-byte multi-date segment artifact was persisted under the raised 4 GiB local cap and strictly reverified. It reproduces 1,048,635 segments, 31,856 windows, and the expected `insufficient` split. A 30-window smoke across climb, cruise, and descent executed `cv-gs`, `cvvr`, and `ctrv-vr`; all 90 model evaluations produced finite metrics and the replay passed portable-map trusted verification. The final lake contains 1,932,859,593 file bytes (529,487,383 raw, 1,271,458,447 normalized, and 116,903,938 derived). These outputs remain replay/development evidence, not an observational-validation claim.

## Causal open-loop replay

`evaluate-civil` loads a window by immutable `window_id` and validates normalized,
segment, window-index, split-manifest, configuration, and provenance digests before
execution. `CivilWindowStart` contains only t0 and optional pre-t0 history;
`CivilWindowTruth` is separate and interpolates the continuous bracket to exactly
t0 + nominal horizon on the sphere. The overshoot endpoint is retained only for
audit, never used as truth or predictor input. Barometric and geometric altitude
remain separate datums, and geometric errors are reported only when compatible.

The always-available baselines are `cv-gs`, `cvvr`, and `ctrv-vr`. CTRV turn rate
comes only from t0 or prehistory. All models propagate exactly the nominal horizon,
including a clipped final step. Corrected BADA uses exact SYNONYM to paired OPF/APF,
default AV OPF mass plus separately executed LO/HI sensitivity scenarios (fixed midpoint mapping; no scenario is selected by error),
still air, causal phase from immutable pre-t0 history, and constant initial-track guidance. Low-altitude corrected execution that requires CVmin/increments/Hmax rejects with `bada-gpf-rules-unavailable` unless version-matched BADA3 3.8.1 GPF rules are available; APF/OPF do not satisfy that dependency.
The corrected full-phase implementation is **experimental-supported** for climb,
cruise, and descent when its actual OPF/APF/envelope capabilities permit; it is not
limited to cruise. Legacy BADA is explicitly marked legacy with known physical
issues and is rejected when it cannot run without route/destination leakage. Hybrid
physics is forbidden. No model uses route destination, TOD, true endpoint, future
track, or future phase.

```sh
python scripts/manage_observation_data.py evaluate-civil \
  --catalog docs/civil-observation-data-sources.json \
  --normalized-artifact /private/path/to/normalized/content-key \
  --segment-artifact /private/path/to/segments/content-key \
  --model cv-gs --model cvvr --model ctrv-vr
```

Licensed BADA is optional; kinematic models still run when it is unavailable, and
BADA returns typed unsupported reasons. Replay artifacts are atomic and content
addressed, use strict no-NaN JSON schemas, include source/window/model/data/code/config
digests, report mutually exclusive coverage stages and reasons, phase/model counts,
and endpoint overshoot distribution. These outputs are replay evaluation evidence,
not a claim of observational validation. The one-day 428-window set remains
`insufficient`; 300/900-second availability remains zero under the frozen continuity
policy.


## Local 2026-07-26 replay report

The complete 428-window nominal-horizon replay executed all three kinematic models:
428/428 supported, initialized, executed, finite, and metric-producing for each of
`cv-gs`, `cvvr`, and `ctrv-vr`. Phase counts were 186 climb, 60 cruise, and 182
descent per model. Endpoint overshoot (audit only) ranged from 0.054 to 29.467 s,
mean 10.429 s; truth and prediction used the nominal 60 s horizon instead. With the
local licensed BADA 3 files, corrected full-phase replay supported and produced
metrics for 401/428 windows; 27 were typed `bada-envelope` rejects. Corrected phase
coverage included all three phases. This remains replay evaluation on a one-day,
`insufficient` split, not observational validation.


## Trusted statistics and corrected replay contract

Corrected `NumericState.altitude` is geometric altitude. Corrected replay therefore
requires geometric t0 altitude, evaluates atmosphere at geometric altitude, emits
geometric altitude from the integrated state, and independently derives barometric
pressure altitude by inverting the standard-atmosphere pressure. The two datums are
never assigned the same value by convention. Endpoint ground speed is the final TAS
plus the configured wind triangle (equal to final TAS in still air); integrated
distance divided by elapsed time is retained separately as average ground speed.
Fuel-updated mass is retained between steps. LO/AV/HI use fixed OPF midpoint/reference
masses and matching APF categories and are emitted as separate scenarios. Applied
phase events include before/after phase and event time provenance.

`Home.Validation.civil_statistics` accepts only a fully verified replay artifact and
recomputes every aggregate from strict detail rows. It summarizes model/phase/type/
horizon cells, paired BADA-CVVR complete windows, deterministic hierarchical bootstrap,
coverage and reject reasons, concentration/effective N, datum availability, speed-source
counts, and mass sensitivity spread. A one-date dataset remains development/
`insufficient`; release must be non-empty, each cell must have at least 30 groups, 100
windows, and 3 dates, and coverage/hard-anomaly gates must pass. Thresholds are frozen
repository research-provisional policy and are not fit to the current day. Numerical
step convergence is explicitly a development diagnostic and unidentifiable error is not
allocated to numerical components.

## Local strict corrected replay report (2026-07-27)

The current dual-altitude/ESF/strict-TAS/prehistory implementation was replayed over all 31,546 nominal 60 s windows from the verified three-date artifact, paired with CVVR on exactly the same windows. The strict split remains `insufficient` (no release membership), geometric datum remains unknown, and performance acceptance thresholds remain `not-established`; this is development replay evidence only. No raw rows, identifiers, locations, or private paths are published.

CVVR executed and produced finite metrics for 31,546/31,546 windows. Corrected BADA treats AV as the primary scenario and LO/HI only as fixed sensitivity scenarios: AV executed 28, LO 16, and HI 29 windows. The per-scenario reject funnel was dominated by 16,394 causal-history-insufficient, 12,644 GS-only, 1,335 IAS-only/ambiguous semantics, 925/937/924 APF target-hold mismatches for AV/LO/HI, 132 missing geometric altitude, 42 unavailable version-matched low-altitude GPF rules, 30 ambiguous causal phase histories, 13 OPF envelope rejects, and 3 unresolved BADA type mappings. A schedule mismatch is never captured into corrected propagation.

The AV strict common cohort contains 28 paired windows. Development-only cluster block bootstrap differences (absolute corrected error minus absolute CVVR error) were: horizontal endpoint mean +111.5 m (95% interval -467.6 to +292.2 m), along-track +127.0 m (-467.3 to +312.4 m), cross-track -0.06 m (-0.35 to +1.39 m), barometric pressure-altitude change -49.7 ft (-680.5 to +148.1 ft), and ground speed +4.25 kt (-1.49 to +23.84 kt). Geometric altitude is not compared because the source datum is unknown. These intervals are diagnostics, not acceptance claims.

Across all corrected sensitivity executions there were 20 climb and 53 descent metric rows, covering A319/A320/A321; no cruise row passed the strict target-hold gate. Five Mach-to-CAS crossover events were recorded. There were no non-finite states, invalid pressure/geometric altitude states, unexplained phase reversals, or negative predicted ground speeds; 39 mass-scenario envelope rejects remained typed. The earlier `f245e2f` local result was a 30-window kinematic smoke on a different request and therefore is not directly differenced. The only strict common statement is that both requests use the same verified normalized/segment lineage; corrected paired metrics did not exist in that old smoke.

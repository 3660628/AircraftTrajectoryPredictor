# Civil Observation Validation

[English](CIVIL_OBSERVATION_VALIDATION.md) | [简体中文](CIVIL_OBSERVATION_VALIDATION.zh-CN.md)

This document defines the ADSBiq segmentation, frozen-split, causal replay, and statistics contracts. Raw availability, normalized data, replay, and observational validation are distinct evidence levels.

## Immutable derivation

`Home.Validation.flight_segments` consumes verified `adsbiq-normalized-v2` artifacts and writes content-addressed outputs atomically:

- `segments.parquet`: per-aircraft segments; removal restart, time gap, ground-state change, date change, or impossible position speed creates a boundary.
- `window-index.parquet`: eligible 60/300/900 s windows after quality, anomaly, continuity, low-turn, and completeness checks.
- `eligibility.json`: thresholds, provenance, coverage funnels, counts, and digests.
- `split-manifest.json`: frozen identification, development, and release membership.

Segment identifiers use only a pseudonymous aircraft group, observation date, ordinal, and deterministic hash. Callsigns are removed. Publication artifacts require HMAC-SHA256 pseudonyms; the secret salt is never stored or printed.

## Type, phase, and split policy

Raw `type` is retained as `surveillance_type`; sparse `t` is the aircraft typecode. Before pseudonymization, ICAO24 may be joined to the pinned Mictronics catalog. Conflicts resolve to no typecode, and category never infers an aircraft model. Military, PIA, and LADD records are excluded by fixed policy.

Phase classification prefers barometric vertical rate, uses geometric rate only when barometric rate is absent, and never combines altitude datums. Fixed smoothing, hysteresis, and duration rules produce climb, cruise, and descent; release data does not tune them.

The split is the connected-component partition of the date-aircraft graph. A component cannot cross roles. If components prevent non-empty identification, development, and release partitions, status is `insufficient`. The verified three-date data forms one connected component; identification and release are empty. It is development evidence, not a frozen leak-free release.

```sh
python scripts/manage_observation_data.py segment \
  --catalog docs/civil-observation-data-sources.json \
  --normalized-artifact /private/path/to/date-1/content-key \
  --normalized-artifact /private/path/to/date-2/content-key \
  --normalized-artifact /private/path/to/date-3/content-key \
  --expected-key-fingerprint "$EXPECTED_KEY_FINGERPRINT" \
  --expected-salt-id civil-publication-2026-v1
```

Cross-date processing requires the expected key fingerprint and salt ID, or a trusted normalization receipt. Replay uses explicit `CONTENT_KEY=/private/path` mappings and rejects missing, extra, or incorrect mappings.

## Causal open-loop replay

Replay loads a window by immutable `window_id` and verifies normalized, segment, window, split, configuration, data, and code identities. Predictor input ends at t0. Truth is interpolated to exactly t0 plus the nominal horizon; endpoint overshoot remains audit data only. No model may use route destination, top of descent, future track, future phase, or the true endpoint.

The always-available baselines are `cv-gs`, `cvvr`, and `ctrv-vr`. Corrected BADA uses exact SYNONYM-to-OPF/APF pairing, causal phase, still air, constant initial-track guidance, and fixed LO/AV/HI mass scenarios. AV is primary; LO and HI are sensitivity scenarios, never selected by error. Unsupported GPF, speed semantics, causal history, type mapping, or envelope conditions produce typed rejection. Hybrid physics is forbidden.

```sh
python scripts/manage_observation_data.py evaluate-civil \
  --catalog docs/civil-observation-data-sources.json \
  --normalized-artifact /private/path/to/normalized/content-key \
  --segment-artifact /private/path/to/segments/content-key \
  --model cv-gs --model cvvr --model ctrv-vr
```

A trusted replay is a fully identity-verified, content-addressed derivation with strict detail and request digests. “Trusted” describes integrity and provenance, not model accuracy, independence, or observational acceptance. The replay result schema fixes the claim to `replay evaluation; not observational validation`.

## Statistics and acceptance boundary

`Home.Validation.civil_statistics` accepts only verified replay and recomputes aggregates from detail rows. It reports model/phase/type/horizon cells, paired comparisons, hierarchical bootstrap intervals, coverage, reject reasons, concentration, datum availability, and mass sensitivity.

Observational acceptance requires a non-empty release split, at least 30 aircraft groups, 100 windows, and three dates per reported cell, sufficient coverage, and zero hard anomalies. The current statistics schema fixes performance acceptance to `not-established` with an empty threshold object. Therefore current local counts and bootstrap intervals are development diagnostics; they do not establish an accuracy threshold or pass.

The strict corrected replay over the three-date lineage executed CVVR on all 31,546 60 s windows, while only small corrected BADA cohorts passed causal and schedule gates. Geometric altitude comparison remains unavailable because the source datum is unknown. These facts explain coverage and limitations; they do not establish observational validation.

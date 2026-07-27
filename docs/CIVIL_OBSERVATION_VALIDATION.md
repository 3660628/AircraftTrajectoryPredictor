[English](#english) | [简体中文](#简体中文)

<a id="english"></a>

# Civil Observation Validation

ADSBiq segmentation, frozen splits, causal replay, and statistics follow the contracts below. Raw availability, normalized data, replay, and observational validation are distinct evidence levels.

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

The strict corrected replay over the three-date lineage executed CVVR on all windows in the current three-date replay, while only a subset of corrected BADA windows passed causal and schedule gates. Current counts are defined by the generated statistics manifest, whose verified identity and digests must accompany any quoted count. Geometric altitude comparison remains unavailable because the source datum is unknown. These facts explain coverage and limitations; they do not establish observational validation.

---

<a id="简体中文"></a>

# 民航观测验证

ADSBiq 分段、冻结拆分、因果重放和统计遵循以下契约。原始数据可用、归一化数据、重放与观测验证属于不同证据等级。

## 不可变派生链

`Home.Validation.flight_segments` 消费已验证的 `adsbiq-normalized-v2` 工件，并原子写入内容寻址产物：

- `segments.parquet`：逐飞机航段；移除后重启、时间间隔、地面状态变化、日期变化或不可能的位置速度会形成边界。
- `window-index.parquet`：经过质量、异常、连续性、低转弯与完整性检查的 60/300/900 s 窗口。
- `eligibility.json`：阈值、来源、覆盖漏斗、计数与摘要。
- `split-manifest.json`：冻结的识别集、开发集与发布集成员。

航段标识只使用假名飞机组、观测日期、序号与确定性散列。呼号被删除。发布工件必须使用 HMAC-SHA256 假名；私有盐值不存储也不打印。

## 机型、阶段与拆分策略

原始 `type` 保留为 `surveillance_type`；稀疏字段 `t` 表示 机型代码。假名化前可用 ICAO24 连接固定的 Mictronics catalog。冲突会解析为无机型代码，类别 不能推断机型。军用、PIA 与 LADD 记录按固定策略 排除。

阶段分类优先使用气压垂直率；仅在其缺失时使用几何垂直率，并且绝不混合高度基准。固定 平滑、滞回与持续时间 规则产生 爬升、巡航与下降；发布数据不用于调参。

数据拆分采用日期—飞机二部图的连通分量划分，同一分量不能跨角色。若连通关系使识别集、开发集与发布集无法全部非空，状态为 `insufficient`。已验证的三日期数据形成一个连通分量，识别集与发布集为空，因此仅为开发证据，不是冻结且无泄漏的发布集。

```sh
python scripts/manage_observation_data.py segment \
  --catalog docs/civil-observation-data-sources.json \
  --normalized-artifact /private/path/to/date-1/content-key \
  --normalized-artifact /private/path/to/date-2/content-key \
  --normalized-artifact /private/path/to/date-3/content-key \
  --expected-key-fingerprint "$EXPECTED_KEY_FINGERPRINT" \
  --expected-salt-id civil-publication-2026-v1
```

跨日期处理要求 预期密钥指纹与盐值标识，或可信 归一化收据。重放使用显式 `CONTENT_KEY=/private/path` 映射，并拒绝缺失、多余或错误映射。

## 因果开环重放

重放通过不可变 `window_id` 加载窗口，并验证 归一化数据、航段、窗口、拆分、配置、数据与代码身份。预测输入截止 `t0`。真值插值到 `t0` 加名义预测时长的精确时刻；超出终点的数据只用于审计。任何模型都不能使用 航路终点、下降顶点（TOD）、未来航迹、未来阶段或真实终点。

始终可用的基线为 `cv-gs`、`cvvr` 与 `ctrv-vr`。Corrected BADA 使用精确 SYNONYM—OPF/APF 配对、因果阶段、静风、固定初始航迹引导与固定的 LO/AV/HI 质量场景。AV 是主要场景；LO 与 HI 只作敏感性分析，绝不按误差选择。不支持的 GPF、速度语义、因果历史、机型映射或包线条件产生 带类型的拒绝结果。混合物理模式 被禁止。

```sh
python scripts/manage_observation_data.py evaluate-civil \
  --catalog docs/civil-observation-data-sources.json \
  --normalized-artifact /private/path/to/normalized/content-key \
  --segment-artifact /private/path/to/segments/content-key \
  --model cv-gs --model cvvr --model ctrv-vr
```

可信重放 是身份完整验证、内容寻址且具有严格 明细与请求摘要 的派生结果。“Trusted”只描述完整性与来源，不表示模型准确、独立或通过观测接受。重放结果数据规范 将声明固定为 `replay evaluation; not observational validation`。

## 统计与接受边界

`Home.Validation.civil_statistics` 只接受已验证重放，并从 明细行 重算聚合。报告包含 模型/阶段/机型/预测时长单元、配对比较、分层自助法 区间、覆盖、拒绝原因、集中度、高度基准可用性与质量敏感性。

观测接受要求发布集非空，每个报告单元至少有 30 个飞机组、100 个窗口和三个日期，还要求覆盖充分且严重异常为零。当前统计数据规范将性能接受固定为 `not-established`，阈值对象为空。因此本地计数与自助法区间仅为开发诊断，不能建立准确性阈值或通过结论。

三日期派生链的严格 corrected replay 对当前三日期重放中的全部窗口执行了 CVVR，但只有部分 `corrected` BADA 窗口通过因果与速度计划门禁。当前计数以生成的 statistics manifest 为准；引用任何计数时必须同时提供该清单经验证的身份与摘要。由于来源高度基准 未知，几何高度比较不可用。这些事实用于解释覆盖与限制，不构成观测验证。

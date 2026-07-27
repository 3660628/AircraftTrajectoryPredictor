# 民航观测验证

[English](CIVIL_OBSERVATION_VALIDATION.md) | [简体中文](CIVIL_OBSERVATION_VALIDATION.zh-CN.md)

本文定义 ADSBiq 分段、冻结 split、因果 replay 与统计契约。原始数据可用、归一化数据、replay 与观测验证属于不同证据等级。

## 不可变派生链

`Home.Validation.flight_segments` 消费已验证的 `adsbiq-normalized-v2` artifact，并原子写入内容寻址产物：

- `segments.parquet`：逐飞机航段；removed 后重启、时间 gap、地面状态变化、日期变化或不可能的位置速度会形成边界。
- `window-index.parquet`：经过质量、异常、连续性、低转弯与完整性检查的 60/300/900 s 窗口。
- `eligibility.json`：阈值、来源、覆盖漏斗、计数与摘要。
- `split-manifest.json`：冻结的 identification、development 与 release 成员。

Segment ID 只使用假名飞机组、观测日期、ordinal 与确定性 hash。Callsign 被删除。发布 artifact 必须使用 HMAC-SHA256 假名；秘密 salt 不存储也不打印。

## 机型、阶段与 split policy

原始 `type` 保留为 `surveillance_type`；稀疏字段 `t` 表示 aircraft typecode。假名化前可用 ICAO24 连接固定的 Mictronics catalog。冲突会解析为无 typecode，category 不能推断机型。Military、PIA 与 LADD 记录按固定 policy 排除。

阶段分类优先使用气压垂直率；仅在其缺失时使用几何垂直率，并且绝不混合高度 datum。固定 smoothing、hysteresis 与 duration 规则产生 climb、cruise 与 descent；release 数据不用于调参。

Split 是日期—飞机二部图的连通分量划分，同一分量不能跨角色。若连通关系使 identification、development 与 release 无法全部非空，状态为 `insufficient`。已验证的三日期数据形成一个连通分量，identification 与 release 为空，因此仅为开发证据，不是冻结且无泄漏的 release。

```sh
python scripts/manage_observation_data.py segment \
  --catalog docs/civil-observation-data-sources.json \
  --normalized-artifact /private/path/to/date-1/content-key \
  --normalized-artifact /private/path/to/date-2/content-key \
  --normalized-artifact /private/path/to/date-3/content-key \
  --expected-key-fingerprint "$EXPECTED_KEY_FINGERPRINT" \
  --expected-salt-id civil-publication-2026-v1
```

跨日期处理要求 expected key fingerprint 与 salt ID，或可信 normalization receipt。Replay 使用显式 `CONTENT_KEY=/private/path` 映射，并拒绝缺失、多余或错误映射。

## 因果开环 replay

Replay 通过不可变 `window_id` 加载窗口，并验证 normalized、segment、window、split、configuration、data 与 code identity。预测输入截止 t0。Truth 被插值到 t0 加 nominal horizon 的精确时刻；endpoint overshoot 只作审计。任何模型都不能使用 route destination、TOD、future track、future phase 或真实 endpoint。

始终可用的基线为 `cv-gs`、`cvvr` 与 `ctrv-vr`。Corrected BADA 使用精确 SYNONYM—OPF/APF 配对、因果阶段、静风、固定初始航迹引导与固定 LO/AV/HI 质量场景。AV 是主场景；LO 与 HI 只作敏感性分析，绝不按误差选择。不支持的 GPF、速度语义、因果历史、机型映射或包线条件产生 typed rejection。Hybrid physics 被禁止。

```sh
python scripts/manage_observation_data.py evaluate-civil \
  --catalog docs/civil-observation-data-sources.json \
  --normalized-artifact /private/path/to/normalized/content-key \
  --segment-artifact /private/path/to/segments/content-key \
  --model cv-gs --model cvvr --model ctrv-vr
```

Trusted replay 是身份完整验证、内容寻址且具有严格 detail/request digest 的派生结果。“Trusted”只描述完整性与来源，不表示模型准确、独立或通过观测接受。Replay result schema 将声明固定为 `replay evaluation; not observational validation`。

## 统计与接受边界

`Home.Validation.civil_statistics` 只接受已验证 replay，并从 detail rows 重算聚合。报告包含 model/phase/type/horizon cell、paired comparison、hierarchical bootstrap 区间、覆盖、拒绝原因、集中度、datum 可用性与质量敏感性。

观测接受要求 release split 非空，每个报告 cell 至少有 30 个飞机组、100 个窗口和三个日期，还要求覆盖充分且 hard anomaly 为零。当前统计 schema 将性能接受固定为 `not-established`，threshold 对象为空。因此本地计数与 bootstrap 区间仅为开发诊断，不能建立准确性阈值或 pass。

三日期 lineage 的严格 corrected replay 在全部 31,546 个 60 s 窗口上执行了 CVVR，但只有很小的 corrected BADA cohort 通过因果与速度计划门禁。由于来源 datum 未知，几何高度比较不可用。这些事实用于解释覆盖与限制，不构成观测验证。

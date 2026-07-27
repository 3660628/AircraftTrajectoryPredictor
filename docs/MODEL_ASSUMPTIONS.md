[English](#english) | [简体中文](#简体中文)

<a id="english"></a>

# Civil BADA Model Assumptions and Boundaries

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
| Evidence | Traditional main path with known physical limitations | Strongest for jet, clean-configuration, high-altitude Mach cruise; other implemented phases are experimental, with evidence limited to project regression and invariants. |
| Fallback | Not applicable | No silent fallback; hybrid mode is forbidden in civil replay. |

Corrected execution has execution paths for ground run, takeoff, climb, cruise, descent, approach, and landing when declared capabilities permit, but this does not establish equal evidence across those phases. Executability and deterministic project checks do not extend clean-cruise evidence to every phase. Turboprop, piston, incomplete-data, and out-of-envelope requests receive typed rejection when unsupported.

## Data authority

Runtime data is selected with `AIRCRAFT_TRAJECTORY_BADA_DIR` or `--bada-dir`. The registry identifies each source by `sourceId + family + version` and assigns one role:

- `runtime-authority`: eligible for runtime use;
- `reference-only`: inventory, fingerprint, coverage, or comparison only;
- `external-oracle`: an external implementation, never ground truth;
- `dummy-only`: placeholder coverage only.

`runtime-authority` describes eligibility for an execution role only. It does not establish permission, complete version evidence, payload completeness, or real-world accuracy. The repository’s BADA4 and BADAH material is only the pyBADA `DUMMY` fixture: it is not a real, complete, or production dataset and cannot support real-aircraft results. See the [BADADATAbase design](superpowers/specs/2026-07-27-bada-database-design.md#english).

Registry and manifest records, not prose, determine source, version, digest, and role. See [External Data, Registries, and Licensing](EXTERNAL_DATA.md). Wheels and source distributions do not contain BADA files.

## Low-altitude GPF boundary

The current local runtime-authority set does not establish availability of version-matched BADA 3.8.1 `BADA.GPF` rules. Requests that require CVmin, speed increments, or Hmax therefore fail with `BADA_GPF_RULES_UNAVAILABLE`. OPF, APF, BADA 4, or BADA 3.16 cannot substitute for that contract. Repository operational policies such as the 50 ft phase transition and 2,000/3,000 ft configuration transitions are not parsed BADA 3.8.1 GPF thresholds.

Legacy approach/landing speed targets use the mass/load-adjusted stall CAS only as a hard lower envelope boundary. They do not add an unauthoritative GPF increment and are not certification or nominal low-altitude BADA claims.

Synthetic `target_cas_knots` with `source_role=synthetic-fixture` and an explicit `ruleset_id` can test algorithms. It establishes project regression only and does not support nominal low-altitude BADA accuracy.

## Cross-reference boundary

A PTD/PTF comparison is admissible only when phase, actual mass, pressure altitude, ΔISA, configuration, and speed-law identity are semantically matched. Nearby altitude, interpolation, placeholder configuration, or an unmatched speed target cannot establish a pass. Tolerances require displayed resolution, propagated input quantization, and floating-point terms; missing terms produce insufficient evidence.

pyBADA 3.16 is a trusted, caller-approved, cross-version local oracle. An expected commit or source-tree digest must match. `python -I`, a reduced environment, and a temporary working directory provide environment hygiene only; they are not a sandbox, network isolation, or secret isolation. pyBADA discrepancies can support trend, sign, or ordering analysis, but not BADA 3.8.1 correctness.

ADSBiq is independent observational input, not BADA authority. Only verified replay/statistics digests, statuses, and aggregate counts may enter BADA cross-reference reports; observation rows do not. Agreement with ADSBiq-derived metrics remains insufficient for an acceptance claim while the release split is empty and thresholds are `not-established`.

---

<a id="简体中文"></a>

# 民航 BADA 模型假设与边界

本文只讨论民航质点 BADA 路径。UAS 假设见 [UAS_SIX_DOF.md](UAS_SIX_DOF.md#简体中文)。项目不作适航、导航、认证性能或现实准确性声明。

## 共同假设

- 运行要求 BADA 数据的取得与使用符合适用许可。
- 输入质量、高度、速度、大气、航路及包线有效性需要独立核验。
- 机场、跑道、航点与天气数据可能不完整或过时，不能替代权威航空资料。
- 质点工程模型不覆盖结构载荷、完整飞控、机组程序或认证计算。
- 未解析航点与不支持能力会明确失败。

## Legacy 与 corrected 路径

| 属性 | Legacy | Corrected |
| --- | --- | --- |
| 默认 CLI 模式 | 是 | 否；通过 `--physics-mode corrected` 或场景配置选择。 |
| 主要 BADA 输入 | `SYNONYM.NEW` 与 OPF | OPF 与 APF；依赖低空规则时还要求版本匹配的 GPF。 |
| 数值路径 | 既有航段推进；下降/进近/着陆属于几何约束的兼容模型，不声称总能量闭合。 | 独立大气、力/能量、midpoint/RK2 与事件协调。 |
| 大气 | 仅支持固定标准 ISA（`ΔISA = 0 K`、海平面压力 `101325 Pa`）；不支持的 `legacy`/`hybrid` 请求会明确失败。 | 使用可配置大气契约；继续支持非标准大气。 |
| 证据 | 具有已知物理限制的传统主路径 | 最强证据限于喷气机洁净构型高空马赫数巡航；其他已实现阶段属于实验能力，证据限于项目回归与不变量。 |
| 回退 | 不适用 | 不静默回退；民航 replay 禁止 hybrid。 |

`corrected` 路径在能力契约允许时已实现地面滑跑、起飞、爬升、巡航、下降、进近与着陆的执行路径，但这不表示各阶段具有同等证据。可执行性和确定性项目检查不能把 洁净构型巡航证据扩展到全部阶段。不支持的涡桨、活塞、数据不完整或包线外请求会得到带类型的拒绝结果。

## 数据权威

运行数据通过 `AIRCRAFT_TRAJECTORY_BADA_DIR` 或 `--bada-dir` 选择。Registry 以 `sourceId + family + version` 标识来源，并指定角色：

- `runtime-authority`：可用于运行；
- `reference-only`：只用于清单、指纹、覆盖或比较；
- `external-oracle`：外部实现，绝不是真值；
- `dummy-only`：仅表示占位覆盖。

`runtime-authority` 只表示可承担运行角色，不证明许可、版本证据完整、payload 完整或现实准确。仓库中的 BADA4 与 BADAH 材料只有 pyBADA `DUMMY` fixture；它不是真实、完整或生产数据，不能支持真实机型结果。见 [BADADATAbase 设计](superpowers/specs/2026-07-27-bada-database-design.md#简体中文)。

来源、版本、摘要与角色以来源登记和运行清单为准，不以文档叙述为准。详见[外部数据、注册与许可](EXTERNAL_DATA.md#简体中文)。wheel 与源码发行包 不包含 BADA 文件。

## 低空 GPF 边界

当前本地 runtime-authority 集合尚不能证明存在版本匹配的 BADA 3.8.1 `BADA.GPF` 规则。依赖 CVmin、速度增量或 Hmax 的请求因此以 `BADA_GPF_RULES_UNAVAILABLE` 失败。OPF、APF、BADA 4 或 BADA 3.16 不能替代该契约。仓库采用的 50 ft 阶段切换和 2,000/3,000 ft 配置切换属于 运行策略，不是从 BADA 3.8.1 GPF 解析的阈值。

Legacy 进近/着陆速度目标只把质量/载荷修正后的失速 CAS 作为硬包线下界；它不补入无权威依据的 GPF increment，也不构成认证或 nominal low-altitude BADA 声明。

带 `source_role=synthetic-fixture` 与显式 `ruleset_id` 的合成 `target_cas_knots` 可测试算法，但只建立项目回归，不能支持 nominal low-altitude BADA 准确性。

## 交叉参考边界

PTD/PTF 比较只在 阶段、实际质量、气压高度、ΔISA、构型与速度律标识 完全同义时成立。邻近高度、插值、占位 configuration 或不匹配 speed target 均不能产生 pass。容差必须包含显示分辨率、输入量化传播与浮点项；缺项时证据不足。

pyBADA 3.16 是调用者批准的可信本地跨版本 oracle，必须匹配 预期提交或源码树摘要。`python -I`、精简环境与临时工作目录只提供环境卫生，不构成 沙箱、网络隔离或秘密信息隔离。pyBADA 差异 可支持趋势、符号或顺序分析，但不能证明 BADA 3.8.1 正确。

ADSBiq 是独立观测输入，不是 BADA 权威。BADA 交叉参考报告只能接收已验证 重放/统计的摘要与状态 与聚合计数，不能接收观测行。在 发布拆分 为空且阈值为 `not-established` 时，与 ADSBiq 派生指标一致仍不足以形成接受声明。

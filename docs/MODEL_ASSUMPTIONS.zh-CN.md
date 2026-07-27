# 民航 BADA 模型假设与边界

[English](MODEL_ASSUMPTIONS.md) | [简体中文](MODEL_ASSUMPTIONS.zh-CN.md)

本文只讨论民航点质量 BADA 路径。UAS 假设见 [UAS_SIX_DOF.md](UAS_SIX_DOF.zh-CN.md)。项目不作适航、导航、认证性能或现实准确性声明。

## 共同假设

- 运行要求 BADA 数据的取得与使用符合适用许可。
- 输入质量、高度、速度、大气、航路及包线有效性需要独立核验。
- 机场、跑道、航点与天气数据可能不完整或过时，不能替代权威航空资料。
- 点质量工程模型不覆盖结构载荷、完整飞控、机组程序或认证计算。
- 未解析航点与不支持能力会明确失败。

## Legacy 与 corrected 路径

| 属性 | Legacy | Corrected |
| --- | --- | --- |
| 默认 CLI 模式 | 是 | 否；通过 `--physics-mode corrected` 或场景配置选择。 |
| 主要 BADA 输入 | `SYNONYM.NEW` 与 OPF | OPF 与 APF；依赖低空规则时还要求版本匹配的 GPF。 |
| 数值路径 | 既有航段推进；下降/进近/着陆属于几何约束的兼容模型，不声称总能量闭合。 | 独立大气、力/能量、midpoint/RK2 与事件协调。 |
| 大气 | 仅支持固定标准 ISA（`ΔISA = 0 K`、海平面压力 `101325 Pa`）；不支持的 legacy/hybrid 请求会明确失败。 | 使用可配置大气契约；继续支持非标准大气。 |
| 证据 | 具有已知物理限制的传统主路径 | 最强证据限于 Jet、clean、高空 Mach cruise；完整阶段为 experimental-supported。 |
| 回退 | 不适用 | 不静默回退；民航 replay 禁止 hybrid。 |

Corrected 在能力契约允许时可以表示地面滑跑、起飞、爬升、巡航、下降、进近与着陆。可执行性和确定性项目检查不能把 clean-cruise 证据扩展到全部阶段。不支持的 Turboprop、Piston、数据不完整或包线外请求会得到 typed rejection。

## 数据权威

运行数据通过 `AIRCRAFT_TRAJECTORY_BADA_DIR` 或 `--bada-dir` 选择。Registry 以 `sourceId + family + version` 标识来源，并指定角色：

- `runtime-authority`：可用于运行；
- `reference-only`：只用于清单、指纹、覆盖或比较；
- `external-oracle`：外部实现，绝不是真值；
- `dummy-only`：仅表示占位覆盖。

来源、版本、摘要与角色以 registry 和 manifest 为准，不以文档叙述为准。详见[外部数据、注册与许可](EXTERNAL_DATA.zh-CN.md)。Wheel 与 sdist 不包含 BADA 文件。

## 低空 GPF 边界

当前本地 runtime-authority 集合尚不能证明存在版本匹配的 BADA 3.8.1 `BADA.GPF` 规则。依赖 CVmin、速度增量或 Hmax 的请求因此以 `BADA_GPF_RULES_UNAVAILABLE` 失败。OPF、APF、BADA 4 或 BADA 3.16 不能替代该契约。仓库采用的 50 ft 阶段切换和 2,000/3,000 ft 配置切换属于 operational policy，不是从 BADA 3.8.1 GPF 解析的阈值。

Legacy 进近/着陆速度目标只把质量/载荷修正后的失速 CAS 作为硬包线下界；它不补入无权威依据的 GPF increment，也不构成认证或 nominal low-altitude BADA 声明。

带 `source_role=synthetic-fixture` 与显式 `ruleset_id` 的合成 `target_cas_knots` 可测试算法，但只建立项目回归，不能支持 nominal low-altitude BADA 准确性。

## Legacy 运行时边界

以下契约适用于默认民航 `legacy` 路径，以及 `hybrid` 配置校验。领域 `PhysicsConfig`、API `PhysicsConfig` 与 Scenario v1/v2 的 `physics.atmosphere` schema 都会强制执行。Corrected 模式继续使用各自的可配置大气契约。

### 固定 ISA 大气

Legacy 与 hybrid 仅接受固定标准 ISA：

| 字段 | 要求值 |
| --- | --- |
| `delta_isa_kelvin` | `0` |
| `reference_sea_level_pressure_pascal` / `sea_level_pressure_pascal` | `101325` |
| `pressure_profile_mode` | `standard_isa` 或 `bada_isa_deviation` |

非零 ΔISA、非标准海平面气压或 `hydrostatic_delta_isa` 会在每个输入边界明确失败。不会静默钳制，也不会回退到 corrected 大气语义。

### 能量份额选择

Legacy ROCD 通过 `EnergyShareFactor.configurationIndexFor(pressureAltitudeGeopotentialMeters, speedLaw)` 选择公式，对流层顶取位势高度 `11000` m：

| 索引 | 速度律 | 大气层 |
| --- | --- | --- |
| 0 | CAS | 对流层顶以下 |
| 1 | CAS | 对流层顶及以上 |
| 2 | Mach | 对流层顶以下 |
| 3 | Mach | 对流层顶及以上 |

`BadaPhysicsFile.compute_energy_share_factor` 按索引用 lapse 与/或可压缩性项构造 BADA 分母。非法 Mach、未知索引或非正分母会抛出 `ValueError`。选择索引前，几何 MSL 会先转换为位势高度。

### 失速包线与协调转弯载荷

质量修正失速 CAS 为：

`Vstall × √(m / m_ref × n)`

其中协调转弯载荷因子 `n = max(1, cos(γ) / cos(φ))`。银行角余弦小于等于零会被拒绝。进近、着陆与空中失速检查会把当前银行角与航迹角传入该公式。将使 CAS 低于失速边界的速度约束或候选步进会在改写状态历史前 fail closed（`ConstraintUnreachableError` 或 `ValueError`）。

### 下降与导引 fail-closed 规则

- 到进近点或接地剩余地面距离小于等于 `LEGACY_DISTANCE_TOLERANCE_METERS`（`1e-6` m）时，减速与下滑道步进被拒绝。
- 下滑道距离预算耗尽会抛出 `SimulationIncompleteError`；成功触界会发出 `guidance.glide-slope-distance-boundary`。
- 推进下降几何的是风作用下的地速，而不是单独的 TAS。当过大的 `dt` 将超过 `maximumGroundDistanceMeters` 时，步进会原子重试：不提交先前历史，并把 `lastFlyDeltaTimeSeconds` 收缩到边界。
- 飞行高度层与气压约束要求样本带有 `pressureAltitudeGeopotentialMeters`。缺少气压基准会 fail closed。飞行高度层准备不得回落到通用几何 MSL 高度 setter。

### 状态诊断与导出溯源

Legacy 每样本数值元组仍保持十个浮点数以兼容旧格式。可审计字段位于该元组旁，并出现在 `TrajectorySample`：

| 字段 | 作用 |
| --- | --- |
| `pressureAltitudeGeopotentialMeters` | 约束与能量份额选择使用的气压/位势高度 |
| `gravityMetersPerSquareSecond` | 与升力一起用于载荷因子溯源的重力 |
| `loadFactor` | `lift / (m × g)`；legacy 诊断用步起点质量与升力一致求值 |
| `flightPathAngleEvaluationDegrees` | 诊断求值点的航迹角 |
| `diagnosticEvaluationPoint` | Legacy 空中步进使用 `"step-start"` |

若未记录重力，XLSX 历史导出回退到标准重力。这些字段支持审计与回归，不会提升证据级别。

### 开发常见问题

| 现象 | 可能原因 |
| --- | --- |
| `legacy physics uses the fixed standard ISA…` | 在 `legacy`/`hybrid` 下场景/API/领域大气设置了非零 ΔISA、非 101325 Pa 或 `hydrostatic_delta_isa` |
| `speed constraint is below the … stall boundary` | 目标 CAS 低于质量/载荷修正失速；约束在改写前被拒绝 |
| `legacy … requires positive remaining distance` | 进近/着陆几何剩余地面距离为零或负 |
| `missing pressure` / `generic geometric-MSL` | FL/气压约束在缺少气压高度样本时求值，或误走 MSL setter |
| 出现距离边界事件且 `dt` 缩短 | 在 `maximumGroundDistanceMeters` 下的预期原子重试，含有风情形 |

相关边界回归见 `tests/test_legacy_compatibility_boundaries.py` 以及物理/API 配置测试。详见[验证与回归](VALIDATION.zh-CN.md)。

## 交叉参考边界

PTD/PTF 比较只在 phase、actual mass、pressure altitude、ΔISA、configuration 与 speed-law identity 完全同义时成立。邻近高度、插值、占位 configuration 或不匹配 speed target 均不能产生 pass。容差必须包含显示分辨率、输入量化传播与浮点项；缺项时证据不足。

pyBADA 3.16 是调用者批准的可信本地跨版本 oracle，必须匹配 expected commit 或 source-tree digest。`python -I`、精简环境与临时工作目录只提供环境卫生，不构成 sandbox、网络隔离或秘密隔离。pyBADA discrepancy 可支持趋势、符号或顺序分析，但不能证明 BADA 3.8.1 正确。

ADSBiq 是独立观测输入，不是 BADA 权威。BADA 交叉参考报告只能接收已验证 replay/statistics 的 digest、status 与聚合计数，不能接收观测行。在 release split 为空且阈值为 `not-established` 时，与 ADSBiq 派生指标一致仍不足以形成接受声明。

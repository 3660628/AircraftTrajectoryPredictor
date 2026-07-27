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

## 交叉参考边界

PTD/PTF 比较只在 phase、actual mass、pressure altitude、ΔISA、configuration 与 speed-law identity 完全同义时成立。邻近高度、插值、占位 configuration 或不匹配 speed target 均不能产生 pass。容差必须包含显示分辨率、输入量化传播与浮点项；缺项时证据不足。

pyBADA 3.16 是调用者批准的可信本地跨版本 oracle，必须匹配 expected commit 或 source-tree digest。`python -I`、精简环境与临时工作目录只提供环境卫生，不构成 sandbox、网络隔离或秘密隔离。pyBADA discrepancy 可支持趋势、符号或顺序分析，但不能证明 BADA 3.8.1 正确。

ADSBiq 是独立观测输入，不是 BADA 权威。BADA 交叉参考报告只能接收已验证 replay/statistics 的 digest、status 与聚合计数，不能接收观测行。在 release split 为空且阈值为 `not-established` 时，与 ADSBiq 派生指标一致仍不足以形成接受声明。

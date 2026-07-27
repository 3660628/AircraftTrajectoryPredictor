# 民航 BADA 模型假设与数据边界

> 用途：说明民航点质量 BADA 路径的假设、能力和证据边界。适用对象：解释 legacy/corrected 结果的研究人员与开发者。

本文只讨论民航 BADA。UAS 模型见 [UAS_SIX_DOF.md](UAS_SIX_DOF.md)。项目不作适航、导航或现实精度承诺。

## 共同边界

- 运行依赖用户合法取得的 EUROCONTROL BADA 数据。
- 输入质量、请求高度、速度、大气条件和航路有效性由调用者核验。
- 机场、跑道、航点和天气可能不完整或过时，不能替代权威航空资料。
- 点质量与工程近似不覆盖结构载荷、完整飞控、机组程序或认证性能计算。
- 未解析航点会明确失败，避免静默生成错误航迹。

## Legacy 与 corrected

| 项目 | legacy | corrected |
|---|---|---|
| 默认 CLI 模式 | 是 | 否，需 `--physics-mode corrected` 或场景配置 |
| 主要数据 | `SYNONYM.NEW` + OPF | OPF + APF |
| APF 用途 | 不作为主求解的程序速度权威 | 解析质量档与阶段 CAS/Mach 目标；缺失能力会 typed failure |
| 数值路径 | 既有航段推进 | 独立大气、forces/energy、midpoint/RK2 与事件协调 |
| 能力声明 | 完整传统主路径 | clean Mach cruise 有较强项目证据；完整阶段仅 experimental-supported |
| 回退 | 不适用 | corrected 不静默回退；hybrid 只在显式 capability 拒绝时记录回退 |

corrected 完整阶段可执行 departure ground run、takeoff、initial/clean climb、cruise、clean descent、approach、landing 和 arrival ground run，但这只表示实验实现、确定性和项目级数值检查。它不能与已建立合成 golden、公式和收敛证据的 **Jet / clean / 高于 CAS-Mach crossover 的 Mach cruise** 等量齐观。

Turboprop、Piston、数据不完整或越出包线的 corrected 请求会明确拒绝。实际内核写入样本与运行 manifest，不能用请求模式代替实际实现。

## 数据权威

常规运行目录由 `AIRCRAFT_TRAJECTORY_BADA_DIR` 或 `--bada-dir` 指定。统一 BADA registry 使用 `sourceId + family + version`，并区分：

- `runtime-authority`：允许进入运行时；
- `reference-only`：只用于来源、覆盖、指纹或比较；
- `external-oracle`：隔离外部实现，不是真值；
- `dummy-only`：只表示占位覆盖。

来源、版本、文件摘要和角色以 registry 与机器 manifest 为准，详见 [EXTERNAL_DATA.md](EXTERNAL_DATA.md)。wheel 与 sdist 不包含 BADA 文件。

## 证据解释

可运行、项目回归、BADA 交叉一致和观测准确是不同结论。外部实现共享数据或假设时，误差可能相关。没有独立观测与不确定度报告时，不得宣称现实正确。统一矩阵见 [VALIDATION.md](VALIDATION.md)。


## 低空 GPF 与 operational policy 边界

当前本地 runtime-authority 数据没有可验证、版本匹配的 BADA3 3.8.1 `BADA.GPF`
规则输入。因此，依赖 CVmin、速度增量或 Hmax 的低空 ARPM target/capture 会以
`BADA_GPF_RULES_UNAVAILABLE` 明确拒绝；APF/OPF 不能替代 GPF，代码也不会用
stall speed 加增量猜算。缺失诊断仅记录逻辑标识 `BADA.GPF` 以及所需 family/version，
不会暴露本地路径或内容。BADA4 和 BADA3 3.16 来源不能用于满足 3.8.1 契约。

测试可用带 `source_role=synthetic-fixture` 与显式 `ruleset_id` 的
`target_cas_knots` 检查算法，但这种输入只建立项目回归，不升级 BADA、完整 nominal
低空或科学准确性声明。takeoff 后 50 ft 阶段切换以及 2000/3000 ft 配置切换是当前
repository operational policy；它们不是从 BADA3 3.8.1 GPF 解析出的阈值。


## 交叉参考不可替代输入

PTD/PTF 表点只有在 phase、质量档/质量、压力高度、ΔISA、气动配置和速度律都可证明完全一致时才允许比较。中高空点优先，但高度接近不构成对齐；低空缺少版本匹配 GPF 或 corrected evaluator 未证明 configuration capture 时必须返回 `input-insufficient`。parser 的显示分辨率只贡献容差的一部分，不能替代输入量化 Jacobian 或浮点项。固定 ISA delta 没有显示分辨率，不得虚构量化；APF CAS/Mach token resolution 必须保留并按 active speed law 只传播对应 target，无法证明时相关字段保持证据不足。报告 point identity 由加盐、领域隔离的 canonical hidden-input hash 绑定；随附 sidecar 不是信任根，trusted validation 必须从显式本地 BADA/parser 与固定 point spec 重建，或匹配预登记 fixture/manifest digest。汇总分别统计 unique points 和 field comparisons，不把字段比较记录称为样本。Jacobian 使用各输入显示 resolution 作为中心差分步长，并以半步复算检查局部稳定性；不可稳定或输入 resolution 不可得时必须证据不足。PTF printable summary 与 PTD 点表语义分开，不能把聚合质量列或缺省阶段单元自动解释成 actual-mass 点。pyBADA 3.16 是跨版本外部 oracle，只用于 discrepancy/trend/sign/order，不能支持 BADA 3.8.1 正确性声明。ADSBiq 也只能通过已验证、无行数据的 replay/statistics 摘要进入该报告。


## pyBADA 本地执行信任边界

pyBADA oracle 是调用者批准的 trusted local code。执行前必须匹配显式 expected commit 或 source-tree digest；`python -I`、精简环境和临时 cwd 只减少环境耦合，属于 `environment-hygiene-only`，不是安全沙箱、秘密隔离或网络隔离。报告固定记录 `execution_trust=trusted-local-code` 与 `isolation=environment-hygiene-only`。代码提供可选 sandbox adapter contract，只有调用者接入真实隔离实现时才可改变隔离声明；项目不把普通子进程伪装成 sandbox。

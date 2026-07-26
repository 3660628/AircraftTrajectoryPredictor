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

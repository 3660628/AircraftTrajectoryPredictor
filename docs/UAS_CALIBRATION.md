[English](#english) | [简体中文](#简体中文)

<a id="english"></a>

# UAS Calibration, Data, and Release Evidence

## Evidence classes

- **Synthetic** data are generated fixtures or research baselines. They can test parsers, algorithms, numerical behavior, and reproducibility, but cannot establish aircraft accuracy.
- **Observational** data are measurements with recorded provenance, units, frames, clocks, quality flags, and uncertainty. Measurements support only the platform, configuration, operating domain, and split represented by the records.
- **Calibrated** parameters are fitted from an identified observational split under a frozen experiment manifest. Calibration improves agreement with those data; it does not independently validate the model or establish out-of-sample physical fidelity.

## Calibration entry points

An overlay is a path-limited parameter layer applied to an immutable base package. `Home.Experiments.calibration` provides lightweight, simulator-independent fitting utilities. `Home.UAS.Calibration.calibrate_platform` implements the auditable UAS artifact workflow: it freezes the base package, dataset and split hashes, random seed, stage dependencies, permitted parameter paths, overlay lineage, and source-data immutability. Outputs from the two entry points do not carry the same evidence status.

The machine contracts are in [`FlightDynamics/Home/UAS/Calibration/schema`](../FlightDynamics/Home/UAS/Calibration/schema), including [`experiment-manifest-v1.schema.json`](../FlightDynamics/Home/UAS/Calibration/schema/experiment-manifest-v1.schema.json) and [`observation-v1.schema.json`](../FlightDynamics/Home/UAS/Calibration/schema/observation-v1.schema.json).

## Dataset identity and splitting

A dataset manifest records file-relative paths and SHA-256 digests, channel definitions, SI units, frames, clocks, sample rates, sensor calibration, quality, saturation, dropout, and uncertainty. Generic untyped `values` payloads are rejected.

Each record is assigned once to `identification`, `development`, or `release`. Fitting and preprocessing estimates may use identification data; development data support model decisions; release data remain inaccessible to fitting code until final evaluation. Records sharing a raw parent, flight, experiment group, vehicle, or battery/cell identity must not cross splits. Derived records inherit the raw parent's split.

## Staged fitting and diagnostics

The strict workflow orders mass properties, motor/propeller, battery, hover/tethered, open-loop, and controller stages by declared dependencies. Each stage declares allowed parameter prefixes. Plant and controller parameters are not freely fitted together.

Fitting uses bounded, weighted, robust least squares with deterministic multi-start. Reports may include Jacobian rank and condition, covariance and correlation, profile results, residual diagnostics, and bootstrap intervals. A measurement floor above the target produces `insufficient`, not `pass`.

## Overlays and outputs

Calibration never modifies source telemetry or the base parameter package. A successful run writes `calibration-overlay.json`, `calibration-report.json`, and `SUPPLEMENT.json` atomically. An overlay is restricted to declared paths, binds the base digest and prior-value digest, and rejects conflicting edits to the same record. See [UAS Platforms](UAS_PLATFORMS.md) for base, overlay, and resolved identities.

## Crazyflie evidence boundary

`Home.UAS.Observational` normalizes bench motor/propeller, battery, and flight telemetry into strict observations. The repository distributes only a synthetic parser-contract fixture; raw and normalized observational assets remain in a user-controlled UAS data lake.

Evidence levels include `direct-crazyflie`, `component-method-other-platform`, and `synthetic`. Only direct, independent Crazyflie release holdouts can support a Crazyflie observational claim. Other-platform measurements can support method development or lineage; synthetic fixtures can support software-contract tests. Neither is Crazyflie truth.

Reality-accuracy evaluation requires motor/propeller data, battery data, and at least two independent flight run groups. Independence and split membership are derived from frozen manifests, not caller-supplied booleans. The bundled evidence does not meet these conditions, so the current observational, reality-accuracy, and overall claims remain `insufficient`.

## Trusted replay and V&V limits

A static digest proves artifact integrity, not numerical validity. Trusted release evidence must replay the actual base, overlays, normalized observations, evaluator source and configuration, thresholds, seed, and frozen manifests. The report generator recomputes required metrics and rejects missing or extra metrics, empty thresholds, identity leakage, inconsistent lineage, and caller-supplied claim escalation. The authoritative thresholds are [`thresholds-v1.json`](../FlightDynamics/Home/UAS/Observational/thresholds-v1.json).

```bash
python scripts/generate_crazyflie_vv_report.py --help
```

Calibration and replay provide traceability and repeatability. They do not replace independent validation, uncertainty characterization, domain-coverage analysis, or certification evidence.

---

<a id="简体中文"></a>

# UAS 校准、数据与发布证据

## 证据类别

- **合成数据**（`synthetic`）是生成的测试夹具或研究基线，可检验解析器、算法、数值行为和可复现性，但不能证明航空器准确性。
- **观测数据**（`observational`）是具有来源、单位、坐标系、时钟、质量标志和不确定度记录的测量。其证据范围仅覆盖记录所代表的平台、构型、运行域和拆分。
- **已校准参数**（`calibrated`）是在冻结实验清单约束下，使用 `identification` 观测拆分拟合得到的参数。校准改善对这些数据的拟合，不等于独立验证，也不证明样本外物理真实性。

## 校准入口

参数覆盖层是在不可变基础包上应用的参数层，其可修改路径受到限制。`Home.Experiments.calibration` 提供轻量且与模拟器无关的拟合工具。`Home.UAS.Calibration.calibrate_platform` 实现可审计 UAS 工件流程，冻结基础包、数据集与拆分摘要、随机种子、阶段依赖、允许的参数路径、参数覆盖层谱系，并保证源数据不变。两个入口的输出不具有相同证据等级。

机器契约位于 [`FlightDynamics/Home/UAS/Calibration/schema`](../FlightDynamics/Home/UAS/Calibration/schema)，包括 [`experiment-manifest-v1.schema.json`](../FlightDynamics/Home/UAS/Calibration/schema/experiment-manifest-v1.schema.json) 和 [`observation-v1.schema.json`](../FlightDynamics/Home/UAS/Calibration/schema/observation-v1.schema.json)。

## 数据身份与拆分

数据集清单记录相对路径和 SHA-256、通道定义、SI 单位、坐标系、时钟、采样率、传感器校准、质量、饱和、丢包和不确定度。无类型的通用 `values` 载荷会被拒绝。

每条记录只能分配到 `identification`、`development` 或 `release` 之一。拟合和预处理估计可使用 `identification`；`development` 用于模型决策；最终评估前，拟合代码不得访问 `release`。共享原始父记录、飞行、实验组、航空器或电池与电芯身份的记录不得跨拆分；派生记录继承原始父记录的拆分。

## 分阶段拟合与诊断

严格流程按依赖顺序处理质量属性、电机与螺旋桨、电池、悬停与系留、开环和控制器阶段。每个阶段声明允许的参数前缀；对象与控制器参数不得无约束地联合拟合。

拟合采用有界、加权的鲁棒最小二乘和确定性多起点。报告可包含雅可比矩阵的秩与条件数、协方差与相关性、剖面结果、残差诊断和自助法区间。测量下限高于目标时，结论为 `insufficient`，而非 `pass`。

## 参数覆盖层与输出

校准不修改源遥测数据或基础参数包。成功运行以原子方式写入 `calibration-overlay.json`、`calibration-report.json` 和 `SUPPLEMENT.json`。参数覆盖层只能修改声明路径，绑定基础包摘要和旧值摘要，并拒绝同一记录的冲突修改。基础包、参数覆盖层与解析后身份见 [UAS 平台](UAS_PLATFORMS.md#简体中文)。

## Crazyflie 证据边界

`Home.UAS.Observational` 将台架电机与螺旋桨、电池和飞行遥测规范化为严格观测记录。仓库只分发合成的解析器契约夹具；原始与规范化观测资产保留在用户控制的 UAS 数据湖中。

证据等级包括 `direct-crazyflie`、`component-method-other-platform` 和 `synthetic`。只有直接、独立的 Crazyflie `release` 留出集能支持 Crazyflie 的 `observational` 结论。其他平台测量可支持方法开发或来源追溯，合成夹具可支持软件契约测试；两者都不能作为 Crazyflie 真值。

`reality-accuracy` 评估要求电机与螺旋桨数据、电池数据及至少两个独立飞行组。独立性和拆分归属从冻结清单推导，不能由调用者布尔值自报。随包证据不满足这些条件，因此当前 `observational`、`reality-accuracy` 与 `overall` 结论均为 `insufficient`。

## 可信重放与 V&V 限制

静态摘要只证明工件完整性，不证明数值有效性。可信发布证据必须重放实际基础包、参数覆盖层、规范化观测、评估器源码与配置、阈值、随机种子和冻结清单。报告生成器重算必需指标，并拒绝缺失或多余指标、空阈值、身份泄漏、谱系不一致及调用者提供的结论升级。权威阈值为 [`thresholds-v1.json`](../FlightDynamics/Home/UAS/Observational/thresholds-v1.json)。

```bash
python scripts/generate_crazyflie_vv_report.py --help
```

校准与重放提供可追溯性和可重复性，但不能替代独立验证、不确定度刻画、运行域覆盖分析或认证证据。

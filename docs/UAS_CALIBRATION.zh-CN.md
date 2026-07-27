# UAS 校准、数据与发布证据

[English](UAS_CALIBRATION.md) | [简体中文](UAS_CALIBRATION.zh-CN.md)

> 范围：严格 UAS 校准流程、数据契约及发布结论所需证据。

## 证据类别

- **合成（synthetic）**数据是生成的测试夹具或研究基线，可检验解析器、算法、数值行为和可复现性，但不能证明航空器准确性。
- **观测（observational）**数据是具有来源、单位、坐标系、时钟、质量标志和不确定度记录的测量。其证据范围仅覆盖记录所代表的平台、构型、运行域和拆分。
- **已校准（calibrated）**参数是在冻结实验清单约束下，使用 identification 观测拆分拟合得到的参数。校准改善对这些数据的拟合，不等于独立验证，也不证明样本外物理真实性。

三类证据不可互换。模型可运行、合成回归通过或拟合成功，都不能提升 observational 或 reality-accuracy 结论。

## 校准入口

`Home.Experiments.calibration` 提供轻量且与模拟器无关的拟合工具。`Home.UAS.Calibration.calibrate_platform` 实现可审计 UAS 工件流程，冻结基础包、数据集与拆分摘要、随机种子、阶段依赖、允许参数路径、overlay 谱系和源数据不变性。两个入口的输出不具有相同证据等级。

机器契约位于 [`FlightDynamics/Home/UAS/Calibration/schema`](../FlightDynamics/Home/UAS/Calibration/schema)，包括 [`experiment-manifest-v1.schema.json`](../FlightDynamics/Home/UAS/Calibration/schema/experiment-manifest-v1.schema.json) 和 [`observation-v1.schema.json`](../FlightDynamics/Home/UAS/Calibration/schema/observation-v1.schema.json)。

## 数据身份与拆分

数据集清单记录相对路径和 SHA-256、通道定义、SI 单位、坐标系、时钟、采样率、传感器校准、质量、饱和、丢包和不确定度。无类型的通用 `values` 载荷会被拒绝。

每条记录只分配一次到 `identification`、`development` 或 `release`。拟合和预处理估计可使用 identification；development 用于模型决策；最终评估前，拟合代码不得访问 release。共享 raw parent、flight、experiment group、vehicle 或 battery/cell 身份的记录不得跨拆分；派生记录继承原始父级拆分。

## 分阶段拟合与诊断

严格流程按依赖组织 mass properties、motor/propeller、battery、hover/tethered、open-loop 和 controller 阶段。每阶段声明允许参数前缀，plant 与 controller 参数不得无约束地联合拟合。

拟合采用有界、加权、鲁棒最小二乘和确定性 multi-start。报告可包含 Jacobian 秩与条件数、协方差与相关性、profile、残差诊断和 bootstrap 区间。测量下限高于目标时，结论为 `insufficient`，而非 `pass`。

## Overlay 与输出

校准不修改源 telemetry 或基础参数包。成功运行以原子方式写入 `calibration-overlay.json`、`calibration-report.json` 和 `SUPPLEMENT.json`。Overlay 只能修改声明路径，绑定 base digest 和旧值 digest，并拒绝同一记录的冲突修改。基础、overlay 与 resolved 身份见 [UAS 平台](UAS_PLATFORMS.zh-CN.md)。

## Crazyflie 证据边界

`Home.UAS.Observational` 将台架 motor/propeller、battery 和 flight telemetry 规范化为严格 observations。仓库只分发合成 parser-contract fixture；原始与规范化观测资产保留在用户控制的 UAS 数据湖中。

证据等级包括 `direct-crazyflie`、`component-method-other-platform` 和 `synthetic`。只有直接、独立的 Crazyflie release holdout 能支持 Crazyflie observational 结论。其他平台测量可支持方法开发或谱系，合成夹具可支持软件契约测试；两者都不是 Crazyflie 真值。

Reality-accuracy 评估要求 motor/propeller 数据、battery 数据及至少两个独立 flight run group。独立性和拆分归属从冻结清单推导，不能由调用者布尔值自报。随包证据不满足这些条件，因此当前 observational、reality-accuracy 与 overall 结论均为 `insufficient`。

## 可信重放与 V&V 限制

静态摘要只证明工件完整性，不证明数值有效性。可信发布证据必须重放实际 base、overlays、规范化 observations、评估器源码与配置、阈值、seed 和冻结清单。报告生成器重算必需指标，并拒绝缺失或多余指标、空阈值、身份泄漏、谱系不一致及调用者提供的结论升级。权威阈值为 [`thresholds-v1.json`](../FlightDynamics/Home/UAS/Observational/thresholds-v1.json)。

```bash
python scripts/generate_crazyflie_vv_report.py --help
```

校准与重放提供可追溯性和可重复性，但不能替代独立验证、不确定度刻画、运行域覆盖分析或认证证据。

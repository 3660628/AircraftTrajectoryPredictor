# UAS 校准、数据与发布证据

> 用途：说明 UAS 严格校准流水线及其数据卡契约。适用对象：实验人员、参数维护者和 V&V 报告生成者。

## 两类校准入口

- `Home.Experiments.calibration`：轻量、模拟器无关的训练/验证拟合工具；适合教学与小型实验。
- `Home.UAS.Calibration.calibrate_platform`：严格 UAS 工件流水线；锁定 base、split、dataset hash、允许参数路径、overlay lineage 和原始数据不变性。

两者不能混用为同一证据等级。

## 数据契约与拆分

UAS dataset manifest 记录物理身份、相对路径、SHA-256、通道字段、SI 单位、frame、clock、采样率、传感器校准、质量、饱和、dropout 和 uncertainty。通用 `values` payload 会被 schema 拒绝。机器 schema 位于 [`FlightDynamics/Home/UAS/Calibration/schema`](../FlightDynamics/Home/UAS/Calibration/schema)。

数据只分配一次到：

- `identification`：允许拟合与预处理参数估计；
- `development`：用于开发判断；
- `release`：最终评估前不可被拟合代码访问。

同一 raw parent、flight、battery/cell 或 experiment group 不得跨 split；派生数据继承原始父级 split。

## 阶段与拟合门禁

严格流程按依赖推进 mass properties、motor/propeller、battery、hover/tethered、open-loop 和 controller。每阶段声明允许参数前缀；plant 与 controller 不同时自由拟合。

拟合使用有界、加权、鲁棒最小二乘和确定性 multi-start，并检查 Jacobian rank/condition、协方差/相关性、profile、残差和 bootstrap 区间。测量下限高于目标时，结论是 `insufficient`。

## Overlay 与产物

校准不修改源 telemetry 或基础参数包。成功后原子写出：

- `calibration-overlay.json`
- `calibration-report.json`
- `SUPPLEMENT.json`

Overlay 只能修改允许路径，绑定 base digest 与旧值 digest，并拒绝多个 overlay 对同一记录的冲突。基础/overlay/resolved 关系见 [UAS_PLATFORMS.md](UAS_PLATFORMS.md)。

## Observational 证据

`Home.UAS.Observational` 把 bench motor/propeller、battery 和 flight telemetry 规范化为严格 observations。原始和规范化数据位于用户 UAS 数据湖；发行包只含合成 parser-contract fixture。

来源区分 `direct-crazyflie`、`component-method-other-platform` 和 `synthetic`。只有直接、独立的 Crazyflie release holdout 能提升 Crazyflie observational claim。不同平台或方法数据只能提供 lineage/方法证据。阈值以 [`thresholds-v1.json`](../FlightDynamics/Home/UAS/Observational/thresholds-v1.json) 为权威。

现实准确要求 motor/propeller、battery 和至少两个独立 flight run group；缺失时 observational、reality accuracy 与 overall 保持 `insufficient`。独立性、domain、split 与 run group 不能由 run 或 evaluation 自报，而是从冻结 dataset/split manifest 的 raw parent、run、vehicle、battery、propeller、defect 与 session 身份派生；这些身份跨 split 泄漏时重放拒绝。

发行包目前没有可真实计算 prop/motor、battery 与 flight 全域指标的直接 Crazyflie 数据，因此默认报告仍为 `insufficient`。合成 fixture 只验证 parser/evaluator 算法，必须标记 `synthetic`，不得形成 direct release claim。

## Trusted replay

静态摘要只证明完整性。可信数值发布需要从实际 base、overlay、evaluator version、seed 和 config 重放，并逐字段比较可选 claimed artifact：

```bash
python scripts/generate_crazyflie_vv_report.py --help
```

观测发布只接受独立的 trusted observational replay specification。评估器重新读取 normalized evidence，按权威 `thresholds-v1.json` 重算完整 required metrics、measurement-floor gates、逐数据集 verdict 和聚合 verdict，并绑定 evaluator source/config/version hash、冻结 dataset/split manifests 与 normalized artifact hashes。静态 digest 仅证明完整性；若提供 claimed artifact，报告生成器逐字段与可信重放结果比较，调用者提供的 metrics、verdict、independent、split 或布尔值都不能提升证据。空/缺/多余 metrics、空 thresholds、身份或 lineage 不一致会被拒绝；measurement floor 高于目标或有效独立组不足只能得到 `insufficient`。不提供观测重放仍可生成报告，但 overall 保持 `insufficient`。

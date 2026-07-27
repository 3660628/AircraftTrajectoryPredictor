# UAS 数据卡索引

[English](UAS_DATA_CARD.md) | [简体中文](UAS_DATA_CARD.zh-CN.md)

> 范围：UAS 权威数据卡的稳定文档入口。

机器可读数据卡为 [`uas.data-card.json`](../FlightDynamics/Home/UAS/Platforms/data/uas.data-card.json)，由 [`data-card-v1.schema.json`](../FlightDynamics/Home/UAS/Platforms/schema/data-card-v1.schema.json) 校验，也可通过 `/api/v2/cards/data/uas` 获取。JSON 卡和 schema 是 claims、limitations 与 digests 的权威来源；本文不复制易变结论值。

随包数据集由可再分发的平台参数工件组成。目录元数据和公开规格不是观测证据。仓库未随包提供可证明现实物理准确性的数据集。

证据标签解释如下：

- `synthetic`：生成的夹具或研究基线，只适合软件与数值检查；
- `observational`：具有可审计来源和运行域身份的测量记录；
- `calibrated`：对已标识观测拆分拟合的参数，不是独立验证。

Crazyflie observational 结论需要直接、独立的 release holdout，覆盖 motor/propeller、battery 及至少两个 flight group。其他平台的组件参考和合成夹具不能满足该要求。拆分与重放控制见 [UAS 校准](UAS_CALIBRATION.zh-CN.md)，数据卡与平台关系见 [UAS 平台](UAS_PLATFORMS.zh-CN.md)。

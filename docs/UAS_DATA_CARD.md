[English](#english) | [简体中文](#简体中文)

<a id="english"></a>

# UAS Data Card Index

The machine-readable card is [`uas.data-card.json`](../FlightDynamics/Home/UAS/Platforms/data/uas.data-card.json), validated by [`data-card-v1.schema.json`](../FlightDynamics/Home/UAS/Platforms/schema/data-card-v1.schema.json). It is also exposed at `/api/v2/cards/data/uas`. The JSON card and schema are authoritative for claims, limitations, and digests; mutable claim values are not duplicated here.

The bundled dataset consists of redistributable platform parameter artifacts. Catalog metadata and public specifications are not observational evidence. The repository bundles no dataset that establishes physical reality accuracy.

Interpret evidence labels as follows:

- `synthetic`: generated fixtures or research baselines; suitable for software and numerical checks only;
- `observational`: measured records with auditable provenance and domain identity;
- `calibrated`: parameters fitted to an identified observational split; not independent validation.

A Crazyflie observational claim requires direct, independent release holdouts covering motor/propeller, battery, and at least two flight groups. Other-platform component references and synthetic fixtures cannot satisfy that requirement. See [UAS Calibration](UAS_CALIBRATION.md) for split and replay controls and [UAS Platforms](UAS_PLATFORMS.md) for card-to-platform relationships.

---

<a id="简体中文"></a>

# UAS 数据卡索引

机器可读数据卡为 [`uas.data-card.json`](../FlightDynamics/Home/UAS/Platforms/data/uas.data-card.json)，由 [`data-card-v1.schema.json`](../FlightDynamics/Home/UAS/Platforms/schema/data-card-v1.schema.json) 校验，也可通过 `/api/v2/cards/data/uas` 获取。JSON 卡和模式是结论、限制与摘要的权威来源；此索引不复制易变的结论值。

随包数据集由可再分发的平台参数工件组成。目录元数据和公开规格不是观测证据。仓库未随包提供可证明现实物理准确性的数据集。

证据标签解释如下：

- `synthetic`：生成的夹具或研究基线，只适合软件与数值检查；
- `observational`：具有可审计来源和运行域身份的测量记录；
- `calibrated`：对已标识观测拆分拟合的参数，不是独立验证。

Crazyflie 的 `observational` 结论需要直接、独立的 `release` 留出集，覆盖电机与螺旋桨、电池及至少两个飞行组。其他平台的组件参考和合成夹具不能满足该要求。拆分与重放控制见 [UAS 校准](UAS_CALIBRATION.md#简体中文)，数据卡与平台关系见 [UAS 平台](UAS_PLATFORMS.md#简体中文)。

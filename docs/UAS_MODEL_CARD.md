[English](#english) | [简体中文](#简体中文)

<a id="english"></a>

# UAS Model Card Index

Machine-readable model cards are stored in [`FlightDynamics/Home/UAS/Platforms/data`](../FlightDynamics/Home/UAS/Platforms/data) and exposed at `/api/v2/models/{model_id}/card`. The cards and platform registry are authoritative for claims, limitations, experimental status, and digests.

A model card separates software capability from scientific evidence. `runnable` means the implementation can execute under its declared contract. Formula, model-consistency, external-consistency, observational, and reality-accuracy findings require their own tests and evidence. Passing one category does not imply another.

The Crazyflie 2.1 card marks the model experimental and intended for simulation, research, and teaching. It does not make a certification claim. Direct independent release holdouts are absent from the bundled distribution; therefore observational and reality-accuracy evidence remains insufficient. Synthetic fixtures and measurements from other platforms cannot be relabeled as Crazyflie evidence.

See [UAS Platforms](UAS_PLATFORMS.md) for identities and parameter resolution, [UAS 6-DoF](UAS_SIX_DOF.md) for model assumptions, and [Validation](VALIDATION.md) for evidence categories.

---

<a id="简体中文"></a>

# UAS 模型卡索引

机器可读模型卡位于 [`FlightDynamics/Home/UAS/Platforms/data`](../FlightDynamics/Home/UAS/Platforms/data)，并通过 `/api/v2/models/{model_id}/card` 提供。模型卡与平台注册表是结论、限制、实验状态和摘要的权威来源。

模型卡将软件能力与科学证据分开。`runnable` 仅表示实现可按声明的契约执行。`formula`、`model-consistency`、`external-consistency`、`observational` 和 `reality-accuracy` 分别需要相应测试与证据；一类通过不能推导另一类通过。

Crazyflie 2.1 模型卡将该模型标记为 `experimental`，用途为仿真、研究和教学，不包含认证结论。随包发行物缺少直接、独立的 `release` 留出集，因此 `observational` 与 `reality-accuracy` 证据仍不充分。合成夹具和其他平台测量不得改标为 Crazyflie 证据。

身份与参数解析见 [UAS 平台](UAS_PLATFORMS.md#简体中文)，模型假设见 [UAS 六自由度](UAS_SIX_DOF.md#简体中文)，证据分类见 [验证文档](VALIDATION.md#简体中文)。

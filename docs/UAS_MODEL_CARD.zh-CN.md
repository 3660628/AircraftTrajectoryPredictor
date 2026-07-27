# UAS 模型卡索引

[English](UAS_MODEL_CARD.md) | [简体中文](UAS_MODEL_CARD.zh-CN.md)

> 范围：UAS 模型卡及其解释方式的稳定文档入口。

机器可读模型卡位于 [`FlightDynamics/Home/UAS/Platforms/data`](../FlightDynamics/Home/UAS/Platforms/data)，并通过 `/api/v2/models/{model_id}/card` 提供。模型卡与平台 registry 是 claims、limitations、experimental 状态和 digests 的权威来源。

模型卡将软件能力与科学证据分开。`runnable` 仅表示实现可按声明契约执行。Formula、model-consistency、external-consistency、observational 和 reality-accuracy 分别需要相应测试与证据；一类通过不推导另一类通过。

Crazyflie 2.1 模型卡将该模型标记为 experimental，用途为 simulation、research 和 teaching，不包含认证结论。随包发行物缺少直接、独立的 release holdout，因此 observational 与 reality-accuracy 证据仍不充分。合成夹具和其他平台测量不得改标为 Crazyflie 证据。

身份与参数解析见 [UAS 平台](UAS_PLATFORMS.zh-CN.md)，模型假设见 [UAS 六自由度](UAS_SIX_DOF.zh-CN.md)，证据分类见 [验证文档](VALIDATION.zh-CN.md)。

# UAS 平台与证据边界

[English](UAS_PLATFORMS.md) | [简体中文](UAS_PLATFORMS.zh-CN.md)

> 范围：平台选择、参数解析、卡片关系和证据边界。

`Home.UAS.Platforms` 是公共平台选择边界。静态 allowlist 将不可信标识符映射到已知工厂；标识符不会被解释为模块名或文件路径。

## 对象模型

```text
platform definition
  + dynamics implementation
  + platform artifact
  + model card and data card
  + immutable base parameter package
  + zero or more digest-bound overlays
  = ResolvedPlatform
```

Platform 固定 vehicle family/type、dynamics ID、capabilities 和工件引用。Model 标识动力学实现，例如 `point_mass_v1` 或 `six_dof_v1`。Base package 不可变。Overlay 在不改变平台身份、坐标系或 provenance 的前提下应用显式且路径受限的参数修改。Resolved object 在运行清单中记录 model、card、platform、parameter 和 overlay digests。

## 已注册平台

| Platform ID | 机型 | Dynamics | 证据边界 |
| --- | --- | --- | --- |
| `uas-point-mass-v1` | any | `point_mass_v1` | 兼容基线 |
| `research_fixed_wing_v1` | fixed-wing | `six_dof_v1` | 合成研究模型，不是真实航空器 |
| `research_quadrotor_v1` | multirotor | `six_dof_v1` | 合成研究模型，不是真实航空器 |
| `crazyflie_2_1_public_v1` | multirotor | `six_dof_v1` | 实验性算法发行物 |

运行时 registry 与 `/api/v2/platforms` 是当前可用性和能力的权威来源。

## 卡片与结论解释

机器 model cards 与 UAS data card 位于 [`FlightDynamics/Home/UAS/Platforms/data`](../FlightDynamics/Home/UAS/Platforms/data)。它们分别记录 runnable、formula、model consistency、external consistency、observational 和 reality-accuracy 证据。执行成功或内部一致性不能提升 observational 或 reality-accuracy 结论。

## Crazyflie 边界

Crazyflie 包将质量属性、几何、惯量、电机、桨、ESC、电池、控制器和传感器拆分为可审计记录。固定 firmware 引用只支持相应目标和源码可追溯性，不证明机体参数或真实飞行性能。

分类为 `calibration-required` 的记录在基础包中缺失并禁用。电气 plant 只有在兼容 overlay 提供允许值且匹配 base digest 时才可运行，否则 fail closed。数值发布要求 trusted replay。随包发行物缺少提升 observational 结论所需的直接、独立 release holdout，因此 observational、reality-accuracy 和 overall 仍为 `insufficient`。

参见 [UAS 校准](UAS_CALIBRATION.zh-CN.md)、[UAS 六自由度](UAS_SIX_DOF.zh-CN.md)和 [UAS 模型卡](UAS_MODEL_CARD.zh-CN.md)。

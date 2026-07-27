[English](#english) | [简体中文](#简体中文)

<a id="english"></a>

# UAS Platforms and Evidence Boundaries

`Home.UAS.Platforms` is the public platform-selection boundary. A static allowlist maps untrusted identifiers to known factories; identifiers are not interpreted as module names or filesystem paths. An overlay is a path-limited parameter layer applied to an immutable base package.

## Object model

```text
platform definition
  + dynamics implementation
  + platform artifact
  + model card and data card
  + immutable base parameter package
  + zero or more digest-bound overlays
  = ResolvedPlatform
```

A platform fixes the vehicle family and type, dynamics ID, capabilities, and artifact references. A model identifies the point-mass or six-degree-of-freedom (6-DoF) dynamics implementation, such as `point_mass_v1` or `six_dof_v1`. The base package is immutable. An overlay applies explicit, path-limited parameter changes without changing platform identity, frames, or provenance. The resolved object records model, card, platform, parameter, and overlay digests in the run manifest.

## Registered platforms

| Platform ID | Vehicle type | Dynamics | Evidence boundary |
| --- | --- | --- | --- |
| `uas-point-mass-v1` | any | `point_mass_v1` | compatibility baseline |
| `research_fixed_wing_v1` | fixed-wing | `six_dof_v1` | synthetic research model; not a real aircraft |
| `research_quadrotor_v1` | multirotor | `six_dof_v1` | synthetic research model; not a real aircraft |
| `crazyflie_2_1_public_v1` | multirotor | `six_dof_v1` | experimental algorithm release |

The runtime registry and `/api/v2/platforms` are authoritative for current availability and capabilities.

## Cards and claim interpretation

Machine model cards and the UAS data card are stored in [`FlightDynamics/Home/UAS/Platforms/data`](../FlightDynamics/Home/UAS/Platforms/data). They distinguish runnable, formula, model consistency, external consistency, observational, and reality-accuracy evidence. Execution success or internal consistency cannot raise an observational or reality-accuracy verdict.

## Crazyflie boundary

The Crazyflie package separates mass properties, geometry, inertia, motors, propellers, ESC, battery, controllers, and sensors into auditable records. A pinned firmware reference supports only the associated target and source-code traceability; it does not establish airframe parameters or real-flight performance.

Records classified `calibration-required` are missing and disabled in the base package. The electrical plant fails closed unless a compatible overlay supplies permitted values and matches the base digest. Trusted replay is required for a numerical release. The bundled distribution lacks the direct, independent release holdouts needed for observational escalation, so observational, reality-accuracy, and overall claims remain `insufficient`.

See [UAS Calibration](UAS_CALIBRATION.md), [UAS 6-DoF](UAS_SIX_DOF.md), and [UAS Model Card](UAS_MODEL_CARD.md).

---

<a id="简体中文"></a>

# UAS 平台与证据边界

`Home.UAS.Platforms` 是公共平台选择边界。静态允许列表将不可信标识符映射到已知工厂；标识符不会被解释为模块名或文件路径。参数覆盖层是在不可变基础包上应用的参数层，其可修改路径受到限制。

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

平台定义固定航空器族与类型、动力学 ID、能力和工件引用。模型指定点质量或六自由度（6-DoF）动力学实现，例如 `point_mass_v1` 或 `six_dof_v1`。基础包不可变；参数覆盖层只能修改明确允许的路径，且不得改变平台身份、坐标系或来源。解析后的平台在运行清单中记录模型、卡片、平台、参数和参数覆盖层的摘要。

## 已注册平台

| 平台 ID | 机型 | 动力学 | 证据边界 |
| --- | --- | --- | --- |
| `uas-point-mass-v1` | 任意 | `point_mass_v1` | 兼容基线 |
| `research_fixed_wing_v1` | 固定翼 | `six_dof_v1` | 合成研究模型，不是真实航空器 |
| `research_quadrotor_v1` | 多旋翼 | `six_dof_v1` | 合成研究模型，不是真实航空器 |
| `crazyflie_2_1_public_v1` | 多旋翼 | `six_dof_v1` | 实验性算法发行物 |

运行时注册表与 `/api/v2/platforms` 是当前可用性和能力的权威来源。

## 卡片与结论解释

机器可读的模型卡和 UAS 数据卡位于 [`FlightDynamics/Home/UAS/Platforms/data`](../FlightDynamics/Home/UAS/Platforms/data)。它们分别记录 `runnable`、`formula`、`model-consistency`、`external-consistency`、`observational` 和 `reality-accuracy` 证据。执行成功或内部一致性不能提升 `observational` 或 `reality-accuracy` 结论。

## Crazyflie 边界

Crazyflie 包将质量属性、几何、惯量、电机、桨、ESC、电池、控制器和传感器拆分为可审计记录。固定的固件引用只支持相应目标和源码追溯，不能证明机体参数或真实飞行性能。

标记为 `calibration-required` 的记录在基础包中缺失并禁用。只有兼容的参数覆盖层提供允许值且匹配基础包摘要时，电气对象才可运行；否则失败关闭。数值发布要求可信重放。随包发行物缺少直接、独立的发布留出集，`observational`、`reality-accuracy` 和 `overall` 结论均保持 `insufficient`。

参见 [UAS 校准](UAS_CALIBRATION.md#简体中文)、[UAS 六自由度](UAS_SIX_DOF.md#简体中文)和 [UAS 模型卡](UAS_MODEL_CARD.md#简体中文)。

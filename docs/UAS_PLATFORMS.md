# UAS 平台与证据入口

> 用途：解释 UAS 平台选择、参数解析和证据卡关系。适用对象：UAS 使用者、平台维护者和校准人员。

`Home.UAS.Platforms` 是公共平台选择边界。静态 allowlist 把不可信 ID 映射到已知工厂；ID 不会被当作模块名或文件路径。

## 对象关系

```text
platform definition
  ├─ model / dynamics implementation
  ├─ platform artifact
  ├─ model card
  ├─ data card
  └─ base parameter package + calibration overlay(s)
                                  ↓
                           ResolvedPlatform
```

- **platform**：锁定 vehicle family/type、dynamics、model ID、能力和工件引用。
- **model**：实际动力学实现，如 `point_mass_v1` 或 `six_dof_v1`。
- **base**：不可变基础参数包。
- **overlay**：摘要锁定、路径受限的显式参数修改，不改变平台身份、frame 或 provenance。
- **resolved**：组合后用于运行与 manifest 的不可变选择，记录 model/card/platform/parameter/overlay digests。

## 注册 ID

| Platform ID | 类型 | Dynamics | 边界 |
|---|---|---|---|
| `uas-point-mass-v1` | any | `point_mass_v1` | 内置兼容基线 |
| `research_fixed_wing_v1` | fixed-wing | `six_dof_v1` | 合成研究模型，不代表真实机型 |
| `research_quadrotor_v1` | multirotor | `six_dof_v1` | 合成研究模型，不代表真实机型 |
| `crazyflie_2_1_public_v1` | multirotor | `six_dof_v1` | experimental algorithm release |

注册表与 API `/api/v2/platforms` 是能力状态的权威来源。

## Cards 与证据

机器 model cards 位于 [`FlightDynamics/Home/UAS/Platforms/data`](../FlightDynamics/Home/UAS/Platforms/data)，data card 为 `uas.data-card.json`。Card 分别记录 runnable、formula、model consistency、external consistency、observational 和 reality accuracy；摘要用于检测漂移。

执行成功或模型一致不能提升 observational/reality。缺少直接、独立 release holdout 时，相关结论保持 `insufficient`。Markdown 不复制 cards 的完整 claims，以免形成第二事实源。

## Crazyflie 边界

Crazyflie 基础包把质量、几何、惯量、电机、桨、ESC、电池、控制器和传感器拆成记录。固定 firmware 只能证明对应目标和可追溯代码事实；它不自动证明机体参数或现实性能。

基础包中标为 `calibration-required` 的记录默认禁用。运行必须提供与 base digest 匹配、允许路径明确且无冲突的 overlay；否则 fail closed。数值发布必须 trusted replay。当前 observational、reality accuracy 与 overall 均 insufficient。

校准和数据契约见 [UAS_CALIBRATION.md](UAS_CALIBRATION.md)，动力学见 [UAS_SIX_DOF.md](UAS_SIX_DOF.md)。

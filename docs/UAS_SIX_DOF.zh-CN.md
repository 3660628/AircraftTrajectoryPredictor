# UAS 六自由度研究模型

[English](UAS_SIX_DOF.md) | [简体中文](UAS_SIX_DOF.zh-CN.md)

> 范围：`Home.UAS.SixDOF` 的运行契约、物理假设、数值方法和验证限制。

UAS 实现与民航 `BadaAircraftPerformance` 隔离。`point_mass_v1` 与 `six_dof_v1` 均为可选动力学，平台 registry 选择实现和参数工件。

## 坐标系与状态

所有量使用 SI。位置和地速使用本地 ENU；机体系向量、力、力矩、角速率和作用点使用 FRD。Hamilton `wxyz` 四元数主动将 body-FRD 向量旋转到 ENU，并在每个接受步后归一化。权威不可变状态类型位于 [`Home.UAS.SixDOF.types`](../FlightDynamics/Home/UAS/SixDOF/types.py)。

`six_dof_state_v1` 包含时间、ENU 位置与地速、姿态、FRD 角速率、执行器状态、转子电气状态，以及电池 charge、RC 和 temperature 状态。

## 方程与假设

刚体采用 Newton-Euler 平动与转动方程。实现假设航空器为刚体，质量与惯量参数化，使用局部笛卡尔坐标系，并采用模型特定的气动与推进映射。除非显式组件提供，否则不包含结构柔性、损伤、CFD 保真度的旋翼尾流相互作用、电磁效应或认证级传感器与执行器行为。

`ElectricQuadrotorSystem` 在每个 RK4 stage 联立环境、局部入流、Thevenin 电池、ESC、直流电机、CT/CQ 映射、刚体载荷及电热状态。地效为默认关闭的实验组件；启用时要求显式旋翼半径和有效 `h/R` 包线。研究固定翼和四旋翼参数集是合成基线，不是制造商验证的航空器模型。

## 积分与调度

模型使用固定步长 RK4，并在四个 stage 重算导数。诊断按 RK4 一致权重累计。整数 tick 多速率调度器以 sample-and-hold 方式运行 mission、guidance、position、attitude、sensor、estimator 和 output 通道。运行频率来自 `RateConfig` 与解析后的平台参数。

随机传感器流由 `(run_seed, sensor_id, sample_index)` 派生。Scheduler、mission、controller、estimator、sensors 和 wind 使用 checkpoint/commit/rollback 语义；被拒绝 tick 不推进已接受状态。

## 环境与输出

环境快照提供风、密度、压力、温度、地形和冻结 gust。平均风只应用一次，gust 单独叠加。低频 canonical trajectory 与高频 full state 是不同输出。Web API 通过 `/api/v2/simulations/{id}/full-state` 分页提供 full state，并支持 JSONL 下载。

Typed gates 覆盖非有限状态、连续电池限制、propeller-map 边界、碰撞与事件定位、参数缺失和平台 capability。门禁仅证明声明契约得到执行，不证明阈值或底层物理对真实航空器正确。

## V&V 限制

验证中的 verification 应覆盖方程、数值不变量、收敛性、确定性、事件处理和工件身份；validation 需要具有不确定度和运行域覆盖的独立观测。校准使用观测估计参数，因此同一拆分不能同时作为独立验证。对 Crazyflie，缺少已校准电气 plant 参数会 fail closed；随包证据仍不足以支持 reality-accuracy 结论。

参见 [UAS 平台](UAS_PLATFORMS.zh-CN.md)、[UAS 校准](UAS_CALIBRATION.zh-CN.md)、[低空环境](LOW_ALTITUDE_ENVIRONMENT.zh-CN.md)和 [验证文档](VALIDATION.zh-CN.md)。

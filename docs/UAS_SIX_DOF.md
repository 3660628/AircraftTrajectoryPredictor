# UAS SixDOF 研究核心

> 用途：概述六自由度模型的运行契约和能力边界。适用对象：UAS 仿真使用者、模型开发者和验证人员。

`Home.UAS.SixDOF` 与民航 `BadaAircraftPerformance` 隔离。`point_mass_v1` 与 `six_dof_v1` 都是现有可选动力学；平台由 [UAS_PLATFORMS.md](UAS_PLATFORMS.md) 中的 registry 选择。

## Frames 与状态

所有量使用 SI。位置与地速使用本地 ENU；机体系向量、力矩、角速率和作用点使用 FRD。四元数采用 Hamilton `wxyz`，主动把 body FRD 旋转到 ENU，并在接受的步后归一化。

`six_dof_state_v1` 状态包含时间、ENU 位置/地速、姿态四元数、FRD 角速率、执行器、转子电气状态以及电池 charge/RC/temperature。机器契约以 `Home.UAS.SixDOF.types` 为准。

## 积分与调度

固定步长 RK4 在每个 stage 重新计算导数，并用一致权重积累诊断。多速率调度器以整数 tick 运行 mission、guidance、position、attitude、sensor、estimator 和 output 通道，使用 sample-and-hold。默认频率由 `RateConfig` 与解析后的平台参数决定，不在 Markdown 固定复制。

随机传感器由 `(run_seed, sensor_id, sample_index)` 派生。环境、gust 和控制状态采用 checkpoint/commit/rollback 语义；只有接受的 tick 才提交状态。

## Electric plant 与环境

`ElectricQuadrotorSystem` 在每个 RK4 stage 联立环境、局部入流、Thevenin 电池、ESC、直流电机、CT/CQ 映射、刚体载荷与热/电荷状态。诊断包含请求/交付功率、电流、电压、转子 RPM/推力/扭矩、包线和能量闭合。

环境快照包含风、密度、压力、温度、地形和冻结 gust。平均风只进入一次；gust 单独叠加。地效是默认关闭的实验组件，需显式半径和 `h/R` 包线。

## 输出与门禁

运行结果包含低频 canonical trajectory 与高频 full-state；Web 通过 `/api/v2/simulations/{id}/full-state` 分页显示，并提供 JSONL 下载。因此“无 Web UI”已经过时。

典型 typed gates 包括非有限状态、连续电池限制、propeller map 越界、碰撞/事件定位、参数缺失与平台 capability。Crazyflie 电气 plant 缺校准 overlay 时 fail closed，不代入合成默认值。

研究固定翼和四旋翼参数是合成基线，不代表具体制造商产品。验证等级见 [VALIDATION.md](VALIDATION.md)，低空环境见 [LOW_ALTITUDE_ENVIRONMENT.md](LOW_ALTITUDE_ENVIRONMENT.md)。

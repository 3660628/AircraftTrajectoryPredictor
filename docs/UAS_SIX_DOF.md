[English](#english) | [简体中文](#简体中文)

<a id="english"></a>

# UAS Six-Degree-of-Freedom (6-DoF) Research Model

The UAS implementation is isolated from civil `BadaAircraftPerformance`. Both point-mass (`point_mass_v1`) and six-degree-of-freedom (6-DoF, `six_dof_v1`) dynamics are selectable; the platform registry selects the implementation and parameter artifacts.

## Frames and state

All quantities use SI units. Position and ground velocity use local ENU. Body vectors, forces, moments, angular rates, and application points use FRD. Hamilton `wxyz` quaternions actively rotate body-FRD vectors into ENU and are normalized after each accepted step. The authoritative immutable state types are in [`Home.UAS.SixDOF.types`](../FlightDynamics/Home/UAS/SixDOF/types.py).

The `six_dof_state_v1` state includes time, ENU position and ground velocity, attitude, FRD angular rate, actuator states, rotor electrical states, and battery charge, RC, and temperature states.

## Equations and assumptions

The rigid body uses Newton-Euler translation and rotation. The implementation assumes a rigid vehicle, parameterized mass and inertia, a local Cartesian frame, and model-specific aerodynamic and propulsion maps. It does not model structural flexibility, damage, rotor wake interaction at CFD fidelity, electromagnetic effects, or certification-grade sensor and actuator behavior unless an explicit component implements them.

`ElectricQuadrotorSystem` couples the environment, local inflow, Thevenin battery, ESC, DC motor, CT/CQ maps, rigid-body loads, and electrical/thermal states at each RK4 stage. Ground effect is experimental and disabled by default; enabling it requires an explicit rotor radius and valid `h/R` envelope. Research fixed-wing and quadrotor parameter sets are synthetic baselines, not manufacturer-validated aircraft models.

## Integration and scheduling

The model uses fixed-step RK4 and recomputes derivatives at all four stages. Diagnostics are accumulated with RK4-consistent weights. An integer-tick multi-rate scheduler runs mission, guidance, position, attitude, sensor, estimator, and output channels with sample-and-hold behavior. Runtime rates come from `RateConfig` and resolved platform parameters.

Random sensor streams derive from `(run_seed, sensor_id, sample_index)`. Scheduler, mission, controller, estimator, sensors, and wind use checkpoint/commit/rollback semantics; rejected ticks do not advance their accepted state.

## Environment and outputs

An environment snapshot supplies wind, density, pressure, temperature, terrain, and frozen gust. Mean wind is applied once and gust is added separately. Low-frequency canonical trajectories and high-frequency full state are distinct outputs. The web API exposes paginated full state at `/api/v2/simulations/{id}/full-state` and supports JSONL download.

Typed gates cover non-finite states, continuous battery limits, propeller-map bounds, collision/event location, missing parameters, and platform capability. A gate demonstrates enforcement of a declared contract; it does not prove that its threshold or underlying physics is correct for a real vehicle.

## V&V limitations

Verification should cover equations, invariants, convergence, determinism, event handling, and artifact identity. Validation requires independent observations with uncertainty and domain coverage. Calibration uses observations to estimate parameters and therefore cannot serve as independent validation on the same split. For Crazyflie, missing calibrated electrical-plant values cause a fail-closed result, and bundled evidence remains insufficient for reality-accuracy claims.

See [UAS Platforms](UAS_PLATFORMS.md), [UAS Calibration](UAS_CALIBRATION.md), [Low-Altitude Environment](LOW_ALTITUDE_ENVIRONMENT.md), and [Validation](VALIDATION.md).

---

<a id="简体中文"></a>

# UAS 六自由度（6-DoF）研究模型

UAS 实现与民航 `BadaAircraftPerformance` 隔离。平台注册表可选择点质量（`point_mass_v1`）或六自由度（6-DoF，`six_dof_v1`）动力学，并解析相应参数工件。

## 坐标系与状态

所有量使用国际单位制。位置和地速采用本地东-北-天（ENU）坐标系；机体系向量、力、力矩、角速率和作用点采用前-右-下（FRD）坐标系。Hamilton `wxyz` 四元数主动将机体 FRD 向量旋转到 ENU，并在每个接受步后归一化。权威不可变状态类型位于 [`Home.UAS.SixDOF.types`](../FlightDynamics/Home/UAS/SixDOF/types.py)。

`six_dof_state_v1` 包含时间、ENU 位置与地速、姿态、FRD 角速率、执行器状态、转子电气状态，以及电池电量、内阻和温度状态。

## 方程与假设

刚体采用 Newton-Euler 平动与转动方程。实现假设航空器为刚体，质量与惯量参数化，使用局部笛卡尔坐标系，并采用模型特定的气动与推进映射。除非显式组件提供，否则不包含结构柔性、损伤、CFD 保真度的旋翼尾流相互作用、电磁效应或认证级传感器与执行器行为。

`ElectricQuadrotorSystem` 在每个 RK4 阶段联立环境、局部入流、戴维南电池模型、ESC、直流电机、CT/CQ 映射、刚体载荷及电热状态。地效为默认关闭的实验组件；启用时要求显式旋翼半径和有效 `h/R` 包线。研究固定翼和四旋翼参数集是合成基线，不是制造商验证的航空器模型。

## 积分与调度

模型使用固定步长 RK4，并在四个阶段重算导数。诊断量按与 RK4 一致的权重累计。整数时基的多速率调度器以采样保持方式运行任务、制导、位置、姿态、传感器、估计器和输出通道。运行频率来自 `RateConfig` 与解析后的平台参数。

随机传感器流由 `(run_seed, sensor_id, sample_index)` 派生。调度器、任务、控制器、估计器、传感器和风模型采用检查点、提交与回滚语义；被拒绝的时刻不会推进已接受状态。

## 环境与输出

环境快照提供风、密度、压力、温度、地形和冻结阵风。平均风只应用一次，阵风单独叠加。低频标准轨迹与高频完整状态是两类输出。Web API 通过 `/api/v2/simulations/{id}/full-state` 分页提供完整状态，并支持 JSONL 下载。

类型化门禁覆盖非有限状态、连续电池限制、螺旋桨映射边界、碰撞与事件定位、参数缺失和平台能力。门禁只能证明声明的契约得到执行，不能证明阈值或底层物理适用于真实航空器。

## V&V 限制

验证工作应检查方程、数值不变量、收敛性、确定性、事件处理和工件身份；确认模型与现实的一致性则需要带有不确定度且覆盖运行域的独立观测。校准使用观测估计参数，同一数据拆分不能再作独立验证。Crazyflie 缺少已校准的电气对象参数时会失败关闭；随包证据仍不足以支持 `reality-accuracy` 结论。

参见 [UAS 平台](UAS_PLATFORMS.md#简体中文)、[UAS 校准](UAS_CALIBRATION.md#简体中文)、[低空环境](LOW_ALTITUDE_ENVIRONMENT.md#简体中文)和 [验证文档](VALIDATION.md#简体中文)。

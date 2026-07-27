# AircraftTrajectoryPredictor

[English](README.md) | [简体中文](README.zh-CN.md)

AircraftTrajectoryPredictor 是面向研究、教学和软件验证的项目，包含两个相互隔离的仿真领域：

- **民航 BADA**：基于运行者合法取得并获许可的 EUROCONTROL BADA 数据计算点质量轨迹。legacy 内核为默认模式；corrected 内核在已建立证据的 clean Mach cruise 范围之外仍属实验能力。
- **UAS**：提供 point-mass 与固定翼/多旋翼六自由度研究模型、平台参数包、校准流程和观测证据工具。

本项目不是认证飞行管理、签派、空管、导航或飞控系统。

## 能力与证据状态

| 能力 | 实现状态 | 运行条件 | 证据边界 |
|---|---|---|---|
| 民航 legacy BADA | 完整航段主路径 | 本地合法 BADA 数据 | 项目回归与可选交叉参考证据；不构成一般现实精度声明 |
| 民航 corrected clean Mach cruise | 独立 OPF/APF 内核 | 兼容 Jet OPF/APF 数据 | 合成 golden、公式、事件、闭合与收敛证据 |
| 民航 corrected 完整阶段 | 实验能力 | 兼容 Jet OPF/APF 数据 | 项目不变量与步长检查；不等同于 clean Mach cruise 的证据范围 |
| UAS point-mass | 已实现 | 内置平台 | 确定性项目回归；现实精度证据不足 |
| UAS SixDOF 研究基线 | 已实现 | 内置合成固定翼与四旋翼平台 | 公式、数值与回归证据；不代表真实机型 |
| Crazyflie 2.1 | 实验算法发布 | 显式基础参数与校准 overlay | 数值发布依赖可信重放；观测、现实精度与总体证据仍为不足 |

证据术语与门禁见[验证与回归](docs/VALIDATION.zh-CN.md)。

## 安装

需要 Python 3.12 或更高版本。

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
aircraft-trajectory --help
```

## 民航 CLI

本仓库不分发 BADA 数据。取得所需许可并准备本地数据目录后运行：

```bash
export AIRCRAFT_TRAJECTORY_BADA_DIR="$HOME/private/bada"
aircraft-trajectory \
  'ADEP/LFBO/32R-LMG-RTN-TSU-ADES/LFPO/02' \
  --aircraft A320 --flight-level 310 --cruise-mach 0.78 \
  --mass-kg 62000 --output-dir ./results
```

未提供航路时，CLI 使用 Toulouse–Paris Orly 示例。Scenario v2、物理模式显式选择、导出和本地 Web 流程见[教程](docs/TUTORIAL.zh-CN.md)。

## 本地 Web 应用

```bash
python -m pip install -e ".[web]"
aircraft-trajectory-web --host 127.0.0.1
```

启动器仅绑定回环地址，并使用进程内 session token。它不提供公网认证、TLS 或多租户隔离。前端开发见 [Web README](web/README.zh-CN.md)。

## 数据与许可

- BADA 由 EUROCONTROL 单独许可。wheel、源码发行包和 Git 历史不得包含 OPF、APF、PTD、PTF 或 `SYNONYM.NEW` 文件。
- 随包导航数据的来源与许可记录在[环境数据许可](FlightDynamics/Home/Environment/DATA_LICENSE.zh-CN.md)中。这些数据不是认证航空资料。
- 民航 BADA 外部数据湖与 UAS 公开证据数据湖相互隔离。许可条款缺失或未知不代表允许下载、使用或再分发。
- 机器可读 schema、registry、运行 manifest 和证据记录是版本、参数、来源与证据状态的权威依据；Markdown 文档说明其使用方式。

详见[外部数据](docs/EXTERNAL_DATA.zh-CN.md)与 [`THIRD_PARTY_NOTICES`](THIRD_PARTY_NOTICES)。

## 文档

文档入口为 [docs/index.zh-CN.md](docs/index.zh-CN.md)。

## 基础检查

```bash
python scripts/check_tutorial.py
python scripts/manage_scientific_baselines.py verify
python -m pytest tests/test_scientific_baselines.py tests/test_low_altitude_environment.py
cd web && npm test && npm run lint && npm run build
```

## 安全限制

本软件及其输出不得用于实时导航、冲突探测、飞行控制、运行签派、适航认证或其他安全关键决策。成功执行、项目回归、BADA 一致或外部模型一致均不构成现实精度证据。

# AircraftTrajectoryPredictor

> 用途：说明项目定位、安装入口与证据边界。适用对象：首次使用者、研究人员和开发者。

AircraftTrajectoryPredictor 是面向研究、教学与软件验证的轨迹仿真项目，包含两条相互隔离的能力线：

- **民航 BADA**：基于用户合法取得的 EUROCONTROL BADA 数据运行点质量轨迹；支持 legacy 内核与实验级 corrected 内核。
- **UAS SixDOF**：提供 UAS point-mass 与固定翼/多旋翼六自由度研究模型、平台参数包、校准和观测证据流程。

项目不是认证飞行管理、签派、空管、导航或飞控系统。

## 成熟度

| 能力 | 已实现 | 可运行条件 | 证据边界 |
|---|---|---|---|
| 民航 legacy BADA | 完整航段主路径 | 本地合法 BADA 数据 | 有回归与可选交叉参考；不证明现实精度 |
| 民航 corrected clean Mach cruise | 独立 OPF/APF 内核 | 兼容 Jet OPF/APF | 有合成回归、公式与收敛证据 |
| 民航 corrected 完整阶段 | 实验支持 | 兼容 Jet OPF/APF | experimental；不得等同于已验证的 clean Mach cruise |
| UAS point-mass | 可运行 | 内置平台 | 有确定性回归；现实准确性不足 |
| UAS SixDOF 研究基线 | 可运行 | 内置合成固定翼/四旋翼平台 | 公式、数值与回归证据；非真实机型 |
| Crazyflie 2.1 | experimental algorithm release | 显式基础参数与校准 overlay | 数值发布依赖 trusted replay；observational、reality 与 overall 均 insufficient |

证据术语与测试门禁见 [验证说明](docs/VALIDATION.md)。

## 快速安装

需要 Python 3.12 或更高版本：

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
aircraft-trajectory --help
```

### CLI

BADA 不随项目分发。取得许可并准备本地目录后运行：

```bash
export AIRCRAFT_TRAJECTORY_BADA_DIR="$HOME/private/bada"
aircraft-trajectory \
  'ADEP/LFBO/32R-LMG-RTN-TSU-ADES/LFPO/02' \
  --aircraft A320 --flight-level 310 --cruise-mach 0.78 \
  --mass-kg 62000 --output-dir ./results
```

未提供航路时，CLI 使用 Toulouse–Paris Orly 示例。详细流程见 [中文教程](docs/TUTORIAL.zh-CN.md)。

### Web

```bash
python -m pip install -e ".[web]"
aircraft-trajectory-web --host 127.0.0.1
```

启动器仅绑定回环地址，并使用进程内 session token。它不提供公网认证、TLS 或多租户隔离。前端开发见 [Web 开发文档](web/README.md)。

## 数据与许可警告

- BADA 由 EUROCONTROL 单独许可；wheel、sdist 和 Git 不包含 `OPF`、`APF`、`PTD`、`PTF` 或 `SYNONYM.NEW`。
- 导航数据来源和许可见 [环境数据许可](FlightDynamics/Home/Environment/DATA_LICENSE.md)。这些数据不是认证航空资料。
- BADA 外部数据湖与 UAS 公开证据数据湖彼此隔离；未知许可不代表允许下载、使用或再分发。
- 机器 JSON、schema、registry 和运行 manifest 是版本、参数、来源与证据状态的权威记录；Markdown 只解释使用方式。

详见 [外部数据](docs/EXTERNAL_DATA.md) 与 `THIRD_PARTY_NOTICES`。

## 文档地图

唯一导航入口是 [docs/index.md](docs/index.md)。

## 最小验证

```bash
python scripts/check_tutorial.py
python scripts/manage_scientific_baselines.py verify
python -m pytest tests/test_scientific_baselines.py tests/test_low_altitude_environment.py
cd web && npm test && npm run lint && npm run build
```

## 非认证声明

本项目及其输出不得用于实时导航、冲突探测、飞行控制、法定放行、适航认证或生命安全决策。软件可运行、回归通过、BADA 一致或外部模型一致，都不等同于现实准确。

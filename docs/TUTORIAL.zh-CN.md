# AircraftTrajectoryPredictor 教程

[English](TUTORIAL.md) | [简体中文](TUTORIAL.zh-CN.md)

本教程定义可复现的本地研究流程。本项目不是认证导航、签派、空管或飞控系统。解释结果前必须确认数据许可。

## 1. 安装项目

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev,web]"
aircraft-trajectory --help
aircraft-trajectory-web --help
```

天气、Parquet 和地形支持分别使用 `.[weather]`、`.[parquet]` 和 `.[terrain]` extra。

## 2. 配置民航 BADA 数据

源码和发行工件均不包含 BADA。取得所需许可后，将兼容的 `SYNONYM.NEW` 和 OPF 文件，以及 corrected 模式所需的 APF 文件放入本地目录。

```bash
export AIRCRAFT_TRAJECTORY_BADA_DIR="$HOME/private/bada"
aircraft-trajectory --version
```

两个 BADA 环境变量的作用域不同：

- `AIRCRAFT_TRAJECTORY_BADA_DIR`：CLI、Web 应用和常规仿真的运行时目录；等价于 CLI `--bada-dir` 选项。
- `ATP_BADA_DIR`：仅用于 `scripts/manage_scientific_baselines.py` 中依赖本地许可数据的 A320 基线命令；不是通用运行时设置。

BADA 文件不得提交或打包。模型边界见 [BADA 模型假设](MODEL_ASSUMPTIONS.zh-CN.md)。

## 3. 运行 Scenario v2 输入

新实验使用 Scenario v2，并要求显式 `data` 选择。机器契约为 [scenario-v2.schema.json](../FlightDynamics/Home/Scenarios/schema/scenario-v2.schema.json)。Scenario v1 已冻结，仍作为 `legacy-defaults-v1` 兼容输入接受。`examples/scenarios/toulouse-orly.json` 是 v1 兼容示例，不是新场景模板。

准备 v2 文件后运行：

```bash
python -m json.tool /path/to/scenario-v2.json >/dev/null
aircraft-trajectory --scenario /path/to/scenario-v2.json --output-dir ./results
```

`data.domains` 下的完整 dataset key、merge policy 和 overlay 规则由 schema、`Home.Data` catalog 和 registry 定义。版本标识应从这些机器可读来源获取。

## 4. 直接运行 CLI

```bash
aircraft-trajectory \
  'ADEP/LFBO/32R-LMG-RTN-TSU-ADES/LFPO/02' \
  --aircraft A320 --flight-level 310 --cruise-mach 0.78 \
  --mass-kg 62000 --physics-mode legacy \
  --export json --export csv --export geojson \
  --output-dir ./results
```

`--export` 可重复指定。权威格式列表以 `aircraft-trajectory --help` 为准。`--run-id` 和 `--database` 用于稳定运行标识和 SQLite 记录。输出、数据库、场景和工件可能包含敏感输入。

默认 `legacy` 模式是既有完整航段路径。`--physics-mode corrected` 选择独立 corrected 路径。corrected clean Mach cruise 已有合成 golden、公式、事件、闭合与收敛证据；corrected 完整阶段仍属实验能力，不得赋予相同证据状态。

Legacy 与 hybrid 大气必须保持固定标准 ISA（`ΔISA = 0`、海平面气压 `101325 Pa`、剖面 `standard_isa` 或 `bada_isa_deviation`）。下降、失速包线与气压基准失败均为 fail closed；能量份额选择、协调转弯失速载荷、地面距离原子重试、诊断字段与常见错误信息见 [BADA 模型假设](MODEL_ASSUMPTIONS.zh-CN.md)。

## 5. 运行本地 Web 流程

后端仅接受 `127.0.0.1` 或 `localhost`。启动时生成 session token，并通过 URL fragment 传递给当前标签页。

```bash
aircraft-trajectory-web --host 127.0.0.1 --port 8000
```

前端开发使用另一终端：

```bash
cd web
npm ci
npm run dev
```

浏览器流程包括载具与平台选择、数据预检、提交仿真、轮询状态、查看结果和下载工件。OpenAPI 文档位于 `http://127.0.0.1:8000/api/v1/docs`。

- `/api/v1`：面向产品流程，负责 catalog、route、simulation、history、batch、artifact 和 `POST /api/v1/comparisons`。
- `/api/v2`：面向研究工作台，负责数据选择、能力 card、平台、manifest、V&V、SixDOF full state 和 canonical download。

除 `GET/HEAD /api/v1/health` 和 `/api/v1/config` 外，API 请求需要当前进程 token。该 token 不是公网认证机制。

## 6. 高级流程

### 导出格式

JSON、CSV、GeoJSON、KML 和 XLSX 是核心导出格式。Parquet 需要可选依赖：

```bash
python -m pip install -e ".[parquet]"
aircraft-trajectory --help
```

### 天气输入

`Home.Environment.weather` 读取并规范化 NetCDF 和 GRIB 数据。GRIB 还需要系统 ecCodes 库。

```bash
python -m pip install -e ".[weather]"
python -c "from Home.Environment.weather import NetCDFWeatherSource; print(NetCDFWeatherSource.__name__)"
```

天气文件与缓存应保存在仓库外，并记录来源、单位和散列。

### 校准与不确定性

`Home.Experiments.calibration` 提供轻量、与模拟器无关的训练/验证拟合。`Home.Experiments.uncertainty` 提供采样与敏感度工具。更严格的 UAS 校准契约见 [UAS 校准](UAS_CALIBRATION.zh-CN.md)。

### Crazyflie 可信重放

Crazyflie 2.1 是实验算法发布。静态 SHA-256 仅记录完整性；发布报告必须重放实际 base、overlay 和 evaluator 配置。

```bash
python scripts/generate_crazyflie_vv_report.py \
  --base ./FlightDynamics/Home/UAS/Platforms/data/crazyflie_2_1_public_v1 \
  --overlay ./results/calibration-overlay.json \
  --numerical-artifact ./results/crazyflie-numerical.json \
  --output ./results/crazyflie-vv-report.json
```

也支持 `--replay ./results/replay.json`。当前参数以脚本 `--help` 输出为准。没有直接、独立的发布 holdout 时，观测（observational）、现实精度和总体证据保持 `insufficient`。

## 7. 验证文档与发行边界

```bash
python scripts/check_tutorial.py
python -m build
python scripts/check_distribution.py dist/*.whl dist/*.tar.gz
```

BADA 数据、天气缓存、SQLite 数据库、本地场景、用户数据湖和含 token 的 URL 不得进入发行包或公开仓库。

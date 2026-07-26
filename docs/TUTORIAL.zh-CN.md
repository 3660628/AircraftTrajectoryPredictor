# AircraftTrajectoryPredictor 中文教程

> 用途：按顺序完成一次可复现的本地研究流程。适用对象：首次运行 CLI、Web 或 Scenario 的使用者。

项目不是认证导航、签派、空管或飞控系统。先确认数据许可，再解释结果。

## 1. 安装

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev,web]"
aircraft-trajectory --help
aircraft-trajectory-web --help
```

天气、Parquet 和地形分别使用 `.[weather]`、`.[parquet]`、`.[terrain]`。

## 2. 配置民航 BADA

BADA 不随源码或发行包提供。取得许可后，把兼容的 `SYNONYM.NEW`、OPF，以及 corrected 所需 APF 放入本地目录：

```bash
export AIRCRAFT_TRAJECTORY_BADA_DIR="$HOME/private/bada"
aircraft-trajectory --version
```

两个环境变量用途不同：

- `AIRCRAFT_TRAJECTORY_BADA_DIR`：CLI、Web 和常规仿真的运行时 BADA 目录；等价入口是 CLI `--bada-dir`。
- `ATP_BADA_DIR`：仅供 `scripts/manage_scientific_baselines.py` 的本地许可 A320 基线命令使用，不是通用运行时配置。

不要提交或打包 BADA 文件。模型边界见 [MODEL_ASSUMPTIONS.md](MODEL_ASSUMPTIONS.md)。

## 3. 使用 Scenario v2

新实验使用 Scenario v2。它要求显式 `data` 选择；机器契约以 [scenario-v2.schema.json](../FlightDynamics/Home/Scenarios/schema/scenario-v2.schema.json) 为准。Scenario v1 已冻结，仍可作为 `legacy-defaults-v1` 兼容输入。仓库中的 `examples/scenarios/toulouse-orly.json` 就是 v1 兼容示例，不应作为新场景模板。

准备 v2 文件后运行：

```bash
python -m json.tool /path/to/scenario-v2.json >/dev/null
aircraft-trajectory --scenario /path/to/scenario-v2.json --output-dir ./results
```

`data.domains` 中的完整 dataset key、merge policy 和 overlay 规则由 schema、`Home.Data` catalog 与 registry 决定；不要从 Markdown 复制易漂移的版本号。

## 4. 直接运行 CLI

```bash
aircraft-trajectory \
  'ADEP/LFBO/32R-LMG-RTN-TSU-ADES/LFPO/02' \
  --aircraft A320 --flight-level 310 --cruise-mach 0.78 \
  --mass-kg 62000 --physics-mode legacy \
  --export json --export csv --export geojson \
  --output-dir ./results
```

可重复使用 `--export`。支持格式以 `aircraft-trajectory --help` 为准。`--run-id` 与 `--database` 用于稳定运行标识和 SQLite 记录；输出、数据库、场景和工件可能包含敏感输入。

## 5. 完成本地 Web 端到端流程

后端只绑定 `127.0.0.1` 或 `localhost`。启动时生成 session token，并通过 URL fragment 交给当前标签页：

```bash
aircraft-trajectory-web --host 127.0.0.1 --port 8000
```

若开发前端，另开终端：

```bash
cd web
npm ci
npm run dev
```

浏览器流程：选择载具与平台、完成数据预检、提交仿真、等待状态、查看结果并下载工件。API 文档位于 `http://127.0.0.1:8000/api/v1/docs`。

- `/api/v1`：面向产品工作流，负责目录、航路、仿真、历史、批量、工件和 `POST /api/v1/comparisons`。
- `/api/v2`：面向研究工作台，负责数据选择、能力卡、平台、manifest、V&V、SixDOF full-state 与 canonical 下载。

除 `GET/HEAD /api/v1/health` 和 `/api/v1/config` 外，API 请求需要当前进程 token。该机制不是公网认证。

## 6. 高级流程入口

### 导出

JSON、CSV、GeoJSON、KML、XLSX 是核心导出；Parquet 需安装：

```bash
python -m pip install -e ".[parquet]"
aircraft-trajectory --help
```

### 天气

`Home.Environment.weather` 读取并规范化 NetCDF/GRIB。GRIB 还需要系统级 ecCodes：

```bash
python -m pip install -e ".[weather]"
python -c "from Home.Environment.weather import NetCDFWeatherSource; print(NetCDFWeatherSource.__name__)"
```

天气文件与缓存应保存在仓库外，并记录来源、单位和散列。

### 通用校准与不确定性

`Home.Experiments.calibration` 是轻量、模拟器无关的训练/验证拟合工具；`Home.Experiments.uncertainty` 提供采样与敏感度工具。严格 UAS 校准使用另一套契约，见 [UAS_CALIBRATION.md](UAS_CALIBRATION.md)。

### Crazyflie trusted replay

Crazyflie 是 experimental algorithm release。静态 SHA-256 只能证明完整性；发布报告必须从实际 base、overlay 和 evaluator 配置重放：

```bash
python scripts/generate_crazyflie_vv_report.py \
  --base ./FlightDynamics/Home/UAS/Platforms/data/crazyflie_2_1_public_v1 \
  --overlay ./results/calibration-overlay.json \
  --numerical-artifact ./results/crazyflie-numerical.json \
  --output ./results/crazyflie-vv-report.json
```

也可使用 `--replay ./results/replay.json`。参数以脚本 `--help` 为准。没有直接、独立的 release holdout 时，observational、reality accuracy 和 overall 保持 `insufficient`。

## 7. 验证与发布边界

```bash
python scripts/check_tutorial.py
python -m build
python scripts/check_distribution.py dist/*.whl dist/*.tar.gz
```

不要把 BADA、天气缓存、SQLite、本地场景、用户数据湖或带 token 的 URL 放入发行包或公开仓库。

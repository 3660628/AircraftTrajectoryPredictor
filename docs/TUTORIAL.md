[English](#english) | [简体中文](#简体中文)

<a id="english"></a>

# AircraftTrajectoryPredictor Tutorial

This tutorial describes a reproducible local research workflow. The project is not a certified navigation, dispatch, air-traffic-control, or flight-control system. Data licensing must be established before results are interpreted.

## 1. Install the project

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev,web]"
aircraft-trajectory --help
aircraft-trajectory-web --help
```

Weather, Parquet, and terrain support use the `.[weather]`, `.[parquet]`, and `.[terrain]` extras, respectively.

## 2. Configure civil BADA data

BADA is not included in source or distribution artifacts. After obtaining the required license, place compatible `SYNONYM.NEW` and OPF files, plus APF files required by corrected mode, in a local directory.

```bash
export AIRCRAFT_TRAJECTORY_BADA_DIR="$HOME/private/bada"
aircraft-trajectory --version
```

The two BADA environment variables have separate scopes:

- `AIRCRAFT_TRAJECTORY_BADA_DIR`: runtime directory for the CLI, Web application, and normal simulations; equivalent to the `--bada-dir` CLI option.
- `ATP_BADA_DIR`: used only by the locally licensed A320 baseline commands in `scripts/manage_scientific_baselines.py`; it is not a general runtime setting.

BADA files must not be committed or packaged. See [BADA model assumptions](MODEL_ASSUMPTIONS.md).

## 3. Run a Scenario v2 input

New experiments use Scenario v2, which requires an explicit `data` selection. The machine contract is [scenario-v2.schema.json](../FlightDynamics/Home/Scenarios/schema/scenario-v2.schema.json). Scenario v1 is frozen and remains accepted as a `legacy-defaults-v1` compatibility input. `examples/scenarios/toulouse-orly.json` is a v1 compatibility example, not a template for new scenarios.

After preparing a v2 file:

```bash
python -m json.tool /path/to/scenario-v2.json >/dev/null
aircraft-trajectory --scenario /path/to/scenario-v2.json --output-dir ./results
```

Complete dataset keys, merge policies, and overlay rules under `data.domains` are defined by the schema, the `Home.Data` catalog, and registries. Version identifiers should be read from those machine-readable sources.

## 4. Run the CLI directly

```bash
aircraft-trajectory \
  'ADEP/LFBO/32R-LMG-RTN-TSU-ADES/LFPO/02' \
  --aircraft A320 --flight-level 310 --cruise-mach 0.78 \
  --mass-kg 62000 --physics-mode legacy \
  --export json --export csv --export geojson \
  --output-dir ./results
```

`--export` may be repeated. The authoritative format list is available from `aircraft-trajectory --help`. `--run-id` and `--database` provide stable run identifiers and SQLite recording. Outputs, databases, scenarios, and artifacts may contain sensitive inputs.

The default `legacy` mode is the established full-segment path. `--physics-mode corrected` selects the independent corrected path. Corrected clean Mach cruise has synthetic reference-case, formula, event, closure, and convergence evidence. Corrected all-phase execution remains experimental and must not be assigned the same evidence status.

## 5. Run the local Web workflow

The backend accepts only `127.0.0.1` or `localhost`. At startup it generates a session credential and passes it to the current tab in the URL fragment.

For real API integration, install and build the frontend before starting the same-origin backend service:

```bash
npm --prefix web ci
npm --prefix web run build
aircraft-trajectory-web --host 127.0.0.1 --port 8000
```

`npm --prefix web run dev` is only for isolated UI or mock development. Vite has no API proxy, and the backend has no cross-origin development policy, so the Vite origin does not support real API integration.

The browser workflow covers vehicle and platform selection, data preflight, simulation submission, status polling, result inspection, and artifact download. Swagger UI and the OpenAPI JSON are session-token protected; access them through the launched application using the session mechanism documented in the [Web README](../web/README.md#session-and-api-boundaries), rather than assuming a bare endpoint URL is usable.

- `/api/v1`: product workflow for catalogs, routes, simulations, history, batches, artifacts, and `POST /api/v1/comparisons`.
- `/api/v2`: research workbench for data selection, capability cards, platforms, manifests, V&V, 6-DoF full state, and canonical downloads.

API requests require the current process credential except for `GET/HEAD /api/v1/health` and `/api/v1/config`. This token is not public-network authentication.

## 6. Advanced workflows

### Export formats

JSON, CSV, GeoJSON, KML, and XLSX are core exports. Parquet requires the optional dependency:

```bash
python -m pip install -e ".[parquet]"
aircraft-trajectory --help
```

### Weather inputs

`Home.Environment.weather` reads and normalizes NetCDF and GRIB data. GRIB also requires the system ecCodes library.

```bash
python -m pip install -e ".[weather]"
python -c "from Home.Environment.weather import NetCDFWeatherSource; print(NetCDFWeatherSource.__name__)"
```

Weather files and caches should remain outside the repository with source, units, and hashes recorded.

### Calibration and uncertainty

`Home.Experiments.calibration` provides lightweight simulator-independent training/validation fitting. `Home.Experiments.uncertainty` provides sampling and sensitivity tools. The stricter UAS calibration contract is documented in [UAS calibration](UAS_CALIBRATION.md).

### Crazyflie trusted replay

Crazyflie 2.1 is an experimental algorithm release. A static SHA-256 records integrity only; a release report must replay the actual base, overlay, and evaluator configuration.

```bash
python scripts/generate_crazyflie_vv_report.py \
  --base ./FlightDynamics/Home/UAS/Platforms/data/crazyflie_2_1_public_v1 \
  --overlay ./results/calibration-overlay.json \
  --numerical-artifact ./results/crazyflie-numerical.json \
  --output ./results/crazyflie-vv-report.json
```

`--replay ./results/replay.json` is also supported. Consult the script's `--help` output for current parameters. Without a direct, independent release holdout, observational, reality-accuracy, and overall evidence remain `insufficient`.

## 7. Verify documentation and distribution boundaries

```bash
python scripts/check_tutorial.py
python -m build
python scripts/check_distribution.py dist/*.whl dist/*.tar.gz
```

BADA data, weather caches, SQLite databases, local scenarios, user data lakes, and URLs containing tokens must not be included in distributions or public repositories.

---

<a id="简体中文"></a>

# AircraftTrajectoryPredictor 教程

本教程说明可复现的本地研究流程。本项目不是认证导航、签派、空管或飞控系统。解释结果前必须确认数据许可。

## 1. 安装项目

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev,web]"
aircraft-trajectory --help
aircraft-trajectory-web --help
```

天气、Parquet 和地形支持分别由 `.[weather]`、`.[parquet]` 和 `.[terrain]` 可选依赖组提供。

## 2. 配置民航 BADA 数据

源码和发行工件均不包含 BADA。取得所需许可后，将兼容的 `SYNONYM.NEW` 和 OPF 文件，以及 corrected 模式所需的 APF 文件放入本地目录。

```bash
export AIRCRAFT_TRAJECTORY_BADA_DIR="$HOME/private/bada"
aircraft-trajectory --version
```

两个 BADA 环境变量的作用域不同：

- `AIRCRAFT_TRAJECTORY_BADA_DIR`：CLI、Web 应用和常规仿真的运行时目录；等价于 CLI `--bada-dir` 选项。
- `ATP_BADA_DIR`：仅用于 `scripts/manage_scientific_baselines.py` 中依赖本地许可数据的 A320 基线命令；不是通用运行时设置。

BADA 文件不得提交或打包。模型边界见 [BADA 模型假设](MODEL_ASSUMPTIONS.md#简体中文)。

## 3. 运行 Scenario v2 输入

新实验使用场景格式 v2，并要求显式选择 `data`。机器契约为 [scenario-v2.schema.json](../FlightDynamics/Home/Scenarios/schema/scenario-v2.schema.json)。Scenario v1 已冻结，仍作为 `legacy-defaults-v1` 兼容输入接受。`examples/scenarios/toulouse-orly.json` 是 v1 兼容示例，不是新场景模板。

准备 v2 文件后运行：

```bash
python -m json.tool /path/to/scenario-v2.json >/dev/null
aircraft-trajectory --scenario /path/to/scenario-v2.json --output-dir ./results
```

`data.domains` 下的数据集键、合并策略和覆盖层规则由数据规范、`Home.Data` 目录及来源登记定义。版本标识应从这些机器可读来源获取。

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

默认 `legacy` 模式是既有完整航段路径。`--physics-mode corrected` 选择独立 corrected 路径。`corrected` 洁净构型高空马赫数巡航已有合成参考算例、公式、事件、闭合与收敛证据；`corrected` 全阶段运行仍属实验能力，不得赋予相同证据状态。

## 5. 运行本地 Web 流程

后端仅接受 `127.0.0.1` 或 `localhost`。启动时生成会话令牌，并通过 URL 片段传递给当前标签页。

真实 API 联调必须先安装并构建前端，再启动同源后端服务：

```bash
npm --prefix web ci
npm --prefix web run build
aircraft-trajectory-web --host 127.0.0.1 --port 8000
```

`npm --prefix web run dev` 只用于独立 UI 或 mock 开发。Vite 未配置 API 代理，后端也没有跨源开发策略，因此 Vite origin 不支持真实 API 联调。

浏览器流程包括载具与平台选择、数据预检、提交仿真、轮询状态、查看结果和下载工件。Swagger UI 与 OpenAPI JSON 均受 session token 保护；应通过已启动应用并按 [Web README](../web/README.md#会话与-api-边界)说明的会话机制访问，不能假定裸端点 URL 必然可用。

- `/api/v1`：面向产品流程，提供目录、航路、仿真、历史记录、批处理、工件及 `POST /api/v1/comparisons`。
- `/api/v2`：面向研究工作台，提供数据选择、能力卡、平台、运行清单、验证与确认（V&V）、六自由度完整状态和规范化下载。

除 `GET/HEAD /api/v1/health` 和 `/api/v1/config` 外，API 请求需要当前进程令牌。该令牌不是公网认证机制。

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

`Home.Experiments.calibration` 提供轻量、与模拟器无关的训练/验证拟合。`Home.Experiments.uncertainty` 提供采样与敏感度工具。更严格的 UAS 校准契约见 [UAS 校准](UAS_CALIBRATION.md#简体中文)。

### Crazyflie 可信重放

Crazyflie 2.1 是实验算法发布。静态 SHA-256 仅记录完整性；发布报告必须重放实际基础参数、覆盖层和评估器配置。

```bash
python scripts/generate_crazyflie_vv_report.py \
  --base ./FlightDynamics/Home/UAS/Platforms/data/crazyflie_2_1_public_v1 \
  --overlay ./results/calibration-overlay.json \
  --numerical-artifact ./results/crazyflie-numerical.json \
  --output ./results/crazyflie-vv-report.json
```

也支持 `--replay ./results/replay.json`。当前参数以脚本 `--help` 输出为准。没有直接且独立的发布留出集时，观测（`observational`）、现实精度和总体证据保持 `insufficient`。

## 7. 验证文档与发行边界

```bash
python scripts/check_tutorial.py
python -m build
python scripts/check_distribution.py dist/*.whl dist/*.tar.gz
```

BADA 数据、天气缓存、SQLite 数据库、本地场景、用户数据湖和含令牌的 URL 不得进入发行包或公开仓库。

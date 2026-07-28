[English](#english) | [简体中文](#简体中文)

<a id="english"></a>

# AircraftTrajectoryPredictor

AircraftTrajectoryPredictor is Alpha-stage research software for developing trajectory models, teaching, and validating software. Civil BADA and UAS simulations remain separate:

- **Civil BADA**: point-mass trajectories based on EUROCONTROL BADA data obtained and licensed by the operator. The legacy kernel is the default; the corrected kernel is experimental outside its established clean-Mach-cruise evidence scope.
- **UAS**: point-mass and fixed-wing/multirotor 6-DoF research models, platform parameter packages, calibration workflows, and observational-evidence tooling.

Choose the path that fits the research question:

- Use **UAS** for bundled, BADA-independent point-mass or 6-DoF research baselines.
- Use **civil `legacy` BADA** for the established full-segment compatibility path with locally licensed BADA data.
- Use **civil `corrected` BADA** for the independent physics path, while keeping claims within its narrower evidence boundary.

This project is not a certified flight-management, dispatch, air-traffic-control, navigation, or flight-control system. Interfaces, schemas, and results may change during the Alpha stage.

## Capability and evidence status

| Capability | Implementation status | Runtime requirement | Evidence boundary |
|---|---|---|---|
| Civil legacy BADA | Main full-segment path | Locally licensed BADA data | Project regression and optional cross-reference evidence; no general claim of real-world accuracy |
| Civil corrected clean Mach cruise | Independent OPF/APF kernel | Compatible jet OPF/APF data | Synthetic reference-case, formula, event, closure, and convergence evidence |
| Civil corrected all phases | Experimental | Compatible jet OPF/APF data | Project invariants and step-size checks; not equivalent to the clean-Mach-cruise evidence scope |
| UAS point-mass | Implemented | Bundled platforms | Deterministic project regression; insufficient evidence of real-world accuracy |
| UAS 6-DoF research baselines | Implemented | Bundled synthetic fixed-wing and quadrotor platforms | Formula, numerical, and regression evidence; not real aircraft models |
| Crazyflie 2.1 | Experimental algorithm release | Explicit base parameters and calibration overrides | Numerical release depends on verified replay; observational, real-world-accuracy, and overall evidence remain insufficient |

Evidence terminology and gates are defined in [Validation and regression](docs/VALIDATION.md).

## Installation

Python 3.12 or later is required. Install only the dependency groups needed for the selected path:

- `python -m pip install -e .` — core civil CLI and bundled UAS Python APIs.
- `python -m pip install -e ".[dev]"` — tests, linting, build tools, and research baseline commands.
- `python -m pip install -e ".[web]"` — local Web application.
- `.[weather]`, `.[parquet]`, and `.[terrain]` — optional data-format and environment support.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
aircraft-trajectory --help
```

## UAS quick start without private BADA data

The bundled point-mass baseline runs the UAS path without private BADA files. `generate` runs the scenario and writes the requested output; `verify` independently checks the committed deterministic baselines and does not verify that separate output file.

```bash
python scripts/manage_scientific_baselines.py generate uas-point-mass-v1 --output ./results/uas-point-mass-v1.json
python scripts/manage_scientific_baselines.py verify
```

These operations establish project regression only; it does not establish real-world accuracy. Platform selection, 6-DoF models, and evidence boundaries are documented in [UAS platforms](docs/UAS_PLATFORMS.md) and [UAS 6-DoF](docs/UAS_SIX_DOF.md).

## Civil CLI

BADA data is not distributed with this repository. After obtaining the required license and preparing a local data directory:

```bash
export AIRCRAFT_TRAJECTORY_BADA_DIR="$HOME/private/bada"
aircraft-trajectory \
  'ADEP/LFBO/32R-LMG-RTN-TSU-ADES/LFPO/02' \
  --aircraft A320 --flight-level 310 --cruise-mach 0.78 \
  --mass-kg 62000 --output-dir ./results
```

When no route is supplied, the CLI uses the Toulouse–Paris Orly example. See the [tutorial](docs/TUTORIAL.md) for Scenario v2, explicit physics-mode selection, exports, and local Web operation.

## Local Web application

```bash
python -m pip install -e ".[web]"
npm --prefix web ci
npm --prefix web run build
aircraft-trajectory-web --host 127.0.0.1
```

The launcher binds only to a loopback address and uses an in-process session credential. It does not provide public-network authentication, TLS, or multi-tenant isolation. Frontend development is documented in the [Web README](web/README.md).

## Data and licensing

- EUROCONTROL licenses BADA separately. Wheels, source distributions, and Git history must not contain OPF, APF, PTD, PTF, or `SYNONYM.NEW` files.
- Sources and licenses for bundled navigation data are recorded in [Environment data licensing](FlightDynamics/Home/Environment/DATA_LICENSE.md). The data is not certified aeronautical information.
- The civil BADA external data lake and the UAS public-evidence data lake are isolated. Missing or unknown license terms do not grant permission to download, use, or redistribute data.
- Machine-readable data specifications, source registers, run records, and evidence records are authoritative for versions, parameters, provenance, and evidence status. Markdown documents explain how to use them.

See [External data](docs/EXTERNAL_DATA.md) and [`THIRD_PARTY_NOTICES`](THIRD_PARTY_NOTICES).

## Repository structure

- `FlightDynamics/Home/`: simulation, model, API, data-contract, and validation packages.
- `docs/`: scientific assumptions, tutorials, evidence boundaries, and data governance.
- `examples/`: compatibility scenarios and example inputs; new experiments should use Scenario v2.
- `scripts/`: data management, scientific baselines, claim checks, and distribution checks.
- `tests/`: unit, integration, scientific-regression, and optional local-data tests.
- `web/`: local browser client and frontend toolchain.

## Documentation

Start at the [documentation index](docs/index.md). The principal guides are the [tutorial](docs/TUTORIAL.md), [model assumptions](docs/MODEL_ASSUMPTIONS.md), [validation contract](docs/VALIDATION.md), [civil observation validation](docs/CIVIL_OBSERVATION_VALIDATION.md), [external-data policy](docs/EXTERNAL_DATA.md), and [observation-data contract](docs/observation-data.md).

## Validation layers

- Quick smoke: `aircraft-trajectory --help` and `python scripts/check_tutorial.py`.
- CI-equivalent public core (after `python -m pip install -e . pytest jsonschema`):

```bash
python -m pytest --ignore=tests/api --ignore=tests/test_adsbiq_reconstruction.py --ignore=tests/test_civil_flight_segments.py -m "not api and not parquet and not local_raw and not local_bada and not licensed_data and not external_oracle and not slow and not nightly"
```

- Synthetic scientific gate: verify committed baselines and run the formula, invariant, convergence, golden, and trusted synthetic replay layers described in [Validation and regression](docs/VALIDATION.md).
- Web: `npm --prefix web ci && npm --prefix web run build && npm --prefix web run lint && npm --prefix web test`, plus `python -m pytest tests/api` with the Web extras installed.
- Licensed and observational layers are optional local/nightly evidence. Their absence remains visible as insufficient evidence; see [Validation and regression](docs/VALIDATION.md).

## Release process

Releases run only for `v*` tags or explicit manual dispatch. The tag must exactly equal `v` plus the version in `pyproject.toml`. Manual runs default to dry-run; publishing additionally requires approval from the protected `pypi` GitHub environment and PyPI trusted-publisher configuration. The workflow builds the wheel and source distribution once, verifies locked dependencies and packaged Web reproducibility/E2E, scans distribution contents, records SHA-256 and a CycloneDX SBOM, attests the verified subjects, and publishes that same downloaded artifact bundle.

## Safety limitation

The software and its outputs must not be used for real-time navigation, conflict detection, flight control, operational dispatch, airworthiness certification, or other safety-critical decisions. Successful execution, project regression, BADA consistency, or agreement with an external model does not establish real-world accuracy.

---

<a id="简体中文"></a>

# AircraftTrajectoryPredictor

AircraftTrajectoryPredictor 是用于轨迹模型开发、教学和软件验证的 Alpha 阶段研究软件。民航 BADA 与 UAS 仿真相互隔离：

- **民航 BADA**：基于运行者合法取得并获许可的 EUROCONTROL BADA 数据计算质点轨迹。legacy 内核为默认模式；corrected 内核在已建立证据的 clean Mach cruise 范围之外仍属实验能力。
- **UAS**：提供 point-mass 与固定翼/多旋翼六自由度研究模型、平台参数包、校准流程和观测证据工具。

请根据研究问题选择路径：

- 研究内置、不依赖 BADA 的 point-mass 或 6-DoF 基线时，选择 **UAS**。
- 使用本地合法 BADA 数据运行既有完整航段兼容路径时，选择**民航 `legacy` BADA**。
- 研究独立物理路径时，选择**民航 `corrected` BADA**，并将结论限制在其较窄的证据边界内。

本项目不是经认证的飞行管理、签派、空管、导航或飞控系统。Alpha 阶段的接口、数据结构和结果可能变化。

## 能力与证据状态

| 能力 | 实现状态 | 运行条件 | 证据边界 |
|---|---|---|---|
| 民航 `legacy` BADA | 完整航段主路径 | 本地合法 BADA 数据 | 项目回归与可选交叉参考证据；不构成一般现实精度声明 |
| 民航 `corrected` 洁净构型高空马赫数巡航 | 独立 OPF/APF 内核 | 兼容喷气机 OPF/APF 数据 | 合成参考算例、公式、事件、闭合与收敛证据 |
| 民航 `corrected` 全阶段 | 实验能力 | 兼容喷气机 OPF/APF 数据 | 项目不变量与步长检查；证据范围不等同于洁净构型高空马赫数巡航 |
| UAS 质点模型 | 已实现 | 内置平台 | 确定性项目回归；现实精度证据不足 |
| UAS 六自由度研究基线 | 已实现 | 内置合成固定翼与四旋翼平台 | 公式、数值与回归证据；不代表真实机型 |
| Crazyflie 2.1 | 实验算法发布 | 显式基础参数与校准覆盖层 | 数值发布依赖可信重放；观测、现实精度与总体证据仍不足 |

证据术语与门禁见[验证与回归](docs/VALIDATION.md#简体中文)。

## 安装

需要 Python 3.12 或更高版本。只安装所选路径需要的依赖组：

- `python -m pip install -e .`：民航核心 CLI 与内置 UAS Python API。
- `python -m pip install -e ".[dev]"`：测试、lint、构建工具和研究基线命令。
- `python -m pip install -e ".[web]"`：本地 Web 应用。
- `.[weather]`、`.[parquet]` 与 `.[terrain]`：可选数据格式和环境支持。

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
aircraft-trajectory --help
```

## 无私有 BADA 数据的 UAS 快速入口

内置质点模型基线无需私有 BADA 文件即可运行 UAS 路径。`generate` 会运行场景并写入指定输出；`verify` 独立校验仓库已提交的确定性基线，并不校验前一命令另行写出的文件。

```bash
python scripts/manage_scientific_baselines.py generate uas-point-mass-v1 --output ./results/uas-point-mass-v1.json
python scripts/manage_scientific_baselines.py verify
```

这两项操作只建立项目回归，不证明现实准确性。平台选择、6-DoF 模型和证据边界见 [UAS 平台](docs/UAS_PLATFORMS.md#简体中文)与 [UAS 6-DoF](docs/UAS_SIX_DOF.md#简体中文)。

## 民航 CLI

本仓库不分发 BADA 数据。取得所需许可并准备本地数据目录后运行：

```bash
export AIRCRAFT_TRAJECTORY_BADA_DIR="$HOME/private/bada"
aircraft-trajectory \
  'ADEP/LFBO/32R-LMG-RTN-TSU-ADES/LFPO/02' \
  --aircraft A320 --flight-level 310 --cruise-mach 0.78 \
  --mass-kg 62000 --output-dir ./results
```

未提供航路时，CLI 使用 Toulouse–Paris Orly 示例。Scenario v2、物理模式显式选择、导出和本地 Web 流程见[教程](docs/TUTORIAL.md#简体中文)。

## 本地 Web 应用

```bash
python -m pip install -e ".[web]"
npm --prefix web ci
npm --prefix web run build
aircraft-trajectory-web --host 127.0.0.1
```

启动器仅绑定回环地址，并使用进程内会话令牌。它不提供公网认证、TLS 或多租户隔离。前端开发见 [Web README](web/README.md#简体中文)。

## 数据与许可

- BADA 由 EUROCONTROL 单独许可。wheel、源码发行包和 Git 历史不得包含 OPF、APF、PTD、PTF 或 `SYNONYM.NEW` 文件。
- 随包导航数据的来源与许可记录在[环境数据许可](FlightDynamics/Home/Environment/DATA_LICENSE.md#简体中文)中。这些数据不是认证航空资料。
- 民航 BADA 外部数据湖与 UAS 公开证据数据湖相互隔离。许可条款缺失或未知不代表允许下载、使用或再分发。
- 版本、参数、来源和证据状态以机器可读数据规范、来源登记、运行清单和证据记录为准；Markdown 文档说明使用方法。

详见[外部数据](docs/EXTERNAL_DATA.md#简体中文)与 [`THIRD_PARTY_NOTICES`](THIRD_PARTY_NOTICES)。

## 仓库结构

- `FlightDynamics/Home/`：仿真、模型、API、数据契约与验证包。
- `docs/`：科学假设、教程、证据边界与数据治理。
- `examples/`：兼容场景与示例输入；新实验应使用 Scenario v2。
- `scripts/`：数据管理、科学基线、声明检查与发行检查。
- `tests/`：单元、集成、科学回归和可选本地数据测试。
- `web/`：本地浏览器客户端与前端工具链。

## 文档

从[文档索引](docs/index.md#简体中文)开始。主要指南包括[教程](docs/TUTORIAL.md#简体中文)、[模型假设](docs/MODEL_ASSUMPTIONS.md#简体中文)、[验证契约](docs/VALIDATION.md#简体中文)、[民航观测验证](docs/CIVIL_OBSERVATION_VALIDATION.md#简体中文)、[外部数据策略](docs/EXTERNAL_DATA.md#简体中文)与[观测数据契约](docs/observation-data.md#简体中文)。

## 验证层级

- 快速 smoke：`aircraft-trajectory --help` 与 `python scripts/check_tutorial.py`。
- 与 CI 等价的公开核心层（先运行 `python -m pip install -e . pytest jsonschema`）：

```bash
python -m pytest --ignore=tests/api --ignore=tests/test_adsbiq_reconstruction.py --ignore=tests/test_civil_flight_segments.py -m "not api and not parquet and not local_raw and not local_bada and not licensed_data and not external_oracle and not slow and not nightly"
```

- 合成科学门禁：校验已提交基线，并运行[验证与回归](docs/VALIDATION.md#简体中文)所列的公式、不变量、收敛、golden 与可信合成重放层。
- Web：安装 Web extras 后运行 `npm --prefix web ci && npm --prefix web run build && npm --prefix web run lint && npm --prefix web test`，以及 `python -m pytest tests/api`。
- 许可数据与观测层属于可选的本地/夜间证据。缺失时必须保持“证据不足”；见[验证与回归](docs/VALIDATION.md#简体中文)。

## 发布流程

发布仅由 `v*` 标签或显式手动触发运行。标签必须严格等于 `v` 加 `pyproject.toml` 中的版本。手动运行默认仅验证、不发布；实际发布还必须通过受保护的 GitHub `pypi` environment 审批，并在 PyPI 配置 trusted publisher。工作流只构建一次 wheel 与源码包，验证锁定依赖、打包 Web 静态资源可复现性和真实 E2E，扫描发行内容，生成 SHA-256 与 CycloneDX SBOM，为已验证对象生成证明，最后发布同一份下载后的工件包。

## 安全限制

本软件及其输出不得用于实时导航、冲突探测、飞行控制、运行签派、适航认证或其他安全关键决策。成功执行、项目回归、BADA 一致或外部模型一致均不构成现实精度证据。

# AircraftTrajectoryPredictor

AircraftTrajectoryPredictor 是一个基于 EUROCONTROL BADA 性能数据的喷气式飞机轨迹预测项目，可生成 Google Earth KML、垂直剖面和地面航迹 XLSX 文件。当前代码已迁移到 Python 3，并以 Python 3.12–3.14 为支持范围；核心示例已在 Python 3.14 下完成端到端验证。

## 数据与许可边界

- `RunWays.csv` 与 `WayPoints.csv` 来源于 [OurAirports](https://ourairports.com/data/)，以公共领域数据发布；`Airports.csv` 是历史 OpenFlights 数据，适用 ODbL。详细来源与限制见 `FlightDynamics/Home/Environment/DATA_LICENSE.md`。
- BADA（Base of Aircraft Data）由 EUROCONTROL 提供。发布的 wheel/sdist 明确排除 `*.OPF`、`*.APF`、`*.PTD`、`*.PTF` 与 `SYNONYM.NEW`；使用者必须自行取得相应使用权，并在本地按既有目录约定部署。BADA 不受本项目 GPL 许可覆盖，详见 [模型假设与数据边界](docs/MODEL_ASSUMPTIONS.md) 和 `THIRD_PARTY_NOTICES`。
- `FlightDynamics/Home/Bada381DataFiles/ExternalDataLake/` 是本地、git-ignored 的研究数据湖，不随 Git、wheel 或 sdist 分发。其来源、角色、去重规则和验证方法见 [外部数据与统一 BADA 注册器](docs/EXTERNAL_DATA.md)。无许可证或受限 BADA 数据不得推定为可再分发。
- 项目源代码按 GPL-3.0-or-later 声明；第三方数据和内嵌第三方组件各自适用其原有许可。

## 安装

需要 Python 3.12 或更新版本（已配置测试 3.12、3.13 和 3.14）：

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
```

运行依赖为 NumPy、XlsxWriter 和迁移兼容层 `six`；开发工具为 pytest 和 Ruff。

## 运行

安装后可在任意工作目录使用控制台命令：

```bash
aircraft-trajectory   'ADEP/LFBO/32R-LMG-RTN-TSU-ADES/LFPO/02'   --aircraft A320   --flight-level 310   --cruise-mach 0.78   --mass-kg 62000   --output-dir ./results
```

也可从仓库根目录运行模块入口：

```bash
PYTHONPATH=FlightDynamics python -m Home.cli --help
PYTHONPATH=FlightDynamics python -m Home.cli --output-dir ./results
```

若已执行可编辑安装，则不需要设置 `PYTHONPATH`：

```bash
python -m Home.cli --output-dir ./results
```

未指定飞行计划时，CLI 使用 Toulouse–Paris Orly 示例。默认输出目录为用户主目录下的 `AircraftTrajectoryPredictorResults`，不会写入安装包目录；`--output-dir` 会覆盖默认位置，目录不存在时自动创建。

飞行计划格式示例：

```text
ADEP/LFST/23-POGOL-DANAR-RESPO-DIJON-PIBAT-MOULINS-KUKOR-LARON-GUERE-BEBIX-LIMOGES-ADES/LFBD/11
```

其中 `ADEP`/`ADES` 分别表示起飞机场和目的机场，机场代码后的值为跑道。

## 测试与检查

```bash
python -m compileall -q FlightDynamics/Home
python -m pytest
PYTHONPATH=FlightDynamics python -m pytest \
  tests/test_bada_data_registry.py \
  tests/test_external_data_catalog.py \
  tests/test_performance_reference.py \
  tests/test_pybada_reference.py \
  tests/test_validate_bada_data_registry.py \
  FlightDynamics/Home/Tests/test_bluesky_reference.py
ruff check FlightDynamics/Home/cli.py FlightDynamics/Home/OutputFiles scripts
python -m build
python scripts/check_distribution.py dist/*.whl dist/*.tar.gz
```

## 已知限制

当前只处理同时具有起飞和到达机场的航班；入境或出境单向场景尚未完整实现。起飞和到达机场均需在跑道数据库中存在对应跑道。项目源自较早的 Python 2 代码库；虽然核心示例已通过端到端验证，其他机型、极端输入和所有历史航路仍需进一步建立数值基线。航路中任何无法解析的航点都会导致明确错误，避免静默生成错误航迹。

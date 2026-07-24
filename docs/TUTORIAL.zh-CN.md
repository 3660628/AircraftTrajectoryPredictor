# AircraftTrajectoryPredictor 中文教程

本教程面向本地研究与复现实验。项目不是认证飞行管理、签派、空管或安全关键系统；结果必须由合格人员结合权威数据复核。

## 1. 安装与 BADA

使用 Python 3.12–3.14。天气和 Parquet 的二进制依赖在新 Python 版本发布初期可能尚无 wheel，因此建议在 Python 3.12 环境启用全部可选功能。

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev,web,weather,parquet]"
aircraft-trajectory --help
```

BADA 数据受 EUROCONTROL 单独许可约束，不随源码、wheel 或 sdist 发布。取得许可后，将 `SYNONYM.NEW` 与相应机型文件放在本地目录，并显式配置：

```bash
export AIRCRAFT_TRAJECTORY_BADA_DIR="$HOME/private/bada"
aircraft-trajectory --version
```

不要提交、打包或上传 BADA 文件。支持的目录布局与模型边界见 [MODEL_ASSUMPTIONS.md](MODEL_ASSUMPTIONS.md)。

## 2. 本地 Web

后端只允许绑定且只接受 Host 为 `127.0.0.1`、`localhost`（测试环境另支持 `testserver`），以阻断局域网暴露和 DNS rebinding。服务启动时生成一次性高熵 session token；默认打开的浏览器通过 URL fragment 接收 token，前端立即移除 fragment、仅保存在当前标签页的 `sessionStorage`，并通过请求头携带。不要复制带 fragment 的启动 URL、记录 token，或把 token 写入配置和构建产物：

```bash
python -m pip install -e ".[web]"
aircraft-trajectory-web --help
aircraft-trajectory-web --host 127.0.0.1 --port 8000
```

另开终端启动前端：

```bash
cd web
npm ci
npm run dev
```

生产构建使用 `npm run build`。健康与配置探测允许无 token 只读访问；历史、结果、工件、提交、取消和删除等敏感 API 均要求当前进程 token。Web API 文档位于 `http://127.0.0.1:8000/api/v1/docs`。

## 3. 导航数据与许可

内置机场、跑道和航点数据具有不同来源与许可：OurAirports 数据为公共领域，历史 OpenFlights 机场数据适用 ODbL。使用或再分发前阅读 `FlightDynamics/Home/Environment/DATA_LICENSE.md`，并保留署名、许可和数据库权利说明。不要把第三方导航数据的存在误认为适航性或时效性保证；运行前应使用权威 AIRAC 数据核验航路、跑道和限制空域。

## 4. 场景、批量与导出

仓库提供可分发示例 `examples/scenarios/toulouse-orly.json` 和 Scenario v1 schema。场景文件可指定航路、机型、飞行高度层、质量和导出格式：

```bash
python -m json.tool examples/scenarios/toulouse-orly.json >/dev/null
aircraft-trajectory --scenario examples/scenarios/toulouse-orly.json --output-dir ./results
```

`--run-id` 提供稳定运行标识，`--database ./runs.sqlite` 记录运行、工件与警告。未显式指定时，运行结果和 Web 工件写入跨平台用户私有状态目录（macOS：`~/Library/Application Support/AircraftTrajectoryPredictor`；Windows：`%LOCALAPPDATA%\AircraftTrajectoryPredictor`；Linux：`$XDG_STATE_HOME/aircraft-trajectory-predictor` 或 `~/.local/state/aircraft-trajectory-predictor`）。目录权限收紧为仅当前用户可访问；显式路径若不属于当前用户或可被组/其他用户写入会被拒绝。`Home.Simulation.BatchRunner` 串行执行请求，支持有限重试并跳过数据库中已完成的 run ID。运行目录、SQLite 数据库和本地场景可能含敏感输入，不应进入发行包或公开仓库。

支持 JSON、CSV、GeoJSON、KML、XLSX；安装 `.[parquet]` 后可选择 Parquet：

```bash
python -m pip install -e ".[parquet]"
aircraft-trajectory --help
```

## 5. 天气

`Home.Environment.weather` 将 NetCDF/GRIB 数据规范化为时间、气压、纬度和周期经度网格，并提供边界与缺测策略。NetCDF 使用 xarray/netCDF4；GRIB 还依赖 cfgrib 及其系统级 ecCodes 运行库。

```bash
python -m pip install -e ".[weather]"
python -c "from Home.Environment.weather import NetCDFWeatherSource; print(NetCDFWeatherSource.__name__)"
```

天气源文件和内容寻址缓存可能巨大且受供应商许可限制。把它们保存在仓库外，记录来源、时间、变量、单位和散列；不得将下载数据或缓存打入发行包。

## 6. 比较

Web API 的 `/api/comparisons` 接收多个已完成 simulation ID，返回统一摘要，适合比较质量、天气、速度计划或参数覆盖。比较前固定软件版本、场景、BADA 版本、天气散列和随机种子；不要比较单位或基准不一致的结果。

## 7. 校准与不确定性量化

`Home.Experiments.calibration` 提供训练/验证拆分、鲁棒最小二乘及无 SciPy 时的小型 NumPy 网格回退。`Home.Experiments.uncertainty` 提供单因素、拉丁超立方和 Monte Carlo 采样、失败记录、分位数与局部敏感度：

```bash
python -c "from Home.Experiments import sample_lhs; print(sample_lhs({'mass_scale': (0.9, 1.1)}, 4, seed=7)[1].shape)"
python -m pytest tests/test_phase6_experiments.py
```

校准必须保留独立验证集；UQ 必须固定种子并报告失败样本。参数覆盖不能绕过 BADA 的物理包线，也不能被解释为经过认证的性能修正。

## 8. 安全与发布边界

- Web 服务仅供本机单用户使用；session token 用于抵御本机网页跨站调用和 DNS rebinding，不等同于公网认证，不提供 TLS、多租户隔离或公网部署保证。
- 输入航路、场景、天气和输出工件均视为不可信或敏感数据；限制文件权限并在共享前脱敏。
- 不得将结果用于实时导航、冲突探测、飞行控制、法定放行或生命安全决策。
- 发布前运行以下检查，确认 schema、示例、文档和许可存在，同时阻止 BADA、天气、缓存、SQLite、本地场景及 Web 构建产物泄露：

```bash
python scripts/check_tutorial.py
python -m build
python scripts/check_distribution.py dist/*.whl dist/*.tar.gz
```

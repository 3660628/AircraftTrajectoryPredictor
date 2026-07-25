# 外部数据与统一 BADA 注册器

## 存储与分发边界

`FlightDynamics/Home/Bada381DataFiles/ExternalDataLake/` 是开发者自行维护的本地研究数据湖。整个 `Bada381DataFiles` 目录受 Git 忽略规则保护，且打包配置排除其内容，因此外部数据湖及其中的数据文件、克隆仓库和生成报告均不随 Git、wheel 或 sdist 分发。

文档、测试和报告只应记录可移植的相对路径、来源标识、版本和摘要。不要把本地绝对路径、外部数据文件或验证报告提交到 Git。命令示例把报告写入同样受忽略规则保护的 `ExternalDataLake/reports/`。

## 来源与许可

当前本地数据湖固定记录以下上游修订；目录名采用提交短标识：

- NASA NATS：commit `aa221...`，提供 BADA3 3.8.1 参考树以及 `rg`/`tg` 气象资料。
- KAU TBO simulator：commit `980bc...`，提供 BADA3 3.11 参考树和 `RadarData`。
- BlueSky 性能资源：commit `54f15...`，提供 BADA3 3.12、OpenAP、BlueSky 性能模型及验证文档。
- Bird Strike fork：commit `947aa...`；本项目筛选的内容实际为 BlueSky 性能系数和全球导航资源，不是鸟类观测或鸟击事件真值。
- EUROCONTROL pyBADA：commit `e0abd...`，作为隔离的外部模型 oracle；其代码适用 EUPL-1.2 及上游附加条款。

这些提交标识用于来源追踪，不授予数据许可。尤其是没有许可证声明的仓库、受限 BADA 内容及其派生副本，不得推定为可再分发；取得、保存和使用数据的合法性由使用者按上游条款确认。

## 注册、角色与冲突处理

`BadaDataRegistry` 以 `sourceId + family + version` 作为来源主键。调用者必须提供完整三元组，例如 `project-bada-381 + BADA3 + 3.8.1`；相同机型和文件名不会造成某一来源覆盖另一来源。

角色含义如下：

- `runtime-authority`：唯一运行时权威，仅允许项目 BADA3 3.8.1。
- `reference-only`：用于来源清单、覆盖率、指纹和模型间比较，不自动参与求解。
- `external-oracle`：由适配器隔离调用的外部实现；不是运行依赖，也不是真值。
- `dummy-only`：仅表示 BADA4/BADAH 的 DUMMY 覆盖，不代表可用于真实机型。

注册器按文件计算 SHA-256。只有摘要精确相同的内容才可视为精确副本；本地整理时可在同一文件系统内用硬链接去重。摘要不同的同名文件属于冲突，必须保留在各自来源目录中，不覆盖、不合并，也不得因版本号较新而自动升级运行时权威。硬链接仅是本地存储优化，不改变来源、许可或分发边界。

NASA `rg`/`tg` 气象资料和 KAU `RadarData` 目前均为 `reference-only`，不会自动参与环境或轨迹求解。OpenAP、BlueSky 和 pyBADA 的比较结果也只是独立参考，不承诺科学正确性。

## 验证命令

以下命令从仓库根目录执行。脚本直接导入 `Home` 包，因此未做可编辑安装时需要 `PYTHONPATH=FlightDynamics`；若已运行 `python -m pip install -e .`，可省略该前缀。

先生成统一注册器清单。该命令要求默认注册的本地来源目录均已按约定部署：

```bash
mkdir -p FlightDynamics/Home/Bada381DataFiles/ExternalDataLake/reports
PYTHONPATH=FlightDynamics python scripts/validate_bada_data_registry.py \
  --project-root . \
  --output FlightDynamics/Home/Bada381DataFiles/ExternalDataLake/reports/bada-registry.json
```

比较 OpenAP、BlueSky 与项目 BADA 静态性能参考。报告不是科学真值判定：

```bash
PYTHONPATH=FlightDynamics python scripts/validate_performance_references.py \
  --resources-dir FlightDynamics/Home/Bada381DataFiles/ExternalDataLake/sources/bluesky-performance-54f15bc \
  --bada-dir FlightDynamics/Home/Bada381DataFiles \
  --aircraft A320 \
  --output FlightDynamics/Home/Bada381DataFiles/ExternalDataLake/reports/performance-reference-a320.json
```

隔离调用本地 pyBADA checkout。BADA4/BADAH 当前只能显式请求 `--version DUMMY --aircraft DUMMY`：

```bash
PYTHONPATH=FlightDynamics python scripts/validate_pybada_reference.py \
  --reference-repo FlightDynamics/Home/Bada381DataFiles/PyBADAReference/repository \
  --family BADA3 \
  --version bada_316 \
  --aircraft A320 \
  --altitudes-ft 10000,20000,30000 \
  --output FlightDynamics/Home/Bada381DataFiles/ExternalDataLake/reports/pybada-a320.json
```

对应回归测试：

```bash
PYTHONPATH=FlightDynamics python -m pytest \
  tests/test_bada_data_registry.py \
  tests/test_external_data_catalog.py \
  tests/test_performance_reference.py \
  tests/test_pybada_reference.py \
  tests/test_validate_bada_data_registry.py \
  FlightDynamics/Home/Tests/test_bluesky_reference.py
```

`APF`、`PTF`、`PTD` 当前主要提供覆盖率和验证证据；主运行时仍由项目 BADA3 3.8.1 的 `SYNONYM.NEW` 与 `OPF` 驱动。

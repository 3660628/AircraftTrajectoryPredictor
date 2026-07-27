# Legacy `aTest_*` Development Inventory

[English](#english) | [简体中文](#简体中文)

<a id="english"></a>
## English

### Status

`FlightDynamics/Home/Tests/aTest_*.py` contains 17 manually run development scenarios. They do not match the `test_*.py` pattern in `pyproject.toml`, and public CI does not run them. Several need local BADA data, take a long time, or write files.

The scripts are covered by the repository license. Results derived from licensed BADA inputs remain under the applicable BADA terms and may be redistributed only when those terms allow it.

### Inventory

[`FlightDynamics/Home/Tests`](../FlightDynamics/Home/Tests) is authoritative:

- `aTest_001_A310_Montreal_Frankfurt.py`
- `aTest_001_A320_Blagnac_Cologne.py`
- `aTest_001_A320_Blagnac_Orly.py`
- `aTest_001_A320_Blagnac_Strasbourg.py`
- `aTest_001_A320_Bordeaux_Strasbourg.py`
- `aTest_001_A320_Charles_De_Gaulle_Lisbonne.py`
- `aTest_001_A320_Charles_De_Gaulle_Marseille.py`
- `aTest_001_A320_Heathrow_Istres.py`
- `aTest_001_A320_Heathrow_JFK.py`
- `aTest_001_A320_Heathrow_Mont_de_Marsan.py`
- `aTest_001_A320_JFK_Los_Angeles.py`
- `aTest_001_A320_Lisbonne_Charles_De_Gaulle.py`
- `aTest_001_A320_Madrid_Vigo.py`
- `aTest_001_A320_Mont_Marsan_Marseille.py`
- `aTest_001_A330_Rio_Paris_CDG.py`
- `aTest_Airport_Air_Density.py`
- `aTest_Airports_Direct_Routes.py`

The set covers A310, A320, and A330 routes, airport air density, and direct-route exploration. Update the count and list together after adding, deleting, or renaming a script.

### Reading the evidence

A script records behavior for one combination of local code, configuration, and data. Licensed BADA input is external evidence, not bundled ground truth. A generated trajectory becomes observational or calibrated evidence only when a separate manifest identifies its reference, uncertainty, and evaluation.

Synthetic fixtures test contracts and numerical invariants; project baselines detect regressions. Neither proves physical realism. Tests using calibrated parameters must keep identification data separate from release evaluation data.

### Migration

1. Add replacements under `tests/` using synthetic fixtures for contracts, numerical invariants, segment boundaries, and invalid inputs.
2. Mark tests requiring local licensed BADA data with `local_bada` and `licensed_data`; keep them opt-in.
3. Label deterministic scientific baselines `project-regression-not-ground-truth` in evidence metadata.
4. Keep each historical script until its replacement demonstrates equivalent coverage. Do not rename a script into pytest collection before controlling its data, runtime, and filesystem effects.
5. For every result cited in V&V, record the seed, software versions, input hashes, configuration, and output artifacts.

See [`docs/VALIDATION.md`](../docs/VALIDATION.md) for markers, commands, and evidence categories.

<a id="简体中文"></a>
## 简体中文

### 当前状态

`FlightDynamics/Home/Tests/aTest_*.py` 有 17 个需手工运行的开发场景。它们不符合 `pyproject.toml` 中的 `test_*.py` 收集规则，公共 CI 不执行这些脚本。其中一些依赖本地 BADA 数据、耗时较长或会写文件。

脚本本身适用仓库许可；使用许可 BADA 输入得到的结果仍受相应 BADA 条款约束，只有条款明确允许时才能再分发。

### 清单

以 [`FlightDynamics/Home/Tests`](../FlightDynamics/Home/Tests) 中的文件为准：

- `aTest_001_A310_Montreal_Frankfurt.py`
- `aTest_001_A320_Blagnac_Cologne.py`
- `aTest_001_A320_Blagnac_Orly.py`
- `aTest_001_A320_Blagnac_Strasbourg.py`
- `aTest_001_A320_Bordeaux_Strasbourg.py`
- `aTest_001_A320_Charles_De_Gaulle_Lisbonne.py`
- `aTest_001_A320_Charles_De_Gaulle_Marseille.py`
- `aTest_001_A320_Heathrow_Istres.py`
- `aTest_001_A320_Heathrow_JFK.py`
- `aTest_001_A320_Heathrow_Mont_de_Marsan.py`
- `aTest_001_A320_JFK_Los_Angeles.py`
- `aTest_001_A320_Lisbonne_Charles_De_Gaulle.py`
- `aTest_001_A320_Madrid_Vigo.py`
- `aTest_001_A320_Mont_Marsan_Marseille.py`
- `aTest_001_A330_Rio_Paris_CDG.py`
- `aTest_Airport_Air_Density.py`
- `aTest_Airports_Direct_Routes.py`

这些脚本覆盖 A310、A320、A330 航路，以及机场空气密度和直飞关系探索。新增、删除或重命名脚本时，应同时更新数量和清单。

### 如何使用这些证据

历史脚本只记录某组本地代码、配置和数据下的行为。许可 BADA 输入属于外部证据，不是仓库自带的真值。生成轨迹只有在独立清单记录参考数据、不确定度和评估方法后，才能作为观测或校准证据。

合成测试数据可检查输出约定和数值不变量，项目基线可发现回归；二者都不能证明物理真实性。使用校准参数时，参数识别数据必须与发布评估数据分开。

### 迁移要求

1. 在 `tests/` 中用合成测试数据替代旧脚本，覆盖输出约定、数值不变量、航段边界和非法输入。
2. 依赖本地许可 BADA 数据的测试须标记 `local_bada` 和 `licensed_data`，并保持按需运行。
3. 确定性科学基线的证据元数据须标记 `project-regression-not-ground-truth`。
4. 自动化测试证明覆盖等价前，保留对应历史脚本。数据、耗时和文件写入尚未受控时，不要仅靠改名把脚本纳入 pytest。
5. V&V 引用的每项结果须记录随机种子、软件版本、输入摘要、配置和输出产物。

标记、命令和证据分类见 [`docs/VALIDATION.zh-CN.md`](../docs/VALIDATION.zh-CN.md)。

# 科研验证与回归

> 用途：定义证据等级、pytest marker、基线、阈值和可复制命令。适用对象：研究人员、测试作者和发布维护者。

## 证据矩阵

| 能力 | Implemented | Runnable | Regression | BADA / cross-model | Observational / reality |
|---|---:|---:|---:|---:|---:|
| 民航 legacy | 是 | 需本地 BADA | 有项目测试与可选本地基线 | 可选 pyBADA/BlueSky/表格比较 | insufficient，除非单独提供观测证据 |
| corrected clean Mach cruise | 是 | 合成与本地 BADA 路径 | synthetic golden、事件、闭合与收敛 | 本地许可 BADA 单步可选 | insufficient |
| corrected 完整阶段 | experimental | 兼容 Jet OPF/APF 可运行 | 项目不变量与步长检查 | 不等同于 clean Mach cruise 的验证范围 | insufficient |
| UAS point-mass | 是 | 内置可运行 | `uas-point-mass-v1` golden | 非 BADA 能力 | insufficient |
| UAS SixDOF 研究基线 | 是 | 内置可运行 | 公式、帧、积分、事件与合成回归 | 非 BADA 能力 | 无独立观测时 insufficient |
| Crazyflie 2.1 | experimental algorithm release | 需完整 overlay | trusted replay 数值门禁 | 非 BADA 能力 | observational、reality、overall 当前 insufficient |

`implemented` 只表示代码存在；`runnable` 只表示执行契约成立；`regression` 冻结项目行为；`BADA-cross` 或外部一致不是真值；`observational` 才能支持现实准确性判断。

## Pytest marker

权威列表位于 [`pyproject.toml`](../pyproject.toml)。主要 marker：

- `unit_formula`、`invariant`、`convergence`、`golden`
- `cross_reference`、`external_oracle`
- `local_bada`、`licensed_data`
- `observational`、`uncertainty`
- `sixdof`、`rotorcraft`、`slow`、`api`

SixDOF 和 rotorcraft 是现有能力标签，不是待实现阶段。`tests/conftest.py` 会按测试路径补充部分 marker；`--scientific-no-skip` 会把已选择测试中的 skip 视为失败。

```bash
python -m pytest -m "unit_formula or invariant or convergence or golden" --scientific-no-skip
python -m pytest -m sixdof
python -m pytest -m observational
```

## 科学基线

基线 schema 是 [`scientific-baseline-v1.schema.json`](../FlightDynamics/Home/Validation/schema/scientific-baseline-v1.schema.json)。基线必须声明 `project-regression-not-ground-truth`，记录 scenario、model、data、numerics、events、metrics 与 provenance，并拒绝非有限数、绝对路径和受限 BADA 内容。

```bash
python scripts/manage_scientific_baselines.py verify
python scripts/manage_scientific_baselines.py generate uas-point-mass-v1
python scripts/manage_scientific_baselines.py generate synthetic-corrected-high-altitude-cruise
```

本地许可 A320 基线使用专用变量，不改变常规运行配置：

```bash
export ATP_BADA_DIR="$HOME/private/bada"
python scripts/manage_scientific_baselines.py local-bada-manifest
python scripts/manage_scientific_baselines.py generate-local-a320 \
  --scenario /path/to/local-a320-scenario.json \
  --output /path/to/local-baseline.json
python scripts/manage_scientific_baselines.py verify-local-a320 /path/to/local-baseline.json
```

输出应保存在仓库外，且只记录逻辑来源、摘要和汇总指标。

## 阈值规则

- 公式测试使用与数值尺度相符的绝对/相对容差。
- 事件使用有物理单位的绝对残差。
- 收敛测试检查步长加密后的误差比或阶。
- Golden 只能通过显式命令再生成，且不代表真值。
- 交叉参考必须预先声明输入、单位和容差。
- 观测评估必须报告偏差、分散度、区间、样本范围和测量下限。
- 不能只为消除失败而放宽阈值；变更必须说明模型、数据或数值原因。

运行 API 的 V&V 报告不会把缺失证据提升为 pass。一次成功执行最多建立 `runnable`；其余层保持 `not_run` 或 `insufficient`，直到实际评估被持久化。


## Scientific CI and release claims

The pull-request and push `core` job installs only the base package plus pytest/jsonschema. It excludes API, Parquet, weather, local raw observations, licensed BADA, external oracles, slow, and nightly tests. Optional surfaces run in isolated jobs. Reproduce the two required gates locally:

```sh
python -m pytest --ignore=tests/api --ignore=tests/test_adsbiq_reconstruction.py --ignore=tests/test_civil_flight_segments.py -m "not api and not local_raw and not local_bada and not licensed_data and not external_oracle and not slow and not nightly"
python scripts/manage_scientific_baselines.py verify
python -m pytest tests/physics tests/acceptance tests/test_scientific_baselines.py -m "(formula or invariant or convergence or golden) and not local_raw and not local_bada and not licensed_data and not external_oracle and not slow" --scientific-no-skip
python -m pytest tests/test_adsbiq_reconstruction.py tests/test_civil_flight_segments.py tests/test_civil_replay.py tests/test_civil_statistics.py tests/uas/test_platform_release_gates.py tests/uas/test_observational_validation.py tests/uas/test_calibration_pipeline.py -m "not local_raw and not local_bada and not licensed_data and not external_oracle and not slow and not nightly" --scientific-no-skip
```

Nightly validation is scheduled or manually dispatched. GitHub-hosted runners cannot access local data. Manual inputs may identify license-permitted ADSBiq and Mictronics downloads; raw assets are held only under the runner temporary directory and are never uploaded. Licensed BADA runs only when the repository variable `ATP_BADA_CACHE_CONFIGURED=true`, a private cache exists, and `ATP_BADA_ARCHIVE_KEY` is present. BADA and raw observations are never artifacts. Missing evidence produces an explicit `insufficient` status artifact; it is not reported as validated.

Software release and scientific validation are separate decisions:

```sh
python scripts/check_scientific_claim.py --claim none --output scientific-limitations.json
python scripts/check_scientific_claim.py --claim development --output scientific-limitations.json
python scripts/check_scientific_claim.py --claim observational-validation \
  --statistics /private/trusted/statistics/report.json \
  --civil-replay /private/trusted/replay \
  --output scientific-limitations.json
```

`none` and `development` permit an ordinary package release and record limitations. `observational-validation` verifies a pre-generated trusted replay and statistics report. It requires a non-empty release split, at least three observation dates in every reported cell, unchanged frozen thresholds, sufficient overall and phase coverage, zero hard anomalies, and trusted replay/detail identity. An overall `insufficient` result fails only the scientific claim gate; it does not block the normal software package release. Current one-date civil evidence therefore fails an observational-validation claim by design.

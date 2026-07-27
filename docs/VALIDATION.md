[English](#english) | [简体中文](#简体中文)

<a id="english"></a>

# Scientific Validation and Regression

The evidence levels, scientific test gates, and claim limits below determine what each run can establish. A successful run establishes only the level actually exercised.

## Evidence levels

| Level | Meaning | Does not establish |
| --- | --- | --- |
| Implemented | Relevant code exists. | Executability or correctness. |
| Runnable | A declared input completes under its execution contract. | Numerical accuracy or physical validity. |
| Project regression | Formula, invariant, convergence, event, or golden tests preserve repository behavior. | Ground truth. |
| Cross-reference | Results agree with a declared BADA table or external implementation under matched semantics. | Reality accuracy; independence when assumptions or data are shared. |
| Observational | Predictions are evaluated against independent observations with provenance and uncertainty. | Acceptance unless coverage and thresholds are established. |

`insufficient`, `input-insufficient`, and `evidence-insufficient` are explicit outcomes, not passes. `not-established` means that an acceptance threshold has not been justified. The civil statistics schema currently requires `performanceAcceptance.status = "not-established"`. Scientific baselines declare `project-regression-not-ground-truth`; BADA convergence reports declare `local-licensed-model-verification-not-ground-truth`.

## Current claim boundary

- Legacy civil BADA is runnable only with local BADA data; reality evidence is insufficient.
- Corrected clean Mach cruise has synthetic reference-case, formula, event, closure, and convergence evidence. Other corrected phases have implemented execution paths, but remain experimental; their evidence is limited to project regression and invariants and does not inherit that clean-cruise evidence.
- The three-date ADSBiq derivation is development evidence. Its connected date-aircraft component leaves the identification and release splits empty, so the split status is `insufficient`.
- Civil replay artifacts state `replay evaluation; not observational validation`. Trusted replay verifies identity and derivation; it does not establish model accuracy.
- The current strict corrected replay has no release cohort, unknown geometric datum, and no established performance thresholds. Reported intervals are diagnostics only.

## Validation layers

Validation is cumulative, and a higher-cost layer does not retroactively strengthen a layer that was not run:

1. **Quick smoke** checks command and documentation wiring.
2. **CI-equivalent public core** runs the exact public core selection in `.github/workflows/ci.yml`: `python -m pytest --ignore=tests/api --ignore=tests/test_adsbiq_reconstruction.py --ignore=tests/test_civil_flight_segments.py -m "not api and not parquet and not local_raw and not local_bada and not licensed_data and not external_oracle and not slow and not nightly"`.
3. **Synthetic scientific gate** verifies committed baselines and runs selected formula, invariant, convergence, golden, and trusted synthetic replay tests without scientific skips.
4. **Web** builds and tests the frontend and runs `tests/api` with Web dependencies.
5. **Licensed or observational evidence** is optional and local/nightly. Missing inputs produce insufficient evidence rather than a pass.

## Test markers and required gates

The authoritative marker list is in [`pyproject.toml`](../pyproject.toml). Relevant markers include `formula`, `invariant`, `convergence`, `golden`, `cross_reference`, `external_oracle`, `local_bada`, `licensed_data`, `observational`, `uncertainty`, `sixdof`, `rotorcraft`, `slow`, and `api`. `--scientific-no-skip` converts a skip among selected tests into a failure.

```sh
python -m pytest -m "formula or invariant or convergence or golden" --scientific-no-skip
python scripts/manage_scientific_baselines.py verify
python -m pytest -m observational
```

Core CI excludes local raw observations, licensed BADA, external oracles, slow tests, and nightly tests. Their absence must remain visible as insufficient evidence.

## Baselines and thresholds

The baseline contract is [`scientific-baseline-v1.schema.json`](../FlightDynamics/Home/Validation/schema/scientific-baseline-v1.schema.json). Baselines record scenario, model, data, numerics, events, metrics, and provenance; they reject non-finite values, absolute paths, and restricted BADA content.

```sh
python scripts/manage_scientific_baselines.py verify
python scripts/manage_scientific_baselines.py generate uas-point-mass-v1
python scripts/manage_scientific_baselines.py generate synthetic-corrected-high-altitude-cruise
```

Thresholds must have a scientific basis: scale-aware tolerances for formulas, dimensional residuals for events, refinement ratios or order for convergence, and declared input semantics plus quantization and floating-point terms for cross-reference. A failure must not be removed by widening a threshold without a documented model, data, or numerical reason.

## Licensed BADA evidence

Licensed runs stay outside the repository and publish only permitted aggregates, logical names, hashes, status, and provenance. A report or sidecar is not a trust root. Trusted validation reconstructs manifests and identities from explicit local data or matches a preregistered synthetic fixture digest.

```sh
export ATP_BADA_DIR="$HOME/private/bada"
python -m Home.Experiments.bada_convergence --bada-dir "$ATP_BADA_DIR" --output /tmp/bada-convergence-report.json
python -m Home.Experiments.bada_convergence --validate /tmp/bada-convergence-report.json --run-manifest /tmp/bada-convergence-report.json.manifest.json --bada-dir "$ATP_BADA_DIR"
python -m Home.Experiments.bada_cross_reference --bada-dir "$ATP_BADA_DIR" --output /tmp/bada-cross-reference.json
```

The convergence grid covers A319/A320/A321 and climb/cruise/descent at fixed masses, altitudes, durations, and three step sizes. Missing version-matched BADA 3.8.1 GPF rules or unavailable table resolution remains `input-insufficient`. Same-version cross-reference permits only semantically matched phase, actual mass, pressure altitude, ΔISA, configuration, and speed law. pyBADA 3.16 is a cross-version oracle for discrepancy trends only and cannot produce a BADA 3.8.1 correctness pass.

## Release claims

```sh
python scripts/check_scientific_claim.py --claim development --output scientific-limitations.json
python scripts/check_scientific_claim.py --claim observational-validation --statistics /private/trusted/statistics/report.json --civil-replay /private/trusted/replay --output scientific-limitations.json
```

The observational claim requires a non-empty release split, at least three dates in every reported cell, frozen thresholds, sufficient overall and phase coverage, zero hard anomalies, and replay/detail identity. Failure of that scientific claim does not block an ordinary software release, but it must block the scientific claim.

---

<a id="简体中文"></a>

# 科学验证与回归

本文定义项目的证据等级、科学测试门禁与声明边界。一次成功运行只能建立实际执行过的证据等级。

## 证据等级

| 等级 | 含义 | 不能证明 |
| --- | --- | --- |
| 已实现 | 相关代码存在。 | 可执行性或正确性。 |
| 可运行 | 声明的输入按执行契约完成。 | 数值准确性或物理有效性。 |
| 项目回归 | 公式、不变量、收敛、事件或参考算例测试保持仓库行为。 | 真实值。 |
| 交叉参考 | 在语义匹配时与指定 BADA 表或外部实现一致。 | 现实准确性；共享数据或假设时也不具备独立性。 |
| 观测证据 | 预测与具有来源和不确定度说明的独立观测比较。 | 覆盖和阈值未建立时的接受结论。 |

`insufficient`、`input-insufficient` 与 `evidence-insufficient` 是明确结果，不是通过。`not-established` 表示接受阈值尚无充分依据。民航统计数据规范 当前强制 `performanceAcceptance.status = "not-established"`。科学基线声明 `project-regression-not-ground-truth`；BADA 收敛报告声明 `local-licensed-model-verification-not-ground-truth`。

## 当前声明边界

- 民航 legacy BADA 仅在提供本地 BADA 数据时可运行；现实证据不足。
- `corrected` 洁净构型高空马赫数巡航具有合成参考算例、公式、事件、闭合与收敛证据。`corrected` 其他阶段已有执行路径，但仍属实验能力；证据限于项目回归与不变量，不继承上述洁净构型巡航证据。
- 三日期 ADSBiq 派生结果属于开发证据。日期—飞机连通分量使识别集与发布集为空，因此状态为 `insufficient`。
- 民航重放工件 明确声明 `replay evaluation; not observational validation`。可信重放 验证身份与派生链，不证明模型准确性。
- 当前严格 corrected replay 没有 发布队列，几何高度基准 未知，性能接受阈值也未建立。所报区间仅为诊断。

## 验证层级

各层逐级增加覆盖；运行高成本层不会补强未运行的层：

1. **快速 smoke** 检查命令与文档连接。
2. **与 CI 等价的公开核心层** 精确运行 `.github/workflows/ci.yml` 的公开核心选择：`python -m pytest --ignore=tests/api --ignore=tests/test_adsbiq_reconstruction.py --ignore=tests/test_civil_flight_segments.py -m "not api and not parquet and not local_raw and not local_bada and not licensed_data and not external_oracle and not slow and not nightly"`。
3. **合成科学门禁** 校验已提交基线，并在不允许科学测试跳过的条件下运行选定的公式、不变量、收敛、golden 与可信合成重放测试。
4. **Web 层** 构建并测试前端，并在安装 Web 依赖后运行 `tests/api`。
5. **许可或观测证据层** 属于可选本地/夜间证据；输入缺失时结果为证据不足，不是通过。

## 测试标记与门禁

权威标记列表位于 [`pyproject.toml`](../pyproject.toml)。相关标记包括 `formula`、`invariant`、`convergence`、`golden`、`cross_reference`、`external_oracle`、`local_bada`、`licensed_data`、`observational`、`uncertainty`、`sixdof`、`rotorcraft`、`slow` 与 `api`。`--scientific-no-skip` 会将已选择测试中的跳过项 转为失败。

```sh
python -m pytest -m "formula or invariant or convergence or golden" --scientific-no-skip
python scripts/manage_scientific_baselines.py verify
python -m pytest -m observational
```

核心持续集成排除本地原始观测、许可 BADA、外部参照实现、慢速与 夜间测试。缺失这些证据时必须保持证据不足。

## 基线与阈值

基线契约见 [`scientific-baseline-v1.schema.json`](../FlightDynamics/Home/Validation/schema/scientific-baseline-v1.schema.json)。基线记录场景、模型、数据、数值设置、事件、指标与来源，并拒绝非有限值、绝对路径及受限 BADA 内容。

```sh
python scripts/manage_scientific_baselines.py verify
python scripts/manage_scientific_baselines.py generate uas-point-mass-v1
python scripts/manage_scientific_baselines.py generate synthetic-corrected-high-altitude-cruise
```

阈值必须有科学依据：公式采用符合数值尺度的容差，事件采用有单位的残差，收敛采用步长加密比或阶，交叉参考则必须声明输入语义并计入量化与浮点项。除非记录模型、数据或数值原因，不得通过放宽阈值消除失败。

## 许可 BADA 证据

许可运行产物保存在仓库外，只发布许可允许的聚合值、逻辑名、摘要、状态与来源。报告及附属文件均不是信任根。可信验证必须从显式本地数据重建清单与身份，或匹配预登记合成夹具的摘要。

```sh
export ATP_BADA_DIR="$HOME/private/bada"
python -m Home.Experiments.bada_convergence --bada-dir "$ATP_BADA_DIR" --output /tmp/bada-convergence-report.json
python -m Home.Experiments.bada_convergence --validate /tmp/bada-convergence-report.json --run-manifest /tmp/bada-convergence-report.json.manifest.json --bada-dir "$ATP_BADA_DIR"
python -m Home.Experiments.bada_cross_reference --bada-dir "$ATP_BADA_DIR" --output /tmp/bada-cross-reference.json
```

收敛网格覆盖 A319/A320/A321 及爬升/巡航/下降，并固定质量、高度、时长与三个步长。缺少版本匹配的 BADA 3.8.1 GPF 规则或表格分辨率时保持 `input-insufficient`。同版本交叉参考只接受 阶段、实际质量、气压高度、ΔISA、构型与速度律 完全同义的点。pyBADA 3.16 只是跨版本差异趋势参照，不能产生 BADA 3.8.1 正确性通过结论。

## 发布声明

```sh
python scripts/check_scientific_claim.py --claim development --output scientific-limitations.json
python scripts/check_scientific_claim.py --claim observational-validation --statistics /private/trusted/statistics/report.json --civil-replay /private/trusted/replay --output scientific-limitations.json
```

观测声明要求 发布集非空、每个报告单元 至少覆盖三个日期、阈值冻结、总体与阶段覆盖充分、严重异常为零，并满足 重放与明细身份一致。科学声明门禁失败不阻止普通软件发布，但必须阻止该科学声明。

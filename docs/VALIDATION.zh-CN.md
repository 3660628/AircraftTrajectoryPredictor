# 科学验证与回归

[English](VALIDATION.md) | [简体中文](VALIDATION.zh-CN.md)

本文定义项目的证据等级、科学测试门禁与声明边界。一次成功运行只能建立实际执行过的证据等级。

## 证据等级

| 等级 | 含义 | 不能证明 |
| --- | --- | --- |
| 已实现 | 相关代码存在。 | 可执行性或正确性。 |
| 可运行 | 声明的输入按执行契约完成。 | 数值准确性或物理有效性。 |
| 项目回归 | 公式、不变量、收敛、事件或 golden 测试冻结仓库行为。 | 真实值。 |
| 交叉参考 | 在语义匹配时与指定 BADA 表或外部实现一致。 | 现实准确性；共享数据或假设时也不具备独立性。 |
| 观测证据 | 预测与具有来源和不确定度说明的独立观测比较。 | 覆盖和阈值未建立时的接受结论。 |

`insufficient`、`input-insufficient` 与 `evidence-insufficient` 是明确结果，不是通过。`not-established` 表示接受阈值尚无充分依据。民航统计 schema 当前强制 `performanceAcceptance.status = "not-established"`。科学基线声明 `project-regression-not-ground-truth`；BADA 收敛报告声明 `local-licensed-model-verification-not-ground-truth`。

## 当前声明边界

- 民航 legacy BADA 仅在提供本地 BADA 数据时可运行；现实证据不足。固定 ISA 输入拒绝、能量份额选择、失速包线 fail-closed 步进、气压基准约束、有风地面距离边界与诊断溯源等项目回归由 `tests/test_legacy_compatibility_boundaries.py` 及相关物理/API 配置测试覆盖。
- Corrected clean Mach cruise 具有合成 golden、公式、事件、闭合与收敛证据。完整 corrected 阶段仅为 experimental-supported，不继承上述证据。
- 三日期 ADSBiq 派生结果属于开发证据。日期—飞机连通分量使 identification 与 release split 为空，因此状态为 `insufficient`。
- 民航 replay artifact 明确声明 `replay evaluation; not observational validation`。trusted replay 验证身份与派生链，不证明模型准确性。
- 当前严格 corrected replay 没有 release cohort，几何高度 datum 未知，性能接受阈值也未建立。所报区间仅为诊断。

## 测试 marker 与门禁

权威 marker 列表位于 [`pyproject.toml`](../pyproject.toml)。相关 marker 包括 `formula`、`invariant`、`convergence`、`golden`、`cross_reference`、`external_oracle`、`local_bada`、`licensed_data`、`observational`、`uncertainty`、`sixdof`、`rotorcraft`、`slow` 与 `api`。`--scientific-no-skip` 会将已选择测试中的 skip 转为失败。

```sh
python -m pytest -m "formula or invariant or convergence or golden" --scientific-no-skip
python scripts/manage_scientific_baselines.py verify
python -m pytest -m observational
```

Core CI 排除本地原始观测、许可 BADA、外部 oracle、慢速与 nightly 测试。缺失这些证据时必须保持证据不足。

## 基线与阈值

基线契约见 [`scientific-baseline-v1.schema.json`](../FlightDynamics/Home/Validation/schema/scientific-baseline-v1.schema.json)。基线记录 scenario、model、data、numerics、events、metrics 与 provenance，并拒绝非有限值、绝对路径及受限 BADA 内容。

```sh
python scripts/manage_scientific_baselines.py verify
python scripts/manage_scientific_baselines.py generate uas-point-mass-v1
python scripts/manage_scientific_baselines.py generate synthetic-corrected-high-altitude-cruise
```

阈值必须有科学依据：公式采用符合数值尺度的容差，事件采用有单位的残差，收敛采用步长加密比或阶，交叉参考则必须声明输入语义并计入量化与浮点项。除非记录模型、数据或数值原因，不得通过放宽阈值消除失败。

## 许可 BADA 证据

许可运行产物保存在仓库外，只发布许可允许的聚合值、逻辑名、摘要、状态与来源。报告及 sidecar 均不是信任根。可信验证必须从显式本地数据重建 manifest 与身份，或匹配预登记的合成 fixture digest。

```sh
export ATP_BADA_DIR="$HOME/private/bada"
python -m Home.Experiments.bada_convergence --bada-dir "$ATP_BADA_DIR" --output /tmp/bada-convergence-report.json
python -m Home.Experiments.bada_convergence --validate /tmp/bada-convergence-report.json --run-manifest /tmp/bada-convergence-report.json.manifest.json --bada-dir "$ATP_BADA_DIR"
python -m Home.Experiments.bada_cross_reference --bada-dir "$ATP_BADA_DIR" --output /tmp/bada-cross-reference.json
```

收敛网格覆盖 A319/A320/A321 及 climb/cruise/descent，并固定质量、高度、时长与三个步长。缺少版本匹配的 BADA 3.8.1 GPF 规则或表格分辨率时保持 `input-insufficient`。同版本交叉参考只接受 phase、actual mass、pressure altitude、ΔISA、configuration 与 speed law 完全同义的点。pyBADA 3.16 只是跨版本 discrepancy 趋势 oracle，不能产生 BADA 3.8.1 正确性 pass。

## 发布声明

```sh
python scripts/check_scientific_claim.py --claim development --output scientific-limitations.json
python scripts/check_scientific_claim.py --claim observational-validation --statistics /private/trusted/statistics/report.json --civil-replay /private/trusted/replay --output scientific-limitations.json
```

观测声明要求 release split 非空、每个报告 cell 至少覆盖三个日期、阈值冻结、总体与阶段覆盖充分、hard anomaly 为零，并满足 replay/detail 身份一致。科学声明门禁失败不阻止普通软件发布，但必须阻止该科学声明。

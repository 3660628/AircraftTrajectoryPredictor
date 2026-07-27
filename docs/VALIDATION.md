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


## Corrected BADA 三机型收敛网格

本地持证 BADA 数据可通过严格 CLI 生成系数无关的聚合证据：

```bash
python -m Home.Experiments.bada_convergence \
  --bada-dir "$ATP_BADA_DIR" \
  --output /tmp/bada-convergence-report.json
python -m Home.Experiments.bada_convergence \
  --validate /tmp/bada-convergence-report.json \
  --run-manifest /tmp/bada-convergence-report.json.manifest.json \
  --bada-dir "$ATP_BADA_DIR"
```

网格覆盖 A319/A320/A321、climb/cruise/descent、LO/AV/HI，包含 OPF 包线内
FL050/150/250/350 和各阶段 crossover ±500 ft。中高空初始速度来自当前 APF CAS/Mach 目标；低空 CVmin、increment 与 Hmax 规则需要版本匹配的 GPF。缺失低空 ARPM band、目标与冻结 speed-law 不一致、或包线外点均以
`input-insufficient` 记录，绝不自动 capture。固定时长为 climb/descent 300 s、cruise
600 s，步长 1/0.5/0.25 s，末步精确裁剪。每个终端量要求 `p >= 1.8` 且
`|d2| <= 0.30|d1|`；事件序列不一致直接标记 `non-asymptotic`，ULP、事件定位容差与
表格量化共同形成 noise floor。报告只含逻辑文件名、SHA-256、状态与聚合数值，禁止
写入 OPF/APF 系数。当前本地证据不含可验证的 BADA3 3.8.1 GPF，因此受影响低空 cell 必须为 `input-insufficient`；50 ft 与 2000/3000 ft 阶段/配置高度仅是 operational policy，不能让完整 nominal low-alt evidence 变为充分。

报告本身及其同目录 sidecar 都不是信任根。可信验证必须通过显式 `--bada-dir` 从固定三机型/阶段/质量/高度/步长/时长/policy 规格重建 run manifest、logical file hashes、完整 cell IDs 与 case digests，或在 synthetic CI 中使用仓库预登记 fixture digest；无数据且无预登记 digest 只能证据不足，不能 trusted pass。validator 会从当前工作区重算 generator、validator 与 schema identity，并重算 canonical content digest、汇总计数、cell/metric 门禁及精确三步长，不只是执行 JSON Schema。旧 `/tmp` 报告因缺少当前 contract/code/schema identity 一律视为 `legacy-untrusted`，不会被就地迁移。分发报告不写 APF 目标值、OPF 参数、原始力/流量/状态或可恢复表值，只写模式、摘要、归一化 residual 与状态。当前解析对象不提供每字段原表显示精度，因此相关 convergence metric 明确为 `noise-floor-unavailable`/`input-insufficient`，不能使用统一常数替代。

CI 使用 `tests/physics/test_bada_convergence.py` 的 synthetic 契约验证；完整真实网格属于
`local_bada`/`licensed_data` 本地门禁。报告失败按 `implementation`、`input`、`evidence`
分类，禁止调整参数或容差来使门禁通过。

2026-07-27 当前未提交组合工作区中，旧质量门禁曾报告 26 个 `fail` 与 2 个
`non-asymptotic`。独立逐 segment 复算确认 RK2 状态质量严格使用 midpoint derivative；旧验证器却把
终端质量差与 endpoint trapezoid fuel quadrature 比较，测到的是两个二阶公式的差，而不是离散质量闭合。
改为逐 coordinator segment 检查 `m1 - (m0 + effective_dt * k2_mass_rate)`，并显式计入事件 reducer
的质量跳变后，本地三机型 162-cell 报告为 162 `input-insufficient`、0 `fail`、0
coordinator/implementation 异常；97 个已运行 integrated mass gate 全部为浮点 noise-limited。
point formula gate 无失败，终端 convergence metrics 因缺少可验证表格显示精度仍保持
`input-insufficient`，integrated energy gate 也均为 noise-limited。输入不足包括缺失匹配 GPF 的低空规则、
速度律/目标或初始化不一致、包线外输入，以及不可构造可信 noise floor 的证据项。该结果仅验证本地许可
模型与当前实现的一致性，不是观测 ground truth，也不发布许可参数或绝对状态值。


## BADA 三层交叉参考（聚合证据）

`Home.Experiments.bada_cross_reference` 生成严格的 `bada-cross-reference-v1` 报告，且报告应只写到仓库外（例如 `/tmp`）：

```bash
python -m Home.Experiments.bada_cross_reference --output /tmp/bada-cross-reference.json
python -m Home.Experiments.bada_cross_reference --validate /tmp/bada-cross-reference.json \
  --point-manifest /tmp/bada-cross-reference.json.manifest.json \
  --expected-manifest-digest "<repo-fixture-or-registry-digest>"
# 真实 same-version 验证使用 --bada-dir 重建；pyBADA informational 层另加 --pybada-repo
# 可选本地证据
python -m Home.Experiments.bada_cross_reference \
  --bada-dir "$ATP_BADA_DIR" --pybada-repo "$PYBADA_REFERENCE_REPO" \
  --expected-pybada-commit "<approved-commit>" \
  --expected-pybada-code-tree "<approved-src-tree-sha256>" \
  --output /tmp/bada-cross-reference-local.json
```

三层结论严格分离：`same_version_bada_381` 只允许 A321 PTD/PTF 与 A320 PTD；A320 PTF 和 A319 tables 缺失必须保持 `evidence-insufficient`。逐点比较要求 phase、actual mass、pressure altitude、ΔISA、configuration 与 speed law/target identity 完全同义；不做插值、邻近点或配置近似。容差必须同时具有 parser 提供的半显示分辨率、输入量化 Jacobian 传播项和浮点项，缺一项即证据不足。当前 corrected full-phase evaluator 尚不能为所有表点证明低空 GPF/configuration capture，因此本地表可被盘点但不能由占位输入升级为 pass。

`pybada_316_cross_version` 只执行调用者明确批准 commit 或 source-tree digest 的 trusted local checkout；未匹配即拒绝。`python -I`、无 `HOME`/token/cloud/config` 的白名单环境和临时 cwd 仅提供 environment hygiene，不是 sandbox、secret isolation 或网络隔离，也不作无网络声明。父进程立即把 oracle 数值降维成 discrepancy relation/count，再丢弃原始值。它记录 version、commit、code-tree、data-tree 与 request digest，只能说明跨版本趋势、符号和顺序，绝不能产生 BADA 3.8.1 pass/fail。`adsbiq_development_reference` 只接收已验证 replay/statistics 的 digest、status 与 counts，不读取 rows；当前 release 没有充分可信摘要，因此如实为 `evidence-insufficient`。

分发报告只含 point/field hash、normalized residual bucket、状态、原因与聚合计数；actual inputs 仅以 report salt 和领域隔离的单向 point hash 绑定，不写入报告。sidecar manifest 仅固定 point 顺序、唯一性、expected point count 与 required field set，本身不能建立信任。验证必须用显式 `--bada-dir` 从 parser 与固定 point spec 重建，或匹配仓库/外部注册的 expected manifest digest；CI synthetic 使用 `tests/fixtures/bada/cross-reference-point-manifest-v1.json`。汇总明确分成 unique points 与 field comparisons；point 中任一 required field fail 即 fail，全部 required fields pass 才 pass，其余为 evidence-insufficient。隐私扫描拒绝绝对路径、许可原始值、系数、点/行记录和 oracle raw。验证器除 JSON Schema 与 content digest 外，还重算 result hash、layer coverage/status、跨版本 dominant relation 与 summary；修改内容后重新封印 digest 仍会被语义验证拒绝。合成 CI 位于 `tests/physics/test_bada_cross_reference.py` 和 `tests/test_bada_cross_reference_cli.py`；真实测试分别使用 `local_bada`/`licensed_data` 与 `external_oracle` marker。

2026-07-27 的严格 same-version evaluator 已按 PTD 行语义显式绑定 phase、表中 actual mass、显示 FL 压力高度、固定 ΔISA=0、clean configuration 和 APF CAS/Mach law/target identity。固定 ISA delta 不是显示输入，不制造 0.1 K 分辨率。它在冻结初始状态调用 corrected shared point derivative/energy-rate 路径，逐字段计算大气量、TAS/CAS/Mach、质量、推力、阻力、燃油、ESF 与 signed pressure ROCD；TDC/PWC/gamma 等未证明同义的字段保持 `evidence-insufficient`。PTF printable summary 单独处理：其阶段聚合单元不能唯一恢复 PTD 点质量语义时不制造对齐。

容差按字段显示半分辨率，加上每个真实显示输入半量化经中心有限差分 Jacobian 的绝对传播和生产浮点界；APF parser 保留 CAS/Mach 数字 token resolution，Jacobian 只按 active law 传播对应 target；无法证明 APF resolution 时相关字段为 evidence-insufficient；差分步长固定来自 parser resolution，并用半步复算稳定性，失败即 `evidence-insufficient`，不调步长或放宽门限。真实本地报告仅发布字段哈希、normalized residual bucket、status/reason/hash 与汇总计数；实际运行同时执行 schema/语义验证、重封印篡改拒绝和 privacy scan。same-version 失败按 sign、unit、semantic、version 或 implementation 分类；ROCD 结论只以重新运行后的可信清单绑定报告为准，不沿用旧报告分类。

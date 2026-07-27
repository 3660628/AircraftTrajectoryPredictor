[English](#english) | [简体中文](#简体中文)

<a id="english"></a>

# External Data, Registries, and Licensing

Machine-readable catalogs, manifests, and license terms govern external data. A digest establishes content identity, not permission or scientific authority.

## Separate stores

- BADA and civil reference data: `FlightDynamics/Home/Bada381DataFiles/ExternalDataLake/`; Git-ignored and excluded from distributions.
- Public UAS evidence: `Home.security.user_state_directory()/uas-public-data`, optionally replaced by a private `--state-root`.
- Raw and normalized observations: the user-state observation lake described in [Observation Data](observation-data.md).

These stores have different licenses, manifests, and runtime roles. Data does not gain authority by being copied between them.

## BADA source roles and trust

The BADA registry identifies `sourceId + family + version` and assigns `runtime-authority`, `reference-only`, `external-oracle`, or `dummy-only`. Only runtime-authority is eligible for model execution. This role states runtime eligibility only; it does not establish permission, complete version evidence, payload completeness, or real-world accuracy. Repository BADA4 and BADAH content is only the pyBADA `DUMMY` fixture, not real, complete, or production data; see the [BADADATAbase design](superpowers/specs/2026-07-27-bada-database-design.md#english). Reference-only material may support inventory, coverage, fingerprints, or comparison. An external oracle is not ground truth. Dummy data cannot support a real-aircraft claim.

The authoritative source catalog is [`external-data-sources.json`](external-data-sources.json). Its NASA NATS, KAU-TBOSim, BlueSky, and Bird Strike entries are reference-only; several declare no repository license while bundled or copied BADA payload remains upstream-restricted. Under this project’s fail-closed data-manager policy, unknown or absent license terms are treated as not authorized, so automated acquisition, runtime use, derivation, and redistribution are refused; actual rights are determined by the applicable licenses and law. Repository licenses do not automatically cover bundled BADA data.

Locally licensed BADA runtime data remains under the applicable EUROCONTROL terms. It is not committed, packaged, or emitted in validation artifacts. Permitted reports contain logical identities, hashes, aggregate residuals, status, and provenance, not coefficients, tables, recoverable inputs, or absolute local paths.

## Acquisition and manifests

The external-data manager fetches only allowlisted ordinary Git blobs and rejects symlinks, submodules, path traversal, and overlapping mappings. `GITHUB_TOKEN` is used only for GitHub API access and is not written to artifacts.

```sh
python scripts/manage_external_data.py fetch --project-root . --dry-run
python scripts/manage_external_data.py fetch --project-root . --source nasa-nats
python scripts/manage_external_data.py manifest --project-root .
python scripts/manage_external_data.py verify --project-root .
```

The lock manifest records pinned revisions, relative paths, byte counts, and SHA-256. Machine files, not copied documentation statistics, determine the current inventory.

## Registry, catalog, resolver, and overlay

`Home.Data` provides fail-closed catalog, selection, resolver, and immutable descriptor abstractions. Registries define source identity and role; catalogs describe selectable datasets; resolvers bind local paths; overlays modify only allowlisted records when both base and old-value digests match. A conflict is not treated as an automatic version update. Scenario selection is defined by the [scenario-v2 schema](../FlightDynamics/Home/Scenarios/schema/scenario-v2.schema.json).

```sh
PYTHONPATH=FlightDynamics python scripts/validate_bada_data_registry.py --help
PYTHONPATH=FlightDynamics python scripts/validate_performance_references.py --help
PYTHONPATH=FlightDynamics python scripts/validate_pybada_reference.py --help
```

pyBADA executes only from caller-approved local code whose expected commit or source-tree digest matches. Process isolation provides environment hygiene only unless a real sandbox adapter is supplied. Its cross-version outputs are external-oracle evidence, not a correctness verdict.

## Public observation licenses

Civil observation sources are governed by [`civil-observation-data-sources.json`](civil-observation-data-sources.json): ADSBiq is ODbL-1.0 with attribution to the ADSBiq feeder network; the pinned Mictronics catalog is ODC-By-1.0. UAS sources are governed by [`uas-public-data-sources.json`](uas-public-data-sources.json). Redistribution and derivatives must satisfy the linked license text and attribution requirements.

Reference comparison can establish provenance, coverage, identity, or model-to-model consistency. Only independent observational evaluation with adequate frozen splits, uncertainty, and established thresholds can support a reality-accuracy claim; the current civil release does not meet that boundary.

---

<a id="简体中文"></a>

# 外部数据、注册与许可

外部数据受机器可读目录、清单与许可条款约束。摘要只能证明内容身份，不能证明许可或科学权威。

## 隔离存储

- BADA 与民航参考数据：`FlightDynamics/Home/Bada381DataFiles/ExternalDataLake/`；由 Git 忽略且不进入发行包。
- UAS 公开证据：`Home.security.user_state_directory()/uas-public-data`，可由私有 `--state-root` 替换。
- 原始与归一化观测：见[观测数据](observation-data.md#简体中文)所述用户状态数据湖。

各存储采用不同许可、清单与运行角色。数据不会因复制到另一存储而获得权威。

## BADA 来源角色与信任

BADA 来源登记 以 `sourceId + family + version` 标识来源，并指定 `runtime-authority`、`reference-only`、`external-oracle` 或 `dummy-only`。只有 `runtime-authority` 可用于模型运行。该角色只表示运行资格，不证明许可、版本证据完整、payload 完整或现实准确。仓库中的 BADA4 与 BADAH 内容只有 pyBADA `DUMMY` fixture，不是真实、完整或生产数据；见 [BADADATAbase 设计](superpowers/specs/2026-07-27-bada-database-design.md#简体中文)。`reference-only` 只支持清单、覆盖、指纹或比较；`external-oracle` 不是真值；`dummy-only` 数据不能支持真实机型声明。

权威来源目录 为 [`external-data-sources.json`](external-data-sources.json)。其中 NASA NATS、KAU-TBOSim、BlueSky 与 Bird Strike 条目均为 `reference-only`；多个仓库未声明许可，且其中捆绑或复制的 BADA 数据 仍受上游限制。本项目数据管理器的 失败关闭策略将未知或缺失许可视为未获授权，并拒绝自动获取、运行时使用、衍生和再分发；实际权利由适用许可和法律决定。仓库许可不会自动覆盖其中的 BADA 数据。

本地许可的 BADA 运行数据继续受适用的 EUROCONTROL 条款约束，不提交、不打包，也不写入验证工件。许可允许的报告只包含逻辑身份、摘要、聚合残差、状态与来源，不包含系数、表格、可恢复输入或本地绝对路径。

## 获取与清单

外部数据管理器只获取允许列表中的普通 Git blob，并拒绝符号链接、子模块、路径逃逸与重叠映射。`GITHUB_TOKEN` 只用于 GitHub API，不写入工件。

```sh
python scripts/manage_external_data.py fetch --project-root . --dry-run
python scripts/manage_external_data.py fetch --project-root . --source nasa-nats
python scripts/manage_external_data.py manifest --project-root .
python scripts/manage_external_data.py verify --project-root .
```

锁定清单 记录固定版本、相对路径、字节数与 SHA-256。当前清单以机器文件为准，不以文档中复制的统计为准。

## 来源登记、目录、解析器与覆盖层

`Home.Data` 提供失败关闭的目录、选择、解析器与不可变描述对象。来源登记定义来源身份与角色；目录描述可选数据集；解析器绑定本地路径；覆盖层只在基础摘要与旧值摘要均匹配时修改允许列表记录。冲突不会被当作自动版本升级。场景选择由 [scenario-v2 schema](../FlightDynamics/Home/Scenarios/schema/scenario-v2.schema.json) 定义。

```sh
PYTHONPATH=FlightDynamics python scripts/validate_bada_data_registry.py --help
PYTHONPATH=FlightDynamics python scripts/validate_performance_references.py --help
PYTHONPATH=FlightDynamics python scripts/validate_pybada_reference.py --help
```

pyBADA 只从调用者批准且 预期提交或源码树摘要 匹配的本地代码执行。除非接入真实 沙箱适配器，进程隔离只提供环境卫生。其跨版本输出属于 外部参照证据，不是正确性判定。

## 公开观测许可

民航观测来源由 [`civil-observation-data-sources.json`](civil-observation-data-sources.json) 约束：ADSBiq 采用 ODbL-1.0，并要求署名 ADSBiq feeder network；固定 Mictronics 目录 采用 ODC-By-1.0。UAS 来源由 [`uas-public-data-sources.json`](uas-public-data-sources.json) 约束。再分发与衍生必须满足链接的许可全文与署名要求。

参考比较可建立来源、覆盖、身份或模型间一致证据。只有具有充分冻结拆分、不确定度和已建立阈值的独立观测评估，才可能支持现实准确性声明；当前民航发布 尚未达到该边界。

# 外部数据、注册与许可

[English](EXTERNAL_DATA.md) | [简体中文](EXTERNAL_DATA.zh-CN.md)

外部数据由机器可读 catalog、manifest 与许可条款约束。Digest 只能证明内容身份，不能证明许可或科学权威。

## 隔离存储

- BADA 与民航参考数据：`FlightDynamics/Home/Bada381DataFiles/ExternalDataLake/`；由 Git 忽略且不进入发行包。
- UAS 公开证据：`Home.security.user_state_directory()/uas-public-data`，可由私有 `--state-root` 替换。
- 原始与归一化观测：见[观测数据](observation-data.zh-CN.md)所述用户状态数据湖。

各存储采用不同许可、manifest 与运行角色。数据不会因复制到另一存储而获得权威。

## BADA 来源角色与信任

BADA registry 以 `sourceId + family + version` 标识来源，并指定 `runtime-authority`、`reference-only`、`external-oracle` 或 `dummy-only`。只有 runtime-authority 可进入模型运行。Reference-only 仅支持清单、覆盖、指纹或比较。External oracle 不是真值。Dummy 数据不能支持真实机型声明。

权威来源 catalog 为 [`external-data-sources.json`](external-data-sources.json)。其中 NASA NATS、KAU-TBOSim、BlueSky 与 Bird Strike 条目均为 reference-only；多个仓库未声明许可，且其中捆绑或复制的 BADA payload 仍受上游限制。本项目数据管理器的 fail-closed 策略将未知或缺失许可视为未获授权，并拒绝自动获取、运行时使用、衍生和再分发；实际权利由适用许可和法律决定。仓库许可不会自动覆盖其中的 BADA 数据。

本地许可 BADA runtime 数据继续受适用的 EUROCONTROL 条款约束，不提交、不打包，也不写入验证 artifact。许可允许的报告只包含逻辑身份、摘要、聚合 residual、状态与来源，不包含系数、表格、可恢复输入或本地绝对路径。

## 获取与 manifest

外部数据管理器只获取 allowlist 中的普通 Git blob，并拒绝符号链接、submodule、路径逃逸与重叠映射。`GITHUB_TOKEN` 只用于 GitHub API，不写入 artifact。

```sh
python scripts/manage_external_data.py fetch --project-root . --dry-run
python scripts/manage_external_data.py fetch --project-root . --source nasa-nats
python scripts/manage_external_data.py manifest --project-root .
python scripts/manage_external_data.py verify --project-root .
```

Lock manifest 记录固定 revision、相对路径、字节数与 SHA-256。当前清单以机器文件为准，不以文档中复制的统计为准。

## Registry、catalog、resolver 与 overlay

`Home.Data` 提供 fail-closed catalog、selection、resolver 与不可变 descriptor。Registry 定义来源身份与角色；catalog 描述可选数据集；resolver 绑定本地路径；overlay 只在基础摘要与旧值摘要均匹配时修改 allowlist 记录。冲突不会被当作自动版本升级。场景选择由 [scenario-v2 schema](../FlightDynamics/Home/Scenarios/schema/scenario-v2.schema.json) 定义。

```sh
PYTHONPATH=FlightDynamics python scripts/validate_bada_data_registry.py --help
PYTHONPATH=FlightDynamics python scripts/validate_performance_references.py --help
PYTHONPATH=FlightDynamics python scripts/validate_pybada_reference.py --help
```

pyBADA 只从调用者批准且 expected commit 或 source-tree digest 匹配的本地代码执行。除非接入真实 sandbox adapter，进程隔离只提供环境卫生。其跨版本输出属于 external-oracle 证据，不是正确性判定。

## 公开观测许可

民航观测来源由 [`civil-observation-data-sources.json`](civil-observation-data-sources.json) 约束：ADSBiq 采用 ODbL-1.0，并要求署名 ADSBiq feeder network；固定 Mictronics catalog 采用 ODC-By-1.0。UAS 来源由 [`uas-public-data-sources.json`](uas-public-data-sources.json) 约束。再分发与衍生必须满足链接的许可全文与署名要求。

参考比较可建立来源、覆盖、身份或模型间一致证据。只有具有充分冻结 split、不确定度和已建立阈值的独立观测评估，才可能支持现实准确性声明；当前民航 release 尚未达到该边界。

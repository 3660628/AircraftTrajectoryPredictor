# 外部数据、注册与许可

> 用途：说明外部数据的来源角色、许可、获取、registry、catalog 与 overlay 边界。适用对象：数据维护者、研究人员和本地部署者。

## 两个隔离的数据湖

- **BADA/民航研究数据湖**：`FlightDynamics/Home/Bada381DataFiles/ExternalDataLake/`，受 Git 忽略且不随发行包分发。
- **UAS 公开证据数据湖**：位于 `Home.security.user_state_directory()/uas-public-data`，可用私有 `--state-root` 覆盖。

两者具有不同许可、目录、manifest 和运行用途。UAS 数据不会自动成为 BADA 权威，BADA 文件也不会进入 UAS 数据湖。

## 来源角色

统一 BADA registry 使用 `sourceId + family + version`，并保留每个来源：

- `runtime-authority`：可进入运行时；
- `reference-only`：只用于清单、覆盖、摘要或比较；
- `external-oracle`：隔离执行的外部实现；
- `dummy-only`：占位数据，不代表真实机型。

NASA NATS、KAU、BlueSky、Bird Strike fork 与 pyBADA 的固定修订、白名单、许可状态和排除项，以 [`external-data-sources.json`](external-data-sources.json) 为权威。UAS 来源以 [`uas-public-data-sources.json`](uas-public-data-sources.json) 为权威。不要在 Markdown 中复制版本和文件统计。

未知或缺失许可不代表允许下载、运行、衍生或再分发。摘要相同只证明内容相同，不改变许可。

## 获取与校验 BADA 参考数据

脚本仅获取声明式白名单中的普通 Git blob，拒绝符号链接、submodule、路径逃逸和重叠映射。`GITHUB_TOKEN` 只用于 GitHub API，不写入产物。

```bash
python scripts/manage_external_data.py fetch --project-root . --dry-run
python scripts/manage_external_data.py fetch --project-root . --source nasa-nats
python scripts/manage_external_data.py manifest --project-root . --dry-run
python scripts/manage_external_data.py manifest --project-root .
python scripts/manage_external_data.py verify --project-root .
```

生成的 lock manifest 记录固定修订、相对路径、字节数与 SHA-256；版本和统计应从该机器文件读取。

## 获取与校验 UAS 公开证据

```bash
python scripts/manage_uas_public_data.py list
python scripts/manage_uas_public_data.py fetch --source crazyflie-firmware
python scripts/manage_uas_public_data.py manifest
python scripts/manage_uas_public_data.py verify
```

`raw/<source>/<revision>/<tree-sha256>` 是内容寻址、只验证不覆盖的原始区。规范化结果和 overlays 应分区保存。未允许下载的来源只保留 lineage。

## Registry、catalog 与 overlay

`Home.Data` 提供 fail-closed `DataCatalog`、显式 `DataSelection`、`DatasetResolver` 和不可变 `DatasetDescriptor`。目录不保存绝对路径；未知许可字段不解释为允许。Scenario v2 用完整 dataset key 和 merge policy 选择数据。

Registry 负责来源身份和角色；catalog 负责统一描述与选择；resolver 绑定本地路径；overlay 只在基础摘要与旧值摘要匹配时修改声明允许的记录。冲突不会按“版本更新”自动覆盖。

机器权威入口：

- BADA registry 输出：`scripts/validate_bada_data_registry.py`
- 外部来源 catalog：[`external-data-sources.json`](external-data-sources.json)
- UAS 来源 catalog：[`uas-public-data-sources.json`](uas-public-data-sources.json)
- Scenario 数据选择：[scenario-v2 schema](../FlightDynamics/Home/Scenarios/schema/scenario-v2.schema.json)

## 可选参考验证

```bash
PYTHONPATH=FlightDynamics python scripts/validate_bada_data_registry.py --help
PYTHONPATH=FlightDynamics python scripts/validate_performance_references.py --help
PYTHONPATH=FlightDynamics python scripts/validate_pybada_reference.py --help
```

参考比较只建立覆盖、指纹或模型间一致证据，不建立现实准确性。

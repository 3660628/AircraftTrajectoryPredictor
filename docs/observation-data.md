[English](#english) | [简体中文](#简体中文)

<a id="english"></a>

# Observation Data

The repository tracks source catalogs and provenance contracts, not raw observations or normalized Parquet. Civil and UAS catalogs are [`civil-observation-data-sources.json`](civil-observation-data-sources.json) and [`uas-public-data-sources.json`](uas-public-data-sources.json). Data is stored under the user-state `observation-data/{raw,normalized}` tree and is excluded from Git, packages, and BADA directories.

## Acquisition and verification

Downloads are explicit opt-in. Catalog entries pin commit/tree/blob or release identifiers, file size, and SHA-256. Downloads enter a same-filesystem temporary location, pass all checks, and then replace the destination atomically. Unknown license, metadata drift, symlink, path traversal, archive expansion, digest mismatch, or storage-cap failure closes the operation.

```sh
PYTHONPATH=FlightDynamics python scripts/manage_observation_data.py list --catalog docs/civil-observation-data-sources.json
PYTHONPATH=FlightDynamics python scripts/manage_observation_data.py fetch --catalog docs/civil-observation-data-sources.json --source adsbiq-2026-06-28
PYTHONPATH=FlightDynamics python scripts/manage_observation_data.py normalize --catalog docs/civil-observation-data-sources.json --source adsbiq-2026-06-28
PYTHONPATH=FlightDynamics python scripts/manage_observation_data.py verify --catalog docs/civil-observation-data-sources.json
```


Catalog selection is command-aware. Civil-only commands (`segment`, `evaluate-civil`, and `civil-statistics`) default to the civil catalog; CrazyPAD commands default to the UAS catalog. The shared commands (`list`, `fetch`, `manifest`, `verify`, and `normalize`) temporarily retain the UAS default for compatibility, emit a deprecation warning on stderr, and include catalog identity in their JSON output. Select a built-in catalog explicitly with `--catalog-family {uas,civil}` or provide a project-root-relative path with `--catalog`; the options are mutually exclusive. A future major release will require explicit catalog selection for shared commands.

The default lake cap is 2 GiB. `AIRCRAFT_TRAJECTORY_OBSERVATION_LAKE_CAP_BYTES` or `--lake-cap-bytes` can set an explicit higher limit. Capacity checks occur before and after writing and do not delete existing evidence on failure.

## ADSBiq normalization

ADSBiq files are sparse state diffs ordered by `(hex, ts)`. A snapshot resets one aircraft's state; null in a diff means unchanged; removal ends that state. Rows at equal timestamps retain stable source order, with the later ordinal authoritative. State never crosses aircraft identifiers.

Normalization writes atomic, content-addressed `tracks.parquet` and `metadata.json` using the [`adsbiq-normalized-v2`](../FlightDynamics/Home/Validation/schema/adsbiq-normalized-v2.schema.json) contract. Time is UTC, position is WGS84 degrees, speed is knots, and vertical rate is ft/min. Barometric pressure altitude and geometric altitude remain separate. Unknown geometric datum remains unknown. Quality fields and source class are preserved; malformed schema, non-UTC time, disorder, impossible values, or raw digest mismatch fail closed.

Dataset-scoped SHA-256 groups are pseudonymous but not strong anonymization. Shared derivatives require `--salt-file` and `--salt-id` for HMAC-SHA256. The salt is private; metadata records only a non-secret salt identifier and key fingerprint. Callsigns are dropped.

## Licenses and attribution

ADSBiq catalog entries declare ODbL-1.0, attribution to the “ADSBiq feeder network,” and permitted access, runtime use, derivation, and redistribution. These permissions do not waive ODbL attribution, share-alike, notice, or database obligations. The pinned Mictronics aircraft catalog is ODC-By-1.0 and requires attribution to its contributors. Catalog fields and linked license text are authoritative; unknown or missing terms mean no permission.

CrazyPAD is MIT-licensed and requires the attribution recorded in the UAS catalog. Motor/PWM channels remain dimensionless raw values; unknown controller channels retain source-unit-unknown semantics. Availability of a direct-observational dataset does not automatically validate a model.

## Local checks

```sh
.venv/bin/pytest -m "local_raw and adsbiq" tests/test_adsbiq_reconstruction.py
PYTHONPATH=FlightDynamics .venv/bin/python scripts/manage_observation_data.py normalize --catalog docs/civil-observation-data-sources.json --source adsbiq-2026-06-28
```

Raw and normalized assets remain outside pull requests. Only permitted aggregate provenance and validation results may be published.

## Nightly trusted artifacts

The nightly producer accepts only a pinned catalog source ID; arbitrary download URLs are not workflow inputs. Catalog sources declare an HTTPS host allowlist, immutable provenance, SHA-256, byte size, media type, and license permissions. Acquisition alone is recorded as insufficient and cannot set `validated`; the producer must normalize, segment, replay, and recompute statistics before publishing an aggregate bundle. Raw licensed observations are never uploaded.

Producer and consumer are separate workflows. The consumer selects an exact repository, run ID, head SHA, and top-level bundle SHA-256, verifies GitHub artifact attestation, and then recomputes every internal file digest. A manifest-authored identity or digest is not a signature and cannot override these external inputs.


---

<a id="简体中文"></a>

# 观测数据

仓库跟踪来源目录与来源契约，不跟踪原始观测或归一化 Parquet。民航与 UAS 目录 分别为 [`civil-observation-data-sources.json`](civil-observation-data-sources.json) 和 [`uas-public-data-sources.json`](uas-public-data-sources.json)。数据存放在用户状态目录的 `observation-data/{raw,normalized}`，不进入 Git、发行包或 BADA 目录。

## 获取与校验

下载必须由用户明确启用。目录条目固定提交、树、数据块或发布标识、文件大小与 SHA-256。下载先写入同文件系统临时位置，通过全部检查后再原子替换。许可未知、元数据漂移、符号链接、路径逃逸、归档膨胀、摘要不符或容量超限都会使操作失败并保持关闭状态。

```sh
PYTHONPATH=FlightDynamics python scripts/manage_observation_data.py list --catalog docs/civil-observation-data-sources.json
PYTHONPATH=FlightDynamics python scripts/manage_observation_data.py fetch --catalog docs/civil-observation-data-sources.json --source adsbiq-2026-06-28
PYTHONPATH=FlightDynamics python scripts/manage_observation_data.py normalize --catalog docs/civil-observation-data-sources.json --source adsbiq-2026-06-28
PYTHONPATH=FlightDynamics python scripts/manage_observation_data.py verify --catalog docs/civil-observation-data-sources.json
```


目录选择会感知命令。仅民航命令（`segment`、`evaluate-civil` 和 `civil-statistics`）默认使用民航目录；CrazyPAD 命令默认使用 UAS 目录。共享命令（`list`、`fetch`、`manifest`、`verify` 和 `normalize`）为兼容性暂时保留 UAS 默认值，同时在 stderr 输出弃用警告，并在 JSON 输出中包含目录身份。可用 `--catalog-family {uas,civil}` 显式选择内置目录，也可用 `--catalog` 提供相对于项目根目录的路径；两者互斥。下一主版本将要求共享命令显式选择目录。

数据湖默认上限为 2 GiB。可通过 `AIRCRAFT_TRAJECTORY_OBSERVATION_LAKE_CAP_BYTES` 或 `--lake-cap-bytes` 显式设置更高限制。写前与写后均检查容量；失败时不删除既有证据。

## ADSBiq 归一化

ADSBiq 文件是按 `(hex, ts)` 排序的稀疏状态差分。Snapshot 重置单架飞机状态；差分中的空值 表示未变化；移除标记结束该状态。相同时间戳保持稳定来源顺序，后一个序号为准。不同飞机标识之间不共享状态。

归一化按 [`adsbiq-normalized-v2`](../FlightDynamics/Home/Validation/schema/adsbiq-normalized-v2.schema.json) 契约原子写入内容寻址的 `tracks.parquet` 与 `metadata.json`。时间为 UTC，位置为 WGS84 度，速度为 knots，垂直率为 ft/min。气压压力高度与几何高度保持分离；未知几何高度基准仍为未知。质量字段与来源类别被保留；数据结构不符、非 UTC、乱序、不可能数值或原始数据摘要不符均失败关闭。

数据集范围的 SHA-256 飞机组只是假名，不是强匿名。共享派生数据必须通过 `--salt-file` 与 `--salt-id` 使用 HMAC-SHA256。盐值保持私有；元数据只记录非秘密盐值标识与密钥指纹。呼号会被删除。

## 许可与署名

ADSBiq 目录 声明 ODbL-1.0、署名 “ADSBiq feeder network”，并允许访问、运行、衍生与再分发。这些许可不免除 ODbL 的署名、相同方式共享、通知或数据库义务。固定的 Mictronics aircraft catalog 采用 ODC-By-1.0，要求署名其贡献者。应以 catalog 字段和链接的许可全文为准；未知或缺失条款表示没有许可。

CrazyPAD 采用 MIT 许可，署名要求以 UAS 目录 为准。电机/PWM 通道只保留无量纲原值；未知 控制器通道保留 source-unit-unknown 语义。直接观测数据可用不自动证明模型有效。

## 本地检查

```sh
.venv/bin/pytest -m "local_raw and adsbiq" tests/test_adsbiq_reconstruction.py
PYTHONPATH=FlightDynamics .venv/bin/python scripts/manage_observation_data.py normalize --catalog docs/civil-observation-data-sources.json --source adsbiq-2026-06-28
```

原始与归一化资产均保留在 拉取请求之外。只允许发布许可允许的聚合来源与验证结果。

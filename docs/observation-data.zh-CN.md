# 观测数据

[English](observation-data.md) | [简体中文](observation-data.zh-CN.md)

仓库跟踪来源 catalog 与 provenance 契约，不跟踪原始观测或归一化 Parquet。民航与 UAS catalog 分别为 [`civil-observation-data-sources.json`](civil-observation-data-sources.json) 和 [`uas-public-data-sources.json`](uas-public-data-sources.json)。数据存放在用户状态目录的 `observation-data/{raw,normalized}`，不进入 Git、发行包或 BADA 目录。

## 获取与校验

下载必须显式 opt-in。Catalog 条目固定 commit/tree/blob 或 release identity、文件大小与 SHA-256。下载先写入同文件系统临时位置，通过全部检查后再原子替换。许可未知、元数据漂移、符号链接、路径逃逸、归档膨胀、摘要不符或容量超限都会失败关闭。

```sh
PYTHONPATH=FlightDynamics python scripts/manage_observation_data.py list --catalog docs/civil-observation-data-sources.json
PYTHONPATH=FlightDynamics python scripts/manage_observation_data.py fetch --catalog docs/civil-observation-data-sources.json --source adsbiq-2026-06-28
PYTHONPATH=FlightDynamics python scripts/manage_observation_data.py normalize --catalog docs/civil-observation-data-sources.json --source adsbiq-2026-06-28
PYTHONPATH=FlightDynamics python scripts/manage_observation_data.py verify --catalog docs/civil-observation-data-sources.json
```

数据湖默认上限为 2 GiB。可通过 `AIRCRAFT_TRAJECTORY_OBSERVATION_LAKE_CAP_BYTES` 或 `--lake-cap-bytes` 显式设置更高限制。写前与写后均检查容量；失败时不删除既有证据。

## ADSBiq 归一化

ADSBiq 文件是按 `(hex, ts)` 排序的稀疏状态 diff。Snapshot 重置单架飞机状态；diff 中的 null 表示未变化；removed 结束该状态。相同时间戳保持稳定来源顺序，后一个 ordinal 权威。不同飞机标识之间不共享状态。

归一化按 [`adsbiq-normalized-v2`](../FlightDynamics/Home/Validation/schema/adsbiq-normalized-v2.schema.json) 契约原子写入内容寻址的 `tracks.parquet` 与 `metadata.json`。时间为 UTC，位置为 WGS84 度，速度为 knots，垂直率为 ft/min。气压压力高度与几何高度保持分离；未知几何 datum 仍为未知。质量字段与来源类别被保留；schema 损坏、非 UTC、乱序、不可能数值或 raw digest 不符均失败关闭。

Dataset-scoped SHA-256 飞机组只是假名，不是强匿名。共享派生数据必须通过 `--salt-file` 与 `--salt-id` 使用 HMAC-SHA256。Salt 保持私有；metadata 只记录非秘密 salt ID 与 key fingerprint。Callsign 被删除。

## 许可与署名

ADSBiq catalog 声明 ODbL-1.0、署名 “ADSBiq feeder network”，并允许访问、运行、衍生与再分发。这些许可不免除 ODbL 的署名、相同方式共享、通知或数据库义务。固定的 Mictronics aircraft catalog 采用 ODC-By-1.0，要求署名其贡献者。应以 catalog 字段和链接的许可全文为准；未知或缺失条款表示没有许可。

CrazyPAD 采用 MIT 许可，署名要求以 UAS catalog 为准。Motor/PWM 通道只保留无量纲原值；未知 controller 通道保留 source-unit-unknown 语义。Direct-observational 数据可用不自动证明模型有效。

## 本地检查

```sh
.venv/bin/pytest -m "local_raw and adsbiq" tests/test_adsbiq_reconstruction.py
PYTHONPATH=FlightDynamics .venv/bin/python scripts/manage_observation_data.py normalize --catalog docs/civil-observation-data-sources.json --source adsbiq-2026-06-28
```

原始与归一化资产均保留在 PR 外。只允许发布许可允许的聚合来源与验证结果。

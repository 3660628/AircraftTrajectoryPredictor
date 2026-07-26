# 真实观测数据

仓库只跟踪两个严格校验的目录：`uas-public-data-sources.json`（UAS）和
`civil-observation-data-sources.json`（民航）。原始文件、归一化 Parquet 和严格 JSON provenance 写入用户状态目录
`observation-data/{raw,normalized}`，不进入 Git、源码包或 BADA 目录。容量策略默认上限为 2 GiB；可通过环境变量 `AIRCRAFT_TRAJECTORY_OBSERVATION_LAKE_CAP_BYTES`
或 CLI `--lake-cap-bytes` 覆盖，显式配置更高值时允许超过 2 GiB。

```bash
PYTHONPATH=FlightDynamics python scripts/manage_observation_data.py list \
  --catalog docs/uas-public-data-sources.json
PYTHONPATH=FlightDynamics python scripts/manage_observation_data.py fetch \
  --catalog docs/uas-public-data-sources.json --source crazypad-observations
PYTHONPATH=FlightDynamics python scripts/manage_observation_data.py normalize-crazypad \
  --catalog docs/uas-public-data-sources.json --source crazypad-observations
# An explicit output remains available for one-off decoding:
PYTHONPATH=FlightDynamics python scripts/manage_observation_data.py decode-crazypad \
  --catalog docs/uas-public-data-sources.json --source crazypad-observations \
  --decode-output "$HOME/.cache/crazypad-normalized-$(date +%s)"
PYTHONPATH=FlightDynamics python scripts/manage_observation_data.py fetch \
  --catalog docs/civil-observation-data-sources.json --source adsbiq-2026-06-28
PYTHONPATH=FlightDynamics python scripts/manage_observation_data.py normalize \
  --catalog docs/civil-observation-data-sources.json --source adsbiq-2026-06-28
PYTHONPATH=FlightDynamics python scripts/manage_observation_data.py verify \
  --catalog docs/civil-observation-data-sources.json
```

下载是显式 opt-in。GitHub 仓库文件固定 commit/tree/blob/size/SHA-256；release 资产固定
release ID、tag、asset ID、size 和 SHA-256。下载先进入同文件系统的临时目录/文件，完整校验后
原子替换并保存 receipt。许可未知、元数据漂移、符号链接、归档炸弹或任何大小上限失败时均拒绝。

CrazyPAD allowlist 保留完整 controller/motor binary runs、固定 E8/E9 controller/motor 配置、
`collect_data.py`、上游解码器证据、README 和 MIT LICENSE，排除照片。下载的 Python 仅作证据，
永不执行或动态导入。`normalize-crazypad` 严格流式解码全部日志，并把 zstd Parquet、严格 metadata 和紧凑 receipts
原子写入持久、内容寻址的数据湖；`decode-crazypad` 必须显式给出 `--decode-output`，用于额外的一次性输出。
写前做最坏情况估算与磁盘空间检查，写后再次核验实际 lake 容量；任何检查失败都不会删除既有 civil 或其他证据。
ADSBiq 文件是按 `(hex, ts)` 排序的稀疏状态 diff。默认 `normalize` 使用 PyArrow row batches 流式重建：
`snapshot` 重置飞机状态但不会单独切分航段；普通行的 null 表示字段未变化；`removed` 结束状态，之后的 diff 在新 snapshot
前会被拒绝。输入必须已按 `(hex, ts)` 排序；相同时间戳以稳定原始行序审计，后序行权威。不同 hex
状态完全隔离。`--metadata-only` 保留旧的只扫描元数据行为。

输出为内容寻址目录中的原子 `tracks.parquet` 与 `metadata.json`，raw 不修改。契约为
`adsbiq-normalized-v1`（`FlightDynamics/Home/Validation/schema/adsbiq-normalized-v1.schema.json`）：时间为 UTC，
经纬度为 WGS84 度，速度为 knots、垂直率为 ft/min；`alt_baro` 保留 ADS-B pressure-altitude，
`alt_geom` 保留上游 geometric altitude（上游明确时为 WGS84，否则 datum unknown），两者不互相替换。
NIC/NAC/SIL/source 均保留，并将 ADS-B、MLAT 与其他来源分层。长 gap、位置跳变及坐标、速度、高度率
异常写入质量 flags；损坏 schema、非 UTC、乱序输入或 raw digest 不符均失败关闭。

默认飞机组 ID 是 dataset-scoped SHA-256：不可直接反推出 hex，但不属于隐私强匿名。生产共享衍生数据时，
应使用 `--salt-file` 与 `--salt-id` 启用 HMAC-SHA256；salt 文件内容永不进入 artifact，metadata 只记录
非秘密 `salt_id`。callsign 默认丢弃。无需 raw 的下游流程只读取 normalized 内容寻址目录即可。跨日期 `segment` 必须显式提供 `--expected-key-fingerprint` 与 `--expected-salt-id`，或提供受信的 `--normalization-receipt`；fingerprint 与 salt ID 可进入聚合 provenance，但 HMAC salt 只能通过私有 `--salt-file` 输入，绝不记录或打印。单 artifact 调用无需这些 trust 参数，`--segment-after-normalize` 也接受同一组安全参数。
任何下载或重建成功都只是 direct-observational 数据可用性，不能自动产生模型验证 pass。

许可与署名：CrazyPAD 为 MIT，署名 Masalimov、Muslimov、Kozlov、Munasypov 并引用
Data 2024, 9, 79；ADSBiq 为 ODbL-1.0，署名 “ADSBiq feeder network”。再分发数据库或衍生数据库
时必须遵守对应许可全文。


本地真实数据验证（不进入 PR）：

```bash
.venv/bin/pytest -m "local_raw and adsbiq" tests/test_adsbiq_reconstruction.py
PYTHONPATH=FlightDynamics .venv/bin/python scripts/manage_observation_data.py normalize \
  --catalog docs/civil-observation-data-sources.json --source adsbiq-2026-06-28
```


## CrazyPAD 科学契约

解码器仅接受 little-endian `BC`、v1/v2（生产数据强制 v2）、有界 NUL UTF-8 header、
`B/b/H/h/I/i/f/e` 字段、冻结的六种字段集合以及精确 payload/CRC32。未知 event、重复
ID/name/variable、截断、尾随字节、NaN/Inf 与事件内时间倒退均失败关闭。时间保留原始微秒和
每事件相对秒；它是设备启动后的单调时钟，不是 UTC。配置期望 fixedFrequency 100 Hz，但报告使用
实测 interval/rate/duration/dropout/duplicate/range/constant/saturation，绝不修值。

字段语义只按证据转换：`stateEstimate` position/velocity 为室内 ENU estimator（m、m/s）；
acceleration 从 g 转 m/s²，且 `stateEstimate.az` 已去重力；roll/yaw 从 degree 转 rad；vbat mV
转 V。motor/pwm 只保留 `dimensionless_uint` 原值，不解释成 RPM、电流、功率或推力。
`controller.*` 证据不足的通道均为 source-unit unknown raw，禁止进入 physics metrics。
这些 estimator response 可支持 `flight_response_observational`，但不是真值精度证据。

条件目录被固定为 60 个 digest identity，并结构化标注 normal/cut/tape/added/suspended weight、
severity 和 motor/propeller。原 Unicode label 不打印。固定 collect script URI 仅能支持 E8/E9
public vehicle label；battery/session/day 仍 unknown，log index 绝不是日期或 battery。每个 raw 文件
按 source path/blob/digest 独立成 run；controller/motor 没有可证配对规则，因此不自动配对。
Split 固定为 E8 identification、E9 release、development empty；同 run/raw parent/vehicle 不跨 split，
但未知 battery/session 意味着完整独立验证仍 insufficient，最高声明仅 conditional-on-E9。

`fault_detection_validation` 只允许冻结 split 上 nominal-vs-defect 的可观察特征/分类，不升级 physics；
`full_6dof` 仍需直接 prop_motor+battery+flight，当前不足。需要不可观察 command semantics 或完整初态的
开环 plant 标为 typed unsupported；teacher-forced 不能 pass；闭环仅在 `truth_in_loop=false` 时可评估。

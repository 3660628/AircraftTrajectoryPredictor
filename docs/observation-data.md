# 真实观测数据

仓库只跟踪两个严格校验的目录：`uas-public-data-sources.json`（UAS）和
`civil-observation-data-sources.json`（民航）。原始文件和归一化元数据写入用户状态目录
`observation-data/{raw,normalized}`，不进入 Git、源码包或 BADA 目录。两者合计硬上限为
`1,000,000,000` bytes。

```bash
PYTHONPATH=FlightDynamics python scripts/manage_observation_data.py list \
  --catalog docs/uas-public-data-sources.json
PYTHONPATH=FlightDynamics python scripts/manage_observation_data.py fetch \
  --catalog docs/uas-public-data-sources.json --source crazypad-observations
PYTHONPATH=FlightDynamics python scripts/manage_observation_data.py normalize \
  --catalog docs/uas-public-data-sources.json --source crazypad-observations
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

CrazyPAD allowlist 保留完整的 controller/motor binary runs、上游解码脚本、README 和 MIT
LICENSE，排除照片。归一化仅写 binary inventory；当前不声称解码器成熟，也不伪造解码结果。
ADSBiq 文件是按 `(hex, ts)` 排序的稀疏状态 diff：snapshot 重置状态，普通行的 null 表示字段未变化，
按飞机前向填充，removed 表示离开覆盖。若安装 `pyarrow`，归一化只写 schema、行数、时间范围、
来源计数和 missingness，不复制 Parquet。任何下载成功都只是 direct-observational 数据可用性，不能自动
产生模型验证 pass。

许可与署名：CrazyPAD 为 MIT，署名 Masalimov、Muslimov、Kozlov、Munasypov 并引用
Data 2024, 9, 79；ADSBiq 为 ODbL-1.0，署名 “ADSBiq feeder network”。再分发数据库或衍生数据库
时必须遵守对应许可全文。

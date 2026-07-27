# 环境数据来源与许可

[English](DATA_LICENSE.md) | [简体中文](DATA_LICENSE.zh-CN.md)

> 范围：随包导航数据的权威合规说明。

## 随包文件

- `Airports.csv` 是 OpenFlights airport database 的历史副本。OpenFlights 以 Open Database License（ODbL）发布该数据库；署名和条款见 <https://openflights.org/data.php>。
- `RunWays.csv` 是源自 OurAirports `runways.csv` 的本地副本。
- `WayPoints.csv` 沿用历史文件名，内容源自 OurAirports `navaids.csv`。

OurAirports 声明其可下载数据属于 public domain；来源说明和当前条款见 <https://ourairports.com/data/>。再分发数据库或派生数据库时，使用者必须评估并保留所有适用的署名、通知和数据库权利义务，包括适用于 OpenFlights 衍生文件的 ODbL 义务。

## 外部数据

项目不分发第三方 route-fix supplement。拥有适当权利的调用者可通过 `WayPointsDatabase(..., supplemental_path=...)` 注入兼容 CSV。外部 BADA、天气、地形、障碍物、空域和 UAS 观测数据继续适用原始许可。由本软件加载、规范化、用于校准或引用，不会授予再分发权，也不会改变其条款。

不得仅因本地测试可读取数据，就将许可受限或访问受控数据提交到仓库。原始资产应位于可分发包路径之外；应记录来源和版本，并在支持时将许可元数据写入 dataset descriptor 和运行清单。

## 适用性与证据限制

随包导航文件用于软件测试、研究和轨迹示例。它们不是认证航空信息，不保证完整性、时效性、位置精度或适合运行导航。解析器通过或航路计算成功只验证软件行为，不验证记录的物理或运行真实性。

获取、存储和隔离规则见 [`docs/EXTERNAL_DATA.md`](../../../docs/EXTERNAL_DATA.zh-CN.md)。

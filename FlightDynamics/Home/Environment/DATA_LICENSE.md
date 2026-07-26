# 环境数据来源与许可

> 用途：作为随包环境数据的合规权威说明。适用对象：使用、修改或再分发导航数据的人员。

## 随包数据

- `Airports.csv`：历史 OpenFlights airport database。OpenFlights 按 Open Database License（ODbL）发布；署名与条款见 <https://openflights.org/data.php>。
- `RunWays.csv`：OurAirports `runways.csv` 的本地副本。
- `WayPoints.csv`：文件名沿用历史命名，内容来源于 OurAirports `navaids.csv`。

OurAirports 将其下载数据声明为 public domain；来源与说明见 <https://ourairports.com/data/>。

## 外部补充

项目不再分发第三方 route-fix supplement。调用者可在拥有适当许可时，通过 `WayPointsDatabase(..., supplemental_path=...)` 注入兼容 CSV。外部 BADA、天气、地形、障碍物和空域数据适用各自许可，不因接入本项目而改变。

## 使用限制

这些数据只用于软件测试、研究和轨迹示例。它们不是认证航空信息，不保证完整、及时或适合真实导航。再分发时必须保留适用的署名、许可和数据库权利说明。

外部数据的获取与隔离规则见 [`docs/EXTERNAL_DATA.md`](../../../docs/EXTERNAL_DATA.md)。

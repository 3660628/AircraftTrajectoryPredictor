[English](#english) | [简体中文](#简体中文)

<a id="english"></a>

# Environment Data Sources and Licenses

## Bundled files

- `Airports.csv` is a historical copy of the OpenFlights airport database. OpenFlights publishes the database under the Open Database License (ODbL); attribution and terms are available at <https://openflights.org/data.php>.
- `RunWays.csv` is a local copy derived from OurAirports `runways.csv`.
- `WayPoints.csv` retains a historical filename and contains data derived from OurAirports `navaids.csv`.

OurAirports states that its downloadable data are public domain. Source information and current terms are available at <https://ourairports.com/data/>. Users who redistribute a database or a derived database must evaluate and preserve all applicable attribution, notice, and database-right obligations, including the ODbL obligations that apply to the OpenFlights-derived file.

## External data

The project does not distribute a third-party route-fix supplement. A caller with appropriate rights may inject a compatible CSV through `WayPointsDatabase(..., supplemental_path=...)`. External BADA, weather, terrain, obstacle, airspace, and observational UAS data retain their original licenses. Loading, normalizing, calibrating against, or referencing them from this software does not grant redistribution rights or change their terms.

Do not commit licensed or access-controlled datasets merely because a local test can read them. Keep raw assets outside distributable package paths, record source and version, and include license metadata in dataset descriptors and run manifests where supported.

## Fitness and evidence limits

Bundled navigation files support software tests, research, and trajectory examples. They are not certified aeronautical information and carry no guarantee of completeness, currency, positional accuracy, or fitness for operational navigation. A parser pass or successful route calculation verifies software behavior only; it does not validate the physical or operational truth of the records.

See [`docs/EXTERNAL_DATA.md`](../../../docs/EXTERNAL_DATA.md) for acquisition, storage, and isolation rules.

---

<a id="简体中文"></a>

# 环境数据来源与许可

## 随包文件

- `Airports.csv` 是 OpenFlights 机场数据库的历史副本。OpenFlights 以 Open Database License（ODbL）发布该数据库；署名和条款见 <https://openflights.org/data.php>。
- `RunWays.csv` 是源自 OurAirports `runways.csv` 的本地副本。
- `WayPoints.csv` 沿用历史文件名，内容源自 OurAirports `navaids.csv`。

OurAirports 声明其可下载数据属于公有领域；来源说明和当前条款见 <https://ourairports.com/data/>。再分发数据库或派生数据库时，使用者必须评估并保留所有适用的署名、通知和数据库权利义务，包括适用于 OpenFlights 衍生文件的 ODbL 义务。

## 外部数据

项目不分发第三方航路点补充数据。拥有适当权利的调用者可通过 `WayPointsDatabase(..., supplemental_path=...)` 注入兼容 CSV。外部 BADA、天气、地形、障碍物、空域和 UAS 观测数据继续适用原始许可。由本软件加载、规范化、用于校准或引用，不会授予再分发权，也不会改变其条款。

不得仅因本地测试可读取数据，就将许可受限或访问受控数据提交到仓库。原始资产应位于可分发包路径之外；应记录来源和版本，并在支持时将许可元数据写入数据集描述符和运行清单。

## 适用性与证据限制

随包导航文件用于软件测试、研究和轨迹示例。它们不是经认证的航空信息，不保证完整性、时效性、位置精度，也不保证适用于运行导航。解析器通过或航路计算成功只验证软件行为，不验证记录的物理或运行真实性。

获取、存储和隔离规则见 [`docs/EXTERNAL_DATA.md`](../../../docs/EXTERNAL_DATA.md#简体中文)。

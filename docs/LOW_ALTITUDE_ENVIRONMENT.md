# 低空环境数据契约

> 用途：说明低空地形、障碍物、空域和近地风的空间与运行时边界。适用对象：UAS 场景作者、provider 实现者和结果解释者。

## 坐标与高度

- 水平输出使用 WGS84；本地动力学使用 ENU。
- `ScenarioAnchor` 明确纬度、经度、正高和 geoid offset，并据此转换 WGS84/ECEF/ENU。
- 轨迹高度输出为 orthometric MSL；地形净空和风测量高度使用 AGL。
- `SpatialReference` 明确 CRS、轴序、经度约定、垂直参考、datum/geoid、单位、覆盖、分辨率、精度和 nodata。

不要混用 ellipsoidal、orthometric、pressure altitude 或 AGL。Anchor 的高度语义和数据垂直 datum 必须一致。

## Provider 边界

运行时 provider 通过验证后的数据绑定构建，地形、障碍物、空域和近地风保持独立：

- 地形 provider 返回 MSL 高程与精度；越界或插值触及 nodata 时失败。
- 障碍物 provider 负责空间查询，不替代地形。
- 空域 provider 保留水平几何、上下限参考和有效时段。
- 近地风与民航压力层天气分离；均值、观测修正和冻结 gust 只组合一次。

发行包只包含小型 `synthetic_dem_v1.json` 插值 fixture。真实 DEM 必须由本地数据绑定提供；GeoTIFF/COG 读取需安装 `.[terrain]`。

## Fail-closed 规则

`terrain`、`obstacles` 或 `airspace` 的运行时权威若缺少明确水平 CRS 或已知垂直 datum，会被拒绝。未知许可、越界、nodata、非法几何或无法加载的绑定也不会静默降级为真实数据。

未选择低空数据的 legacy provider 会显式使用 `terrain:synthetic-flat-legacy-v1`。这只是兼容平面，不是现实地形。

## Manifest

运行 manifest 应记录 provider/data selection、坐标系、单位、anchor、风、地形来源和边界/缺测策略。消费者应以运行 manifest 和机器 dataset descriptor 为准，不从图表或文件名猜测 datum、CRS 或来源。

相关契约见 [`Home.Data.spatial`](../FlightDynamics/Home/Data/spatial.py)、[Scenario v2 schema](../FlightDynamics/Home/Scenarios/schema/scenario-v2.schema.json) 和 [外部数据](EXTERNAL_DATA.md)。

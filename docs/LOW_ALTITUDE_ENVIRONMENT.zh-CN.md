# 低空环境数据契约

[English](LOW_ALTITUDE_ENVIRONMENT.md) | [简体中文](LOW_ALTITUDE_ENVIRONMENT.zh-CN.md)

> 范围：地形、障碍物、空域和近地风的空间、来源、运行与许可边界。

## 坐标与垂直参考

水平大地坐标输出使用 WGS 84，本地动力学使用 ENU。`ScenarioAnchor` 声明纬度、经度、正高和 geoid offset，用于 WGS84/ECEF/ENU 转换。轨迹高度输出为 orthometric MSL；地形净空和风测量高度使用 AGL。

`SpatialReference` 记录 CRS、轴序、经度约定、垂直参考、datum/geoid、单位、覆盖范围、分辨率、精度和 nodata 策略。Ellipsoidal height、orthometric height、pressure altitude 与 AGL 是不同量。场景 anchor 与数据集必须具有兼容的垂直语义。

## Provider 边界

经验证的数据绑定构建相互独立的 provider：

- terrain 返回 MSL 高程与精度，并拒绝越界或依赖 nodata 的插值；
- obstacles 提供空间查询，不能替代 terrain；
- airspace 保留水平几何、上下限参考语义和有效时段；
- near-surface wind 与民航 pressure-level weather 分离，mean wind、observational correction 和 frozen gust 只组合一次。

发行物只包含小型 [`synthetic_dem_v1.json`](../FlightDynamics/Home/Environment/terrain/data/synthetic_dem_v1.json) 插值夹具。它验证软件行为，不代表真实地形。真实 DEM 需要本地数据绑定；GeoTIFF/COG 支持需要 `terrain` 可选依赖。

## Fail-closed 行为

缺少显式水平 CRS 或已知垂直 datum 的权威 terrain、obstacle 或 airspace 数据会被拒绝。未知许可、非法几何、越界查询、nodata 和无法加载的绑定不会静默变成真实数据。未选择低空数据的 legacy 运行使用 `terrain:synthetic-flat-legacy-v1`，这是无地形真实性结论的显式兼容平面。

## 清单、证据与许可

运行清单应记录 provider 与 dataset 选择、坐标、单位、anchor、风与地形来源，以及边界和缺测策略。使用者必须依据清单和机器 dataset descriptor，不得从图表或文件名推测 datum、CRS、provenance 或 license。

合成环境夹具支持契约与数值测试。观测天气或测绘空间数据只能在其记录的时间、位置、分辨率、精度和许可范围内支持验证。校准或偏差修正不会把不完整数据转换为经过独立验证的环境真值。

核心空间契约为 [`Home.Data.spatial`](../FlightDynamics/Home/Data/spatial.py)，场景契约为 [`scenario-v2.schema.json`](../FlightDynamics/Home/Scenarios/schema/scenario-v2.schema.json)。获取与隔离规则见 [外部数据](EXTERNAL_DATA.zh-CN.md)，随包导航数据条款见 [环境数据许可](../FlightDynamics/Home/Environment/DATA_LICENSE.zh-CN.md)。

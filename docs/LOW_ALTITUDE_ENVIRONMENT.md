[English](#english) | [简体中文](#简体中文)

<a id="english"></a>

# Low-Altitude Environment Data Contract

## Coordinates and vertical references

Horizontal geodetic output uses WGS 84; local dynamics use ENU. `ScenarioAnchor` states latitude, longitude, orthometric height, and geoid offset for WGS84/ECEF/ENU conversion. Trajectory altitude output is orthometric MSL; terrain clearance and wind measurement height use AGL.

`SpatialReference` records CRS, axis order, longitude convention, vertical reference, datum/geoid, units, coverage, resolution, accuracy, and nodata policy. Ellipsoidal height, orthometric height, pressure altitude, and AGL are distinct quantities. A scenario anchor and a dataset must have compatible vertical semantics.

## Provider boundaries

Validated bindings keep the providers independent:

- terrain returns MSL elevation and accuracy and rejects out-of-coverage or nodata-dependent interpolation;
- obstacles support spatial queries and do not replace terrain;
- airspace preserves horizontal geometry, lower and upper reference semantics, and effective time;
- near-surface wind remains separate from civil pressure-level weather; mean wind, observational correction, and frozen gust are composed once.

The distribution includes only the small [`synthetic_dem_v1.json`](../FlightDynamics/Home/Environment/terrain/data/synthetic_dem_v1.json) interpolation fixture. It verifies software behavior, not real terrain. Real DEM access requires a local data binding; GeoTIFF/COG support requires the `terrain` optional dependency.

## Fail-closed behavior

Authoritative terrain, obstacle, or airspace data without an explicit horizontal CRS and known vertical datum are rejected. Unknown licensing, invalid geometry, out-of-coverage queries, nodata, and unloadable bindings do not silently become real data. A legacy run without selected low-altitude data uses `terrain:synthetic-flat-legacy-v1`, an explicit compatibility plane with no terrain-realism claim.

## Manifests, evidence, and licensing

A run manifest should record the selected providers and datasets, coordinates, units, anchor, wind and terrain sources, and boundary and missing-data policies. Consumers must use the manifest and machine dataset descriptor rather than infer datum, CRS, provenance, or license from plots and filenames.

Synthetic environment fixtures support contract and numerical tests. Observational weather or surveyed spatial data can support validation only within their recorded time, location, resolution, accuracy, and license. Calibration or bias correction does not convert an incomplete dataset into independently validated environmental truth.

The core spatial contract is [`Home.Data.spatial`](../FlightDynamics/Home/Data/spatial.py); the scenario contract is [`scenario-v2.schema.json`](../FlightDynamics/Home/Scenarios/schema/scenario-v2.schema.json). Acquisition and isolation rules are in [External Data](EXTERNAL_DATA.md), and bundled navigation-data terms are in [Environment Data License](../FlightDynamics/Home/Environment/DATA_LICENSE.md).

---

<a id="简体中文"></a>

# 低空环境数据契约

## 坐标与垂直参考

水平大地坐标输出使用 WGS 84，本地动力学使用东-北-天（ENU）坐标系。`ScenarioAnchor` 声明纬度、经度、正高和大地水准面偏移，用于 WGS84/ECEF/ENU 转换。轨迹高度输出为正高（MSL）；地形净空和风测量高度使用离地高度（AGL）。

`SpatialReference` 记录坐标参考系（CRS）、轴序、经度约定、垂直参考、基准面或大地水准面、单位、覆盖范围、分辨率、精度和无数据值策略。椭球高、正高、气压高度与离地高度是不同的量。场景锚点与数据集的垂直语义必须兼容。

## 数据提供器边界

经验证的绑定保持各数据提供器相互独立：

- 地形提供器返回 MSL 高程与精度，并拒绝越界查询或依赖无数据值的插值；
- 障碍物提供器支持空间查询，但不能替代地形；
- 空域提供器保留水平几何、上下限参考语义和有效时段；
- 近地风与民航气压层天气分离；平均风、观测修正和冻结阵风只组合一次。

发行物只包含小型 [`synthetic_dem_v1.json`](../FlightDynamics/Home/Environment/terrain/data/synthetic_dem_v1.json) 插值夹具。它验证软件行为，不代表真实地形。真实 DEM 需要本地数据绑定；GeoTIFF/COG 支持需要 `terrain` 可选依赖。

## 失败关闭

权威地形、障碍物或空域数据若缺少明确的水平 CRS 或已知垂直基准面，将被拒绝。许可未知、几何无效、查询越界、存在无数据值或绑定无法加载时，系统不会静默地把结果当作真实数据。未选择低空数据的旧版运行使用 `terrain:synthetic-flat-legacy-v1`；该兼容平面不代表真实地形。

## 清单、证据与许可

运行清单应记录所选数据提供器和数据集、坐标、单位、锚点、风与地形来源，以及边界和缺测策略。使用者必须依据清单和机器可读的数据集描述符，不得从图表或文件名推测基准面、CRS、来源或许可。

合成环境夹具支持契约与数值测试。观测天气或测绘空间数据只能在其记录的时间、位置、分辨率、精度和许可范围内支持验证。校准或偏差修正不会把不完整数据转换为经过独立验证的环境真值。

核心空间契约为 [`Home.Data.spatial`](../FlightDynamics/Home/Data/spatial.py)，场景契约为 [`scenario-v2.schema.json`](../FlightDynamics/Home/Scenarios/schema/scenario-v2.schema.json)。获取与隔离规则见 [外部数据](EXTERNAL_DATA.md#简体中文)，随包导航数据条款见 [环境数据许可](../FlightDynamics/Home/Environment/DATA_LICENSE.md#简体中文)。

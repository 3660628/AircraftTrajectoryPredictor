# 模型假设与数据边界

本项目是研究与软件测试用途的点质量飞机轨迹预测器，不是经认证的飞行规划、导航或性能计算系统。外部数据、模型间一致性或测试通过均不构成科学正确性、适航性或真实世界精度的承诺。

## 主要假设

- 飞机性能由用户另行取得的 EUROCONTROL BADA 数据驱动；代码仓库中的适配器不改变 BADA 的许可边界。
- 当前模型重点覆盖喷气式固定翼飞机，使用离散时间步推进爬升、巡航、下降及地面航段。
- 大气、重力、速度换算和转弯计算采用代码中注明的标准模型或工程近似；输入质量、巡航马赫数和请求高度层由调用者负责确认。
- 机场、跑道、航点、气象和雷达数据可能过时、不完整或存在误差，不得用于真实世界导航。
- 未能解析的航点会报错；尚未建立数值基线的机型、极端输入和历史航路不保证结果精度。

## 运行时性能权威

统一 BADA 注册器使用完整的 `sourceId + family + version` 三元组显式选择数据源，禁止仅凭文件名或机型名跨来源猜测。项目唯一的 `runtime-authority` 是项目目录中的 BADA3 3.8.1（`project-bada-381`）；外部 BADA 树均为 `reference-only`，pyBADA 为隔离执行的 `external-oracle`。BADA4 和 BADAH 当前只有 `DUMMY` 数据，标记为 `dummy-only`，不得解释为真实机型覆盖。

主运行时仍由项目 BADA3 3.8.1 的 `SYNONYM.NEW` 与 `OPF` 驱动。`APF`、`PTF`、`PTD` 当前主要用于覆盖统计、指纹比对或独立验证证据；它们的存在或与其他来源一致，不表示已进入主求解路径，也不证明模型科学正确。

NASA NATS 的 `rg`/`tg` 气象资料与 KAU 的 `RadarData` 当前仅为 `reference-only`，不会自动注入轨迹求解。Bird Strike fork 中筛选出的内容实际是 BlueSky 性能系数和全球导航资源，不是鸟击或鸟类观测真值。

## BADA 外置要求

发布的 wheel 和 sdist **不包含** `*.OPF`、`*.APF`、`*.PTD`、`*.PTF`、`SYNONYM.NEW` 或本地 `ExternalDataLake`。完整轨迹计算前，用户必须从 EUROCONTROL 合法取得兼容的 BADA 数据，并按项目既有目录约定在本地部署。`aircraft-trajectory --help` 和 `--version` 不需要 BADA 数据。

BADA 数据及其许可不属于本项目 GPL-3.0-or-later 授权范围。来自无许可证仓库或受限制许可来源的 BADA 内容，不得因其可访问、可扫描或哈希相同而推定为可复制或再分发。详见根目录 `THIRD_PARTY_NOTICES` 及 [外部数据与统一 BADA 注册器](EXTERNAL_DATA.md)。

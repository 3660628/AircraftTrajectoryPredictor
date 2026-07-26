# 文档导航

> 用途：作为项目自有 Markdown 文档的唯一导航入口。适用对象：使用者、研究人员和开发者。

## 入门

- [项目 README](../README.md)：定位、成熟度、安装和最小验证。
- [中文教程](TUTORIAL.zh-CN.md)：按顺序完成安装、Scenario v2、CLI、Web 与高级流程。
- [Web 开发](../web/README.md)：前端安装、联调、测试与静态产物。

## 民航科学

- [BADA 模型假设](MODEL_ASSUMPTIONS.md)：legacy/corrected 的模型与数据边界。
- [验证与回归](VALIDATION.md)：证据等级、pytest marker、基线和阈值。

## 数据与环境

- [外部数据](EXTERNAL_DATA.md)：来源角色、许可、获取、registry、catalog 与 overlay。
- [低空环境](LOW_ALTITUDE_ENVIRONMENT.md)：CRS、datum、anchor、provider、AGL 与 fail-closed 规则。
- [环境数据许可](../FlightDynamics/Home/Environment/DATA_LICENSE.md)：随包导航数据的合规权威说明。

机器权威文件：

- [`external-data-sources.json`](external-data-sources.json)
- [`uas-public-data-sources.json`](uas-public-data-sources.json)
- [Scenario v2 schema](../FlightDynamics/Home/Scenarios/schema/scenario-v2.schema.json)
- [科学基线 schema](../FlightDynamics/Home/Validation/schema/scientific-baseline-v1.schema.json)

## UAS

- [UAS 平台](UAS_PLATFORMS.md)：平台、模型、基础参数、overlay、cards 与证据入口。
- [UAS SixDOF](UAS_SIX_DOF.md)：坐标系、状态、积分、调度、电气系统和输出。
- [UAS 校准](UAS_CALIBRATION.md)：数据契约、拆分、阶段、overlay、观测与 trusted replay。
- [UAS 模型卡兼容索引](UAS_MODEL_CARD.md)
- [UAS 数据卡兼容索引](UAS_DATA_CARD.md)

## 开发

- [历史测试清单](../tests/LEGACY_TEST_INVENTORY.md)：`aTest_*` 的定位和迁移规则。
- [Web 开发](../web/README.md)
- [验证与回归](VALIDATION.md)

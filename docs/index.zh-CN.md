# 文档

[English](index.md) | [简体中文](index.zh-CN.md)

本索引是项目自有 Markdown 文档的入口。

## 入门

- [项目 README](../README.zh-CN.md)：范围、能力状态、安装和基础检查。
- [教程](TUTORIAL.zh-CN.md)：安装、Scenario v2、CLI、本地 Web 和高级流程。
- [Web 开发](../web/README.zh-CN.md)：前端安装、后端联调、测试和静态资源。

## 民航科学

- [BADA 模型假设](MODEL_ASSUMPTIONS.zh-CN.md)：legacy 与 corrected 模型边界、固定 ISA/能量份额/失速 fail-closed 规则，以及状态诊断。
- [验证与回归](VALIDATION.zh-CN.md)：证据等级、pytest marker、基线、阈值和科学声明门禁。
- [民航观测验证](CIVIL_OBSERVATION_VALIDATION.zh-CN.md)：重放、统计和观测证据限制。

## 数据与环境

- [外部数据](EXTERNAL_DATA.zh-CN.md)：来源角色、许可、获取、registry、catalog 和 overlay。
- [观测数据](observation-data.zh-CN.md)：民航观测数据管理与来源记录。
- [低空环境](LOW_ALTITUDE_ENVIRONMENT.zh-CN.md)：坐标参考系、datum、anchor、provider、AGL 和 fail-closed 规则。
- [环境数据许可](../FlightDynamics/Home/Environment/DATA_LICENSE.zh-CN.md)：随包导航数据的权威合规说明。

机器权威文件：

- [`external-data-sources.json`](external-data-sources.json)
- [`uas-public-data-sources.json`](uas-public-data-sources.json)
- [Scenario v2 schema](../FlightDynamics/Home/Scenarios/schema/scenario-v2.schema.json)
- [科学基线 schema](../FlightDynamics/Home/Validation/schema/scientific-baseline-v1.schema.json)

## UAS

- [UAS 平台](UAS_PLATFORMS.zh-CN.md)：平台、模型、基础参数、overlay、card 和证据入口。
- [UAS SixDOF](UAS_SIX_DOF.zh-CN.md)：坐标系、状态、积分、调度、电气系统和输出。
- [UAS 校准](UAS_CALIBRATION.zh-CN.md)：数据契约、拆分、阶段、overlay、观测和可信重放。
- [UAS 模型卡兼容索引](UAS_MODEL_CARD.zh-CN.md)
- [UAS 数据卡兼容索引](UAS_DATA_CARD.zh-CN.md)

## 开发与验证

- [历史测试清单](../tests/LEGACY_TEST_INVENTORY.zh-CN.md)：`aTest_*` 文件的用途与迁移规则。
- [Web 开发](../web/README.zh-CN.md)
- [验证与回归](VALIDATION.zh-CN.md)

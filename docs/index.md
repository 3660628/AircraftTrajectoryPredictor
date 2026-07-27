[English](#english) | [简体中文](#简体中文)

<a id="english"></a>

# Documentation

Project-maintained Markdown documentation is organized below.

## Getting started

- [Project README](../README.md): scope, capability status, installation, and validation layers.
- [Tutorial](TUTORIAL.md): installation, Scenario v2, CLI, local Web operation, and advanced workflows.
- [Web development](../web/README.md): frontend installation, backend integration, testing, and static assets.

## Civil-flight science

- [BADA model assumptions](MODEL_ASSUMPTIONS.md): legacy and corrected model and data boundaries.
- [Validation and regression](VALIDATION.md): evidence levels, pytest markers, baselines, thresholds, and scientific claim gates.
- [Civil observational validation](CIVIL_OBSERVATION_VALIDATION.md): replay, statistics, and observational-evidence limits.

## Data and environment

- [External data](EXTERNAL_DATA.md): source roles, licensing, acquisition, source registers, catalogs, and override layers.
- [Observation data](observation-data.md): civil observation-data management and provenance.
- [Low-altitude environment](LOW_ALTITUDE_ENVIRONMENT.md): coordinate reference systems, datum, anchors, providers, AGL, and fail-closed rules.
- [Environment data licensing](../FlightDynamics/Home/Environment/DATA_LICENSE.md): project-maintained source and license record for bundled navigation data; it is not legal advice or a legal authority.

## Machine-readable authorities

Use the most specific machine contract for the question at hand: a schema governs document shape, a source catalog governs source identity and acquisition policy, and a generated manifest governs one built artifact. Runtime records and generated manifests must conform to those contracts. Prose is explanatory only. If a required authority is missing, invalid, ambiguous, or lacks the selected identity, stop rather than infer a source, version, permission, parameter, or evidence status.

- Source catalogs: [`external-data-sources.json`](external-data-sources.json), [`civil-observation-data-sources.json`](civil-observation-data-sources.json), and [`uas-public-data-sources.json`](uas-public-data-sources.json).
- Scenario contract: [Scenario v2 schema](../FlightDynamics/Home/Scenarios/schema/scenario-v2.schema.json).
- Scientific baseline contract: [scientific baseline schema](../FlightDynamics/Home/Validation/schema/scientific-baseline-v1.schema.json).
- UAS platform records and contract: [`*.platform.json`](../FlightDynamics/Home/UAS/Platforms/data/) and [platform schema](../FlightDynamics/Home/UAS/Platforms/schema/platform-v1.schema.json).
- UAS model-card records and contract: [`*.model-card.json`](../FlightDynamics/Home/UAS/Platforms/data/) and [model-card schema](../FlightDynamics/Home/UAS/Platforms/schema/model-card-v1.schema.json).
- UAS data-card record and contract: [`uas.data-card.json`](../FlightDynamics/Home/UAS/Platforms/data/uas.data-card.json) and [data-card schema](../FlightDynamics/Home/UAS/Platforms/schema/data-card-v1.schema.json).
- Default BADA registry: [`BadaDataRegistry.py`](../FlightDynamics/Home/Research/BadaDataRegistry.py). It constructs the default registry in code; it is not data truth and does not prove that a local payload is licensed, complete, current, or accurate.
- Generated `BADADATAbase`: `MANIFEST.json`, per-source `metadata.json`, and `CHECKSUMS.sha256` exist only after a successful build. They identify that build and its bytes; see the [BADA database design](superpowers/specs/2026-07-27-bada-database-design.md#english). Their absence is not permission to substitute prose or scan an arbitrary directory.

## UAS

- [UAS platforms](UAS_PLATFORMS.md): platforms, models, base parameters, overlays, cards, and evidence entry points.
- [UAS 6-DoF](UAS_SIX_DOF.md): frames, state, integration, scheduling, electrical systems, and outputs.
- [UAS calibration](UAS_CALIBRATION.md): data contracts, splits, stages, overlays, observations, and trusted replay.
- [UAS model-card compatibility index](UAS_MODEL_CARD.md)
- [UAS data-card compatibility index](UAS_DATA_CARD.md)

## Development and validation

- [Legacy test inventory](../tests/LEGACY_TEST_INVENTORY.md): purpose and migration rules for `aTest_*` files.
- [Web development](../web/README.md)
- [Validation and regression](VALIDATION.md)

---

<a id="简体中文"></a>

# 文档

项目维护的 Markdown 文档如下。

## 入门

- [项目 README](../README.md#简体中文)：范围、能力状态、安装和验证层级。
- [教程](TUTORIAL.md#简体中文)：安装、场景格式 v2、命令行、本地 Web 应用和进阶流程。
- [Web 开发](../web/README.md#简体中文)：前端安装、后端联调、测试和静态资源。

## 民航科学

- [BADA 模型假设](MODEL_ASSUMPTIONS.md#简体中文)：legacy 与 corrected 的模型和数据边界。
- [验证与回归](VALIDATION.md#简体中文)：证据等级、pytest 标记、基线、阈值和科学声明门禁。
- [民航观测验证](CIVIL_OBSERVATION_VALIDATION.md#简体中文)：重放、统计和观测证据限制。

## 数据与环境

- [外部数据](EXTERNAL_DATA.md#简体中文)：来源角色、许可、获取、来源登记、目录和覆盖层。
- [观测数据](observation-data.md#简体中文)：民航观测数据管理与来源记录。
- [低空环境](LOW_ALTITUDE_ENVIRONMENT.md#简体中文)：坐标参考系、高程基准、锚点、数据提供方、离地高度（AGL）和失败关闭规则。
- [环境数据许可](../FlightDynamics/Home/Environment/DATA_LICENSE.md#简体中文)：项目维护的随包导航数据来源与许可记录；不构成法律意见或法律权威。

## 机器权威索引

按问题使用最具体的机器契约：schema 约束文档结构，来源目录约束来源身份和获取策略，生成清单约束一次具体构建。运行记录与生成清单必须符合这些契约；文字文档只作解释。必需权威文件缺失、无效、有歧义或不含所选身份时，应停止处理，不得推断来源、版本、许可、参数或证据状态。

- 来源目录：[`external-data-sources.json`](external-data-sources.json)、[`civil-observation-data-sources.json`](civil-observation-data-sources.json)与 [`uas-public-data-sources.json`](uas-public-data-sources.json)。
- 场景契约：[Scenario v2 schema](../FlightDynamics/Home/Scenarios/schema/scenario-v2.schema.json)。
- 科学基线契约：[scientific baseline schema](../FlightDynamics/Home/Validation/schema/scientific-baseline-v1.schema.json)。
- UAS 平台记录与契约：[`*.platform.json`](../FlightDynamics/Home/UAS/Platforms/data/)及[平台 schema](../FlightDynamics/Home/UAS/Platforms/schema/platform-v1.schema.json)。
- UAS 模型卡记录与契约：[`*.model-card.json`](../FlightDynamics/Home/UAS/Platforms/data/)及[模型卡 schema](../FlightDynamics/Home/UAS/Platforms/schema/model-card-v1.schema.json)。
- UAS 数据卡记录与契约：[`uas.data-card.json`](../FlightDynamics/Home/UAS/Platforms/data/uas.data-card.json)及[数据卡 schema](../FlightDynamics/Home/UAS/Platforms/schema/data-card-v1.schema.json)。
- 默认 BADA registry：[`BadaDataRegistry.py`](../FlightDynamics/Home/Research/BadaDataRegistry.py)。它以代码构造默认 registry，不是数据真值，也不能证明本地 payload 已获许可、完整、版本正确或现实准确。
- 生成的 `BADADATAbase`：`MANIFEST.json`、各来源的 `metadata.json` 与 `CHECKSUMS.sha256` 只在成功构建后存在，用于标识该次构建及其字节；见 [BADA 数据库设计](superpowers/specs/2026-07-27-bada-database-design.md#简体中文)。缺失这些文件时，不得用文字说明替代，也不得扫描任意目录推断。

## UAS

- [UAS 平台](UAS_PLATFORMS.md#简体中文)：平台、模型、基础参数、覆盖层、说明卡和证据入口。
- [UAS 6-DoF](UAS_SIX_DOF.md#简体中文)：坐标系、状态、积分、调度、电气系统和输出。
- [UAS 校准](UAS_CALIBRATION.md#简体中文)：数据契约、数据拆分、阶段、覆盖层、观测和可信重放。
- [UAS 模型卡兼容索引](UAS_MODEL_CARD.md#简体中文)
- [UAS 数据卡兼容索引](UAS_DATA_CARD.md#简体中文)

## 开发与验证

- [历史测试清单](../tests/LEGACY_TEST_INVENTORY.md#简体中文)：`aTest_*` 文件的用途与迁移规则。
- [Web 开发](../web/README.md#简体中文)
- [验证与回归](VALIDATION.md#简体中文)

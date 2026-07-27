# 历史 `aTest_*` 开发清单

[English](LEGACY_TEST_INVENTORY.md) | [简体中文](LEGACY_TEST_INVENTORY.zh-CN.md)

> 范围：历史场景脚本的状态、证据限制和迁移规则。

`FlightDynamics/Home/Tests/aTest_*.py` 包含 17 个手工调用的开发场景。这些文件不匹配 `pyproject.toml` 声明的 `test_*.py` 收集规则。许多脚本需要本地 BADA 数据、运行时间较长或写入输出文件，因此不属于默认公共 CI。已提交脚本仍可按仓库许可再分发；只有依赖许可 BADA 输入产生的验证结果受适用 BADA 许可约束，除非该许可允许，否则不得再分发。

## 当前清单

清单包含 A310、A320 和 A330 的欧洲及洲际航路场景，以及机场空气密度和机场直飞关系探索脚本。权威文件列表位于 [`FlightDynamics/Home/Tests`](../FlightDynamics/Home/Tests)。本文保留本次审查计数以便审计；未来增删文件时必须同步更新计数。

## 证据解释

历史脚本只能说明其本地代码、配置和数据下观察到的行为。许可 BADA 输入是具有独立条款的外部证据，不是随包 ground truth。生成轨迹既不是观测数据，也不是已校准航空器真值，除非独立清单、参考、不确定度声明和评估明确建立这些属性。

合成夹具可验证输出契约和数值不变量，项目基线可检测回归；两者均不证明物理真实性。使用已校准参数的测试必须将 identification 数据与独立 release 评估隔离。

## 迁移规则

1. 在 `tests/` 下使用合成夹具建立自动化替代，覆盖输出契约、数值不变量、航段边界和非法输入。
2. 需要本地许可 BADA 的测试标记 `local_bada` 与 `licensed_data`，并保持 opt-in。
3. 在证据元数据中将确定性科学基线标记为 `project-regression-not-ground-truth`。
4. 除非专项迁移验证等价覆盖，否则保留历史脚本用于人工复现。未控制数据、运行时间和文件系统副作用前，不得仅通过改名纳入默认 pytest。
5. 任何用于 V&V 引用的结果都应记录 seed、软件版本、输入摘要、配置和输出工件。

Marker、命令和科学证据分类见 [`docs/VALIDATION.md`](../docs/VALIDATION.zh-CN.md)。

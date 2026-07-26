# 历史 `aTest_*` 开发清单

> 用途：解释历史场景脚本的开发定位和迁移规则。适用对象：测试维护者与代码迁移人员。

`FlightDynamics/Home/Tests/aTest_*.py` 是手工场景脚本，不符合 `pyproject.toml` 的默认 `test_*.py` 收集规则。它们通常依赖本地 BADA、运行时间较长并写文件，因此不属于公共 CI 或可再分发自动化测试。

## 场景类别

- 欧洲机场间的 A320 场景。
- JFK–LAX、Heathrow–JFK、Rio–Paris、Montreal–Frankfurt 等长程场景。
- 机场空气密度、机场直飞关系等环境数据探索脚本。

具体文件以 `FlightDynamics/Home/Tests/aTest_*.py` 为准，不在本文维护易漂移计数。

## 迁移规则

1. 在 `tests/` 中使用合成 fixture 覆盖输出契约、数值不变量、航段边界和错误输入。
2. 需要许可 BADA 的测试标记 `local_bada` 与 `licensed_data`，并保持 opt-in。
3. 确定性行为使用科学基线，但标明 `project-regression-not-ground-truth`。
4. 历史脚本保留人工复现价值；除非另有迁移任务，不把它们改名后直接纳入默认 pytest。

验证 marker 与命令见 [`docs/VALIDATION.md`](../docs/VALIDATION.md)。

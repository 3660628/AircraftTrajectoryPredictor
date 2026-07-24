# 历史 aTest 分类清单

`FlightDynamics/Home/Tests/aTest_*.py` 保留为历史场景脚本，不纳入 pytest 默认收集。
它们大多依赖本地 BADA 数据、长时间仿真并产生文件，因此不适合作为可再分发的自动化测试。

- **国内航班场景**：`aTest_001_A320_*` 中欧洲机场间航线。
- **远程航班场景**：JFK–LAX、Heathrow–JFK、Rio–Paris、Montreal–Frankfurt。
- **环境数据探索**：`aTest_Airport_Air_Density.py`、`aTest_Airports_Direct_Routes.py`。
- **迁移策略**：用 `tests/` 下合成 fixture 覆盖输出契约、数值不变量、航段边界和错误输入；
  仅在调用方自行提供合法 BADA 数据时运行完整性能端到端测试。

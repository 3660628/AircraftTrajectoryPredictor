# UAS 数据卡兼容索引

> 用途：保留旧数据卡文档入口并指向权威契约。适用对象：沿用旧链接的数据使用者。

校准数据、split、lineage、overlay、observational 与 trusted replay 的说明统一见 [UAS_CALIBRATION.md](UAS_CALIBRATION.md)。平台与 cards 的关系见 [UAS_PLATFORMS.md](UAS_PLATFORMS.md)。

机器数据卡是 [`uas.data-card.json`](../FlightDynamics/Home/UAS/Platforms/data/uas.data-card.json)，schema 位于 [`FlightDynamics/Home/UAS/Platforms/schema`](../FlightDynamics/Home/UAS/Platforms/schema)。也可通过 `/api/v2/cards/data/uas` 读取。机器 card 与 schema 是 claims、limitations 和 digest 的权威来源；本文不维护第二份事实副本。

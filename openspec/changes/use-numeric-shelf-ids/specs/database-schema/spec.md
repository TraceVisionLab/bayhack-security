# 货架号整数化

## MODIFIED Requirements

### Requirement: Core tables remain unchanged

系统 SHALL 保持迁移 `001`–`005` 不变；`006_person_templates.sql` SHALL 新建 `person_templates` 并删除 `person_profiles.feature` 旧列（前置条件：部署方已备份并清空模拟数据，不回填旧单特征）；`007_edge_dual_media.sql` SHALL 只新增双媒体路径与事件级货架列并放宽两处层数检查。任何迁移不得改写既有列的类型或约束语义（006 删除旧列和 008 转换货架号除外）。

#### Scenario: Fresh database reaches the new schema

- **WHEN** 在空数据库上依次应用迁移 `001`–`005`、`006`、`007`
- **THEN** `person_profiles` 无 `feature` 列，`person_templates`、`recordings.annotated_file_path` 与 `events` 货架列存在，`005` 的视频分析表不受影响

#### Scenario: Index-only migration preserves schema

- **WHEN** 在已应用 `001` 的数据库上应用迁移 `002`
- **THEN** `001` 定义的四表字段与既有数据不变，仅新增索引

#### Scenario: Upgrade after 005 preserves analysis rows

- **WHEN** 已应用 `005` 且含视频分析行的数据库升级到 `006`、`007`
- **THEN** 分析行逐值不变，仅新增模板表与双媒体列

#### Scenario: 整数货架号迁移

- **WHEN** 在新建库或已完成 007 的数据库应用 008
- **THEN** `parcel_records`、`events`、`action_details` 的 `shelf_id` 均为 INTEGER，非空时限 1–2147483647，`levels` 为 SMALLINT，相关索引、空值与层号约束有效

#### Scenario: 存量结构化货架号

- **WHEN** 旧列、消息引用或视频观察中的货架号为无前导零的有效十进制正整数字符串
- **THEN** 转为同值数字，保留关联 ID、空值、引用顺序、检查结论与其他内容

#### Scenario: 旧编号含义不明确

- **WHEN** 存在未映射的字母编号、前导零、非法数值或溢出
- **THEN** 迁移整体失败并回滚，版本表不登记 008，保留全部原始记录供核对

### Requirement: Shelf fields come from action details

事件的 `shelf_id` 与 `levels` SHALL 以 `events` 事件级列为权威来源；`in`、`out` 事件两列恒为 null；`interaction` 事件在零帧时也保留事件级货架层（`shelf_id` 为正整数或 null，`levels` 为 -1 或 1–20）。存量历史行的事件级列为空时，读取面回退到同事件 `action_details` 中 `id` 最小一行的货架层，双写期间新行同时写两处且必须一致。

#### Scenario: Interaction event carries shelf fields

- **WHEN** 查询一条 interaction 事件（事件级货架 3 第 3 层）
- **THEN** 其 `shelf_id`、`levels` 等于事件级列的取值（与各行的双写明细一致）

#### Scenario: Zero-frame interaction carries shelf fields

- **WHEN** 查询一条零关键帧的 interaction 事件且事件级 `shelf_id=3，levels=3`
- **THEN** 事件的 `shelf_id`、`levels` 分别为该值，不依赖动作详情行

#### Scenario: Enter event has no shelf fields

- **WHEN** 查询一条 `in` 事件
- **THEN** 其 `shelf_id` 与 `levels` 均为 null

#### Scenario: Legacy event falls back to first detail row

- **WHEN** 历史 interaction 事件的事件级列为空但其首行动作详情含货架层
- **THEN** 读取面回退显示该行货架层

### Requirement: Auxiliary tables are deferred

迁移 `001`、`002` SHALL 只包含四张核心表与前端读索引；迁移 `004` SHALL 只新增 `agent_sessions`、`agent_messages` 两张 Agent 会话表（外键仅存在于两者之间），`cameras`、`shelves` 仍不得建表；任何迁移不得给四张核心表新增列、外键或触发器，`events.camera_id` 使用文本，008 后 `action_details.shelf_id` 使用整数，两者均无外键。

#### Scenario: Deferred tables are absent after migrations

- **WHEN** 在空数据库上依次应用迁移 `001`、`002`
- **THEN** 用户表恰好为四张核心表，且 `events.camera_id`、`action_details.shelf_id` 无外键

#### Scenario: Agent tables added without touching core tables

- **WHEN** 在空数据库上依次应用迁移 `001`、`002`、`004`
- **THEN** 用户表为四张核心表加 `agent_sessions`、`agent_messages`；核心四表的字段、类型与约束与迁移 `001` 完全一致，且 `agent_messages` 不外键引用任何核心表

# Spec Delta

## MODIFIED Requirements

### Requirement: Auxiliary tables are deferred

迁移 `001`、`002` SHALL 只包含四张核心表与前端读索引；迁移 `004` SHALL 只新增 `agent_sessions`、`agent_messages` 两张 Agent 会话表（外键仅存在于两者之间），`cameras`、`shelves` 仍不得建表；任何迁移不得给四张核心表新增列、外键或触发器，`events.camera_id` 与 `action_details.shelf_id` 保持纯文本、无外键。

#### Scenario: Deferred tables are absent after migrations

- **WHEN** 在空数据库上依次应用迁移 `001`、`002`
- **THEN** 用户表恰好为四张核心表，且 `events.camera_id`、`action_details.shelf_id` 无外键

#### Scenario: Agent tables added without touching core tables

- **WHEN** 在空数据库上依次应用迁移 `001`、`002`、`004`
- **THEN** 用户表为四张核心表加 `agent_sessions`、`agent_messages`；核心四表的字段、类型与约束与迁移 `001` 完全一致，且 `agent_messages` 不外键引用任何核心表

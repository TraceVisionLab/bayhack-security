# Spec Delta

## ADDED Requirements

### Requirement: Agent message attachments column

迁移 `009` SHALL 仅为 `agent_messages` 新增 `attachments JSONB NOT NULL DEFAULT '[]'` 列并约束其为 JSON 数组，用于持久化助手消息的结构化附件；不得给 `agent_sessions`、四张核心表与包裹两表新增列、外键或触发器，`agent_messages` 仍不外键引用任何核心表。既有行的 `attachments` 缺省为空数组，`citations` 列定义不变。

#### Scenario: Attachments column added on existing database
- **WHEN** 在已应用迁移 `001`–`008` 且 `agent_messages` 已有历史行的数据库上应用迁移 `009`
- **THEN** `agent_messages` 新增 `attachments` 列，全部既有行该值为 `[]`，其他表的列集合与约束不变

#### Scenario: Fresh database applies migrations in order
- **WHEN** 在空数据库上依次应用迁移 `001`–`009`
- **THEN** 全部迁移成功，`agent_messages` 含 `citations` 与 `attachments` 两个 JSONB 数组列，核心四表与包裹两表无新增外键

#### Scenario: Non-array attachments rejected
- **WHEN** 向 `agent_messages.attachments` 写入非 JSON 数组值
- **THEN** 数据库拒绝该写入

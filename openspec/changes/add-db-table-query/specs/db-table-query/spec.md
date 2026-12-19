# Spec Delta

## Purpose

通用查表只读能力：调用方指定表名即可读取该表全部行，用于联调与排查；特征向量列永不输出，表名必须通过真实业务表校验后才执行查询。

## ADDED Requirements

### Requirement: 按表名返回全表数据

系统 SHALL 提供 `GET /api/v1/db/tables/{table_name}`，返回结构 `{table, columns, items, count}`：`table` 为请求表名，`columns` 为实际返回的列名数组，`items` 为全部数据行（每行为列名到值的对象），`count` 等于 `items` 的长度。表为空时 `items` 为空数组、`count` 为 0，`columns` 仍按表定义返回。

#### Scenario: 查询有数据的表

- **WHEN** 调用方请求一张有行的业务表，如 `parcels`
- **THEN** 响应 200，`items` 含该表全部行，`count` 与实际行数一致

#### Scenario: 查询空表

- **WHEN** 调用方请求一张无行的业务表
- **THEN** 响应 200，`items` 为 `[]`、`count` 为 0，`columns` 为该表列名

### Requirement: 表名校验

系统 MUST 在执行查询前校验表名：表名仅允许小写字母、数字与下划线且不以数字开头，并 MUST 是 `public` 模式下真实存在的基础表，且 MUST NOT 返回迁移登记表 `schema_migrations`。校验不通过时系统 MUST 返回 422 `validation_error`（`field` 为 `table_name`），且 MUST NOT 拼接执行任何引用该表名的查询。

#### Scenario: 不存在的表名

- **WHEN** 调用方请求的表名在数据库中不存在
- **THEN** 响应 422 `validation_error`，`details` 中 `field` 为 `table_name`

#### Scenario: 非法形态的表名（含注入尝试）

- **WHEN** 调用方传入含空格、引号、分号或大写字母的表名，如 `parcels; DROP TABLE parcels`
- **THEN** 响应 422 `validation_error`，数据库表结构不受影响

#### Scenario: 迁移登记表

- **WHEN** 调用方请求 `schema_migrations` 表
- **THEN** 响应 422 `validation_error`

### Requirement: feature 列永不输出

任一列名为 `feature` 的列 MUST NOT 出现在响应 `columns` 中，也 MUST NOT 出现在任何行对象中；其余列按表定义输出。系统不得把特征向量取回后再丢弃应在服务端列清单阶段排除。

#### Scenario: 查询含特征向量的表

- **WHEN** 调用方请求 `person_templates` 或 `person_profiles` 表
- **THEN** 响应 200，但 `columns` 与每行对象中均无 `feature` 键

### Requirement: 值格式化与行序

时间列 MUST 格式化为毫秒精度的 ISO 8601 UTC 字符串（如 `2026-12-19T09:00:01.000Z`）；`null` MUST 保持为 JSON `null`；数组与对象列 MUST 原样输出为 JSON 数组/对象。表有主键 `id` 时行 MUST 按 `id` 升序返回。

#### Scenario: 时间与空值输出

- **WHEN** 调用方查询含时间列且有空值的行
- **THEN** 时间值为 `...Z` 毫秒格式字符串，空值列为 `null`

#### Scenario: 行序确定

- **WHEN** 调用方查询有主键 `id` 的表两次
- **THEN** 两次返回的行序一致且按 `id` 升序

### Requirement: 准入与只读

本接口 MUST 走统一准入依赖（`admit`），且 MUST NOT 修改任何数据；数据库不可用时 MUST 返回既有统一错误（503 `dependency_unavailable`）。

#### Scenario: 只读不写

- **WHEN** 调用方连续查询同一张表
- **THEN** 每次响应内容一致，数据库行数与内容不因查询发生变化

# person-read-api Specification

## Purpose

人物只读查询能力：分页返回人物档案列表与单个人物详情，附带由事件表派生的最近事件与事件计数；特征向量与封面存储键永不返回，封面只以可用性与媒体路径暴露。

## Requirements

### Requirement: List person profiles

系统 SHALL 通过 `GET /person-profiles` 以 `cursor` 与 `limit`（默认 20，取值 1–100）按 `person_profiles.id` 倒序分页，可按 `human_id` 精确筛选；响应为 `{"items":[...],"next_cursor":...}`，`next_cursor` 为本页最后一条的 id 字符串，无下一页时为 null。`cursor` 非整数或为负、`limit` 非整数或超出 1–100、出现未声明参数时返回 422 `validation_error`。

#### Scenario: Page of profiles

- **WHEN** 调用方不带 `cursor` 查询，且档案数多于 `limit`
- **THEN** 系统按 `id` 倒序返回前 `limit` 条，`next_cursor` 为最后一条的 id 字符串

#### Scenario: Last page has no cursor

- **WHEN** 调用方带 `cursor` 查询，且剩余行数不超过 `limit`
- **THEN** 系统返回剩余行，`next_cursor` 为 null

#### Scenario: Filter by human_id

- **WHEN** 调用方以已存在的 `human_id` 精确筛选
- **THEN** 系统只返回该人物一条档案

#### Scenario: Invalid pagination rejected

- **WHEN** 调用方传入非整数或负的 `cursor`，或 `limit` 超出 1–100
- **THEN** 系统返回 422 `validation_error`

### Requirement: Person item fields

列表项 SHALL 包含 `id`、`human_id`、`first_seen_at`、`cover_available`、`cover_url`、`latest_event_id`、`latest_action`、`latest_started_at`、`event_count`；`latest_*` 取该 `human_id` 在 `events` 中 `id` 最大的一行，无事件时三者均为 null；`event_count` 为该 `human_id` 的事件行数，无事件时为 0。

#### Scenario: Profile with events

- **WHEN** 某人物有 3 条事件，最后一条为 `out`
- **THEN** `event_count` 为 3，`latest_event_id`、`latest_action=out` 与 `latest_started_at` 取最后一条事件的派生值

#### Scenario: Profile without events

- **WHEN** 某人物没有任何事件
- **THEN** 三个 `latest_*` 均为 null，`event_count` 为 0

### Requirement: Get person profile detail

系统 SHALL 通过 `GET /person-profiles/{human_id}` 返回该人物的全部列表项字段与 `recent_events`（该人按 `events.id` 倒序前 10 条，字段同事件列表项，无则 `[]`）；人物不存在返回 404 `not_found`。路径中的 `human_id` 按 URL 规则百分号编码后传入。

#### Scenario: Detail with recent events

- **WHEN** 调用方查询一个有 12 条事件的人物
- **THEN** 系统返回该人物档案与 `id` 最大的 10 条事件，按 `id` 倒序

#### Scenario: Detail without events

- **WHEN** 调用方查询一个没有任何事件的人物
- **THEN** `recent_events` 为 `[]`，三个 `latest_*` 为 null，`event_count` 为 0

#### Scenario: Unknown human_id returns not_found

- **WHEN** 调用方查询未建档的 `human_id`
- **THEN** 系统返回 404 `not_found`

#### Scenario: Percent-encoded human_id resolves

- **WHEN** 调用方以百分号编码的 `human_id` 查询已建档人物
- **THEN** 系统按解码后的原文精确匹配并返回该人物

### Requirement: Never expose feature vector or cover key

人物查询的响应、错误体与日志 SHALL 不包含 `feature` 的值与 `cover_path` 的值；封面只以 `cover_available`（存储键非空为 true）与 `cover_url`（带 `/api/v1` 前缀的封面媒体路径，否则 null）暴露。

#### Scenario: Response carries no vector or key

- **WHEN** 调用方查询任意人物的列表项或详情
- **THEN** 响应中没有 `feature` 与 `cover_path` 字段

#### Scenario: Profile without cover

- **WHEN** 某人物没有封面
- **THEN** `cover_available` 为 false 且 `cover_url` 为 null

### Requirement: Person reads are read-only

`GET /person-profiles` 与 `GET /person-profiles/{human_id}` SHALL 只读：执行前后四张核心表的行数不变。

#### Scenario: No writes during reads

- **WHEN** 调用方依次执行人物列表与人物详情查询
- **THEN** 四张核心表的行数与查询前一致

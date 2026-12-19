# event-read-api Specification

## Purpose

事件只读查询能力：按筛选条件与主键游标分页返回事件列表，返回事件详情（事件、所属录像、关键帧、人物封面可用性），以及首页的窗口计数汇总与最近事件；全部字段来自四张核心表与查询层派生，不落库。

## Requirements

### Requirement: List events with filters

系统 SHALL 通过 `GET /events` 接受 `human_id`、`action`、`camera_id`、`shelf_id`、`levels`、`time_from`、`time_to`、`recording_id` 筛选参数；`action` 只接受 `in`/`out`/`interaction`，`levels` 只接受 1–20 的整数，`time_from`（含）与 `time_to`（不含）只接受以 `Z` 结尾的 ISO 8601 UTC 时间且 `time_to` 必须大于 `time_from`。结果按 `events.id` 倒序，筛选在排序前生效。

#### Scenario: Filtered list returns matching events

- **WHEN** 调用方以 `action=interaction&shelf_id=E3&levels=3` 查询事件
- **THEN** 系统只返回该货架该层数的 interaction 事件，按 `id` 倒序排列

#### Scenario: Unknown filter rejected

- **WHEN** 请求带有未声明的查询参数
- **THEN** 系统返回 422 `validation_error`，`details` 指向该参数名

#### Scenario: Invalid action rejected

- **WHEN** 调用方以 `action=enter` 查询
- **THEN** 系统返回 422 `validation_error`

#### Scenario: Invalid time window rejected

- **WHEN** 调用方给出 `time_to` 早于或等于 `time_from`，或时间不以 `Z` 结尾
- **THEN** 系统返回 422 `validation_error`

### Requirement: Page events by cursor

系统 SHALL 以 `cursor`（上页 `next_cursor` 原样回传，不传为第一页）与 `limit`（默认 20，取值 1–100）分页；`cursor` 非整数或为负、`limit` 非整数或超出 1–100 时返回 422 `validation_error`。响应为 `{"items":[...],"next_cursor":...}`，`next_cursor` 为本页最后一条的 id 字符串，无下一页时为 null。

#### Scenario: First page returns next cursor

- **WHEN** 调用方不带 `cursor` 查询，且符合条件的行数多于 `limit`
- **THEN** 系统返回前 `limit` 条，`next_cursor` 为最后一条的 id 字符串

#### Scenario: Last page has no cursor

- **WHEN** 调用方带 `cursor` 查询，且剩余行数不超过 `limit`
- **THEN** 系统返回剩余行，`next_cursor` 为 null

#### Scenario: Invalid cursor rejected

- **WHEN** 调用方传入非整数或负的 `cursor`，或 `limit` 超出 1–100
- **THEN** 系统返回 422 `validation_error`

### Requirement: Event list item fields

列表项 SHALL 包含 `id`、`human_id`、`action`、`camera_id`、`started_at`、`ended_at`、`recording_id`、`shelf_id`、`levels`、`duration_ms`；`shelf_id` 与 `levels` 取同事件 `action_details` 中 `id` 最小的一行，`in`/`out` 事件二者为 null；`duration_ms` 为 `ended_at − started_at` 的毫秒整数，任一时间为 null 时为 null。响应不得包含 `file_path` 或 `image_path`。

#### Scenario: Interaction event carries shelf fields

- **WHEN** 列表中有一条 interaction 事件且其动作详情为货架 E3 第 3 层
- **THEN** 该项的 `shelf_id` 为 `E3`、`levels` 为 3

#### Scenario: Enter event has no shelf fields

- **WHEN** 列表中有一条 `in` 事件
- **THEN** 该项的 `shelf_id` 与 `levels` 均为 null

#### Scenario: Missing time yields null duration

- **WHEN** 某事件的 `started_at` 或 `ended_at` 为 null
- **THEN** 该项的 `duration_ms` 为 null，不使用默认值

### Requirement: Filter events by shelf and level

`shelf_id` 与 `levels` 筛选 SHALL 经 `action_details` 关联生效，只命中带对应动作详情的 interaction 事件；两者可独立使用，同时给出时须由同一行动作详情同时满足。

#### Scenario: Shelf and level must match the same detail row

- **WHEN** 调用方同时给出 `shelf_id=E3&levels=3`，而某事件的动作详情只有货架 E3 第 4 层
- **THEN** 该事件不出现在结果中

#### Scenario: Level-only filter spans shelves

- **WHEN** 调用方只给出 `levels=3`
- **THEN** 系统返回所有动作详情层数为 3 的事件，不限货架

### Requirement: Get event detail

系统 SHALL 通过 `GET /events/{event_id}` 一次返回 `event`（字段同列表项）、`recording`（`id`、`started_at`、`ended_at`、`human_id`、`action`、`duration_ms`、`media_available`、`media_url`、`offset_seconds`）、`frames` 与 `person`；事件不存在返回 404 `not_found`，`event_id` 不是正整数返回 422 `validation_error`。

#### Scenario: Interaction detail with frames and person

- **WHEN** 调用方查询一条已建档人物的 interaction 事件
- **THEN** 系统返回该事件、其录像、该事件全部关键帧与该人物的封面可用性

#### Scenario: Unknown event returns not_found

- **WHEN** 调用方查询不存在的事件 id
- **THEN** 系统返回 404 `not_found`

#### Scenario: Non-integer event id rejected

- **WHEN** 调用方以非正整数的 `event_id` 请求详情
- **THEN** 系统返回 422 `validation_error`

### Requirement: Event detail frames

`frames` SHALL 为该事件 `action_details` 按 `id` 升序的帧列表，`in`/`out` 事件为 `[]`；每帧含 `id`、`event_id`、`frame_index`（同事件内从 1 递增）、`shelf_id`、`levels`、`captured_at`、`frame_offset_seconds`、`image_available`、`image_url`。

#### Scenario: Enter event has no frames

- **WHEN** 调用方查询一条 `in` 事件
- **THEN** `frames` 为 `[]`

#### Scenario: Frames are ordered by id

- **WHEN** 调用方查询一条 interaction 事件
- **THEN** `frames` 按 `action_details.id` 升序排列，`frame_index` 依次为 1、2、…

### Requirement: Event detail person

`person` SHALL 在事件 `human_id` 为 null 时为 null；否则为 `{"human_id", "cover_available", "cover_url"}`，`cover_available` 按封面存储键非空派生，`cover_url` 为带 `/api/v1` 前缀的封面媒体路径。

#### Scenario: Unidentified person yields null person

- **WHEN** 调用方查询一条 `human_id` 为 null 的事件
- **THEN** `person` 为 null

#### Scenario: Person without cover

- **WHEN** 事件人物已建档但没有封面
- **THEN** `person.cover_available` 为 false 且 `cover_url` 为 null

### Requirement: Derive frame time and offsets

`captured_at` SHALL 从帧 `image_path` 的时间戳段（最后一个 `/` 之后、第一个 `.` 之前的段，格式 `YYYYMMDDTHHmmssfffZ`）按 UTC 解析为 ISO 8601 毫秒时间；`offset_seconds` 为 `events.started_at − recordings.started_at` 的秒数，`frame_offset_seconds` 为 `captured_at − recordings.started_at` 的秒数。

#### Scenario: Frame time parsed from storage key

- **WHEN** 帧的存储键为 `action-details/21/20261218T091000000Z.jpg` 且录像开始于 `2026-12-18T09:05:00.000Z`
- **THEN** `captured_at` 为 `2026-12-18T09:10:00.000Z`，`frame_offset_seconds` 为 300

#### Scenario: Unparseable frame key yields null

- **WHEN** 帧的存储键为空或其时间戳段无法按该格式解析
- **THEN** `captured_at` 与 `frame_offset_seconds` 均为 null，不猜测

#### Scenario: Missing time yields null offsets

- **WHEN** 事件或录像的 `started_at` 为 null
- **THEN** `offset_seconds` 为 null；`captured_at` 存在而录像 `started_at` 为 null 时 `frame_offset_seconds` 为 null

### Requirement: Summarize events in a window

系统 SHALL 通过 `GET /home/summary` 接受可选的 `time_from` 与 `time_to`，按 `events.started_at ∈ [time_from, time_to)` 以 `action` 分组计数，返回 `in_count`、`out_count`、`interaction_count`、`total_count`（恒为整数）与回显的 `window`；`started_at` 为 null 的事件不计入。两者都不传时默认当前 UTC 日；只传一端或 `time_to` 不大于 `time_from` 返回 422 `validation_error`。

#### Scenario: Window counts by action

- **WHEN** 调用方给出窗口且窗口内有 4 条 `in`、3 条 `out`、6 条 interaction 事件
- **THEN** 系统返回 `in_count=4`、`out_count=3`、`interaction_count=6`、`total_count=13` 与回显的窗口

#### Scenario: Null start time excluded

- **WHEN** 窗口内有一条 `started_at` 为 null 的事件
- **THEN** 该事件不计入任何计数

#### Scenario: Default window is current UTC day

- **WHEN** 调用方不传 `time_from` 与 `time_to`
- **THEN** 系统以当前 UTC 日的零点至次日零点为窗口并在 `window` 中回显

### Requirement: Summary freshness and recent events

响应 SHALL 另含 `latest_event_at`（全部事件 `started_at` 的最大值，不受窗口限制，无则 null）、`recent_events`（按 `events.id` 倒序前 10 条，字段同列表项，不受窗口限制）与 `generated_at`（服务端生成本次响应的 UTC 时间）。

#### Scenario: Recent events ignore the window

- **WHEN** 调用方给出窗口，但最近一条事件在窗口之外
- **THEN** `recent_events` 仍包含该事件，`latest_event_at` 为其开始时间

### Requirement: Event reads are read-only

`GET /events`、`GET /events/{event_id}` 与 `GET /home/summary` SHALL 只读：执行前后 `person_profiles`、`recordings`、`events`、`action_details` 的行数不变，响应与错误体不含特征向量与任何存储键。

#### Scenario: No writes during reads

- **WHEN** 调用方依次执行事件列表、事件详情与首页汇总查询
- **THEN** 四张核心表的行数与查询前一致

# 货架号整数化

## MODIFIED Requirements

### Requirement: List events with filters

系统 SHALL 通过 `GET /events` 接受 `human_id`、`action`、`camera_id`、`shelf_id`、`levels`、`time_from`、`time_to`、`recording_id` 筛选参数；`shelf_id` 按 ASCII 十进制解析为 1–2147483647 的整数，`action` 只接受 `in`/`out`/`interaction`，`levels` 只接受 -1（未知层）或 1–20 的整数，`time_from`（含）与 `time_to`（不含）只接受以 `Z` 结尾的 ISO 8601 UTC 时间且 `time_to` 必须大于 `time_from`。货架层筛选以事件级列为准（历史行回退首行动作详情）。结果按 `events.id` 倒序，筛选在排序前生效。

#### Scenario: Filtered list returns matching events

- **WHEN** 调用方以 `action=interaction&shelf_id=3&levels=3` 查询事件
- **THEN** 系统只返回该货架该层数的 interaction 事件，按 `id` 倒序排列

#### Scenario: Unknown-level filter

- **WHEN** 调用方以 `levels=-1` 查询事件
- **THEN** 系统只返回事件级层数为未知（-1）的 interaction 事件，`in`/`out` 事件不命中

#### Scenario: Unknown filter rejected

- **WHEN** 请求带有未声明的查询参数
- **THEN** 系统返回 422 `validation_error`，`details` 指向该参数名

#### Scenario: Invalid action rejected

- **WHEN** 调用方以 `action=enter` 查询
- **THEN** 系统返回 422 `validation_error`

#### Scenario: Invalid time window rejected

- **WHEN** 调用方给出 `time_to` 早于或等于 `time_from`，或时间不以 `Z` 结尾
- **THEN** 系统返回 422 `validation_error`

#### Scenario: 拒绝非法货架筛选值

- **WHEN** 调用方以 `E3`、零、负数、小数或超过 2147483647 的值筛选货架
- **THEN** 返回 422 `validation_error` 并指出 `shelf_id`

### Requirement: Event list item fields

列表项 SHALL 包含 `id`、`human_id`、`action`、`camera_id`、`started_at`、`ended_at`、`recording_id`、`shelf_id`、`levels`、`review_reasons`、`duration_ms`；`shelf_id`、`levels`、`review_reasons` 以事件级列为准（历史行为空时货架层回退到同事件 `action_details` 中 `id` 最小的一行、原因回退为空数组），`in`/`out` 事件货架层为 null 且 `review_reasons` 为 `[]`；`duration_ms` 为 `ended_at − started_at` 的毫秒整数，任一时间为 null 时为 null。列表、详情与首页事件摘要中的货架号和层号有值时均为 JSON 整数。响应不得包含任何存储键或特征向量。

#### Scenario: Interaction event carries shelf fields

- **WHEN** 列表中有一条 interaction 事件（事件级货架 3 第 3 层，含待核原因）
- **THEN** 该项的 `shelf_id` 为 `3`、`levels` 为 3，`review_reasons` 与事件级列一致

#### Scenario: Enter event has no shelf fields

- **WHEN** 列表中有一条 `in` 事件
- **THEN** 该项的 `shelf_id` 与 `levels` 均为 null，`review_reasons` 为 `[]`

#### Scenario: Missing time yields null duration

- **WHEN** 某事件的 `started_at` 或 `ended_at` 为 null
- **THEN** 该项的 `duration_ms` 为 null，不使用默认值

### Requirement: Filter events by shelf and level

`shelf_id` 与 `levels` 筛选 SHALL 按整数匹配事件级列（历史行回退首行动作详情），只命中对应事件级货架层的 interaction 事件；两者可独立使用，同时给出时须由同一事件同时满足；`levels=-1` 只命中层未知的 interaction 事件，按层筛选时未给货架不限货架。

#### Scenario: Shelf and level must match the same detail row

- **WHEN** 调用方同时给出 `shelf_id=3&levels=3`，而某事件的事件级货架为 3 第 4 层（即使其明细行另有层号）
- **THEN** 该事件不出现在结果中，筛选不跨行拼凑

#### Scenario: Shelf and level must match the same event

- **WHEN** 调用方同时给出 `shelf_id=3&levels=3`，而某事件的事件级货架为 3 第 4 层
- **THEN** 该事件不出现在结果中

#### Scenario: Level-only filter spans shelves

- **WHEN** 调用方只给出 `levels=3`
- **THEN** 系统返回所有事件级层数为 3 的 interaction 事件，不限货架

#### Scenario: Zero-frame interaction still filterable

- **WHEN** 调用方以 `shelf_id=3&levels=3` 筛选且某零帧 interaction 事件的事件级列为该货架层
- **THEN** 该事件出现在结果中

### Requirement: Event detail frames

`frames` SHALL 为该事件 `action_details` 按 `id` 升序的帧列表（新写入行按 `captured_at` 顺序插入，故帧序即时间序），`in`/`out` 与零帧 interaction 事件为 `[]`；每帧含 `id`、`event_id`、`frame_index`（同事件内从 1 递增）、`shelf_id`、`levels`（均为 JSON 整数或 null，与事件级值双写一致）、`captured_at`、`frame_offset_seconds`、`image_available`、`image_url`、`annotated_image_available`、`annotated_image_url`。

#### Scenario: Enter event has no frames

- **WHEN** 调用方查询一条 `in` 事件
- **THEN** `frames` 为 `[]`

#### Scenario: Frames are ordered by id

- **WHEN** 调用方查询一条带 3 帧的 interaction 事件
- **THEN** `frames` 按 `action_details.id` 升序排列，`frame_index` 依次为 1、2、3

#### Scenario: Per-frame annotated availability

- **WHEN** 某帧只保存了原始版图片
- **THEN** 该帧 `annotated_image_available` 为 false、`annotated_image_url` 为 null，原始图字段不变

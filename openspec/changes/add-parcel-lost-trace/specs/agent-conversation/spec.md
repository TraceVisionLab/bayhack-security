# Spec Delta

## MODIFIED Requirements

### Requirement: Persistent session management

系统 SHALL 提供会话的创建（`POST /agent/sessions`，`title` 可选、缺省为空）、游标分页列表（按 `id` 倒序，`limit` 默认 20、上限 100，出参含 `next_cursor`）、详情查询与历史消息读取；历史默认按 `id` 升序返回最近消息，支持 `after_id` 续拉。历史中的助手消息 SHALL 同时携带 `citations` 与 `attachments` 两个数组（无内容时为空数组）。MVP 无用户与鉴权，会话对全部调用方可见。

#### Scenario: Create then list sessions
- **WHEN** 调用方创建会话并随后查询列表
- **THEN** 新会话出现在列表首页，`next_cursor` 规则与现有游标分页口径一致

#### Scenario: Read history in chronological order
- **WHEN** 调用方读取一个已有多轮对话的会话历史
- **THEN** 消息按 `id` 升序返回，含每条的 `role`、`content`，助手消息另含 `citations` 与 `attachments` 数组

#### Scenario: Unknown session returns not found
- **WHEN** 查询不存在的会话 id 的详情、历史或发起对话
- **THEN** 返回 404 `not_found`，不泄露其他内部信息

### Requirement: Stateful chat turn

`POST /agent/sessions/{id}/chat` SHALL 接收新用户消息（`message` 必填非空，`scope` 可选同 5.1 白名单），以 SSE 流式返回回答；完成后在同一事务中落库用户消息、助手消息（含本轮 `citations` 与本轮 `attachments`）并推进会话 `updated_at`。同一会话同时只允许一轮进行中，冲突返回 409 `session_busy`。

#### Scenario: Completed turn is persisted
- **WHEN** 一轮有状态对话正常结束
- **THEN** 会话历史新增一条 user 与一条 assistant 消息，助手消息的 `citations` 等于本轮已发送的 citation 事件集合，`attachments` 等于本轮已发送的 trace 事件集合

#### Scenario: Concurrent turn on same session rejected
- **WHEN** 同一会话已有进行中的对话轮次时再次发起对话
- **THEN** 返回 409 `session_busy`，且不新增任何消息行

### Requirement: SSE event protocol

两入口的 SSE SHALL 只使用五类事件：`delta`（`{"text"}` 增量文本）、`citation`（`{"citation":{...}}` 证据卡）、`trace`（`{"trace":{...}}` 丢失追溯附件，见「Parcel trace attachment」）、`done`（`{"finish_reason","citation_count","attachment_count"}`，有状态时附 `session_id` 与助手消息 id）、`error`（`{"code","message","request_id"}`）；每个请求恰好以一个 `done` 或 `error` 终态事件结束。

#### Scenario: Normal stream shape
- **WHEN** 模型正常完成一轮回答
- **THEN** 客户端按序收到零个或多个 `delta`/`citation`/`trace` 交错事件，最后收到 `done`，无重复终态

#### Scenario: Mid-stream failure surfaces as error event
- **WHEN** 流已开始后模型或运行时失败
- **THEN** 客户端收到 `error` 事件且不再收到 `delta`，有状态入口不落库该轮助手消息

### Requirement: Read-only tools only

Agent SHALL 只能通过四个只读工具访问数据：按 `scope` 筛选查事件列表、按 `event_id` 查事件详情、按 `human_id` 查人物、按快递单号查丢失追溯人物摘要。工具不得写入或修改四张核心表、包裹两表与会话表以外的任何数据，不得返回 `feature`、`cover_path`、`image_path`、`file_path` 的值；事件类工具的 `scope` 给定字段在服务端强制生效（与模型给出的筛选条件取交集），单号工具的锚点与窗口由包裹流水派生、不受 `scope` 限制，但窗口右界不得超过当前时刻。每个工具调用返回或登记的单号 SHALL 写入本轮工具 trace，供服务端校验引用标记。

#### Scenario: Tool query does not mutate core tables
- **WHEN** 一轮对话调用任意工具完成
- **THEN** 四张核心表与包裹两表的行数与内容在调用前后一致

#### Scenario: Scope constrains tool results
- **WHEN** 请求带 `scope.shelf_id=3` 且模型试图查询其他货架的事件
- **THEN** 工具结果仍只含货架 3 的行，模型须按实际筛选条件表述

#### Scenario: Parcel tool derives its own window
- **WHEN** 请求带 `scope.shelf_id=3` 且模型以单号调用丢失追溯工具，而该单号的入库锚点在货架 5
- **THEN** 工具按货架 5 的锚点与流水派生的窗口返回人物摘要，并把该单号登记到本轮工具 trace

### Requirement: Citation integrity

服务端 SHALL 仅放行引用本轮工具实际返回行的 citation：事件级引用含 `event_id`、`recording_id`、`human_id`、`action`、`started_at`、`shelf_id`、`levels`，关键帧级另含 `action_detail_id`、`frame_index`、`captured_at`；不属于本轮结果集的引用被丢弃且不计入 `citation_count`。`[[cite:parcel=<单号>]]` 标记 SHALL 仅在本轮工具 trace 登记过该单号时放行，每个单号每轮至多产生一个 `trace` 事件，未登记单号的标记被丢弃且不产生 `trace` 事件。查不到数据时回答须如实说明并报明实际筛选条件。

#### Scenario: Fabricated citation dropped
- **WHEN** 模型输出引用中包含本轮工具未返回的 `event_id`
- **THEN** 该 citation 不发送给客户端、不落库、也不计入 `citation_count`

#### Scenario: Fabricated parcel marker dropped
- **WHEN** 模型输出 `[[cite:parcel=…]]` 而本轮工具 trace 未登记该单号
- **THEN** 该标记不产生 `trace` 事件，标记文本不进入可见回答

#### Scenario: Empty result stated honestly
- **WHEN** 工具按条件查不到任何事件，或单号工具返回单号未登记 / 从未入库
- **THEN** 回答文本说明未查到数据及实际使用的筛选条件或单号状态，不出现任何 citation 或 trace

## ADDED Requirements

### Requirement: Parcel trace attachment

服务端 SHALL 在放行 `cite:parcel` 标记时，按 `parcel-tracking`「Lost trace person timeline」构建结构化追溯附件并通过 `trace` 事件下发：含 `parcel_no`、锚点（货架、层、入库时刻）、窗口（起止）、已建档人物列表（按 `human_id` 去重，每人含 icon 地址与来源、事件时间线）、合并的未识别条目（存在时）、结论与不认定责任的说明。媒体地址只指向前端读取层的媒体接口，不得暴露存储路径。

#### Scenario: Trace event carries structured result
- **WHEN** 本轮工具已登记单号且模型输出该单号的 `cite:parcel` 标记
- **THEN** 客户端收到一个 `trace` 事件，其人物列表按 `human_id` 无重复，每个事件项含可定位录像偏移

#### Scenario: Duplicate markers yield one attachment
- **WHEN** 模型在同一轮对同一单号输出多个 `cite:parcel` 标记
- **THEN** 客户端只收到一个该单号的 `trace` 事件，`attachments` 中该单号只有一项

# agent-conversation Specification

## Purpose

对话 Agent 能力：基于 DeepSeek Harness 回答关于事件、人物与货架的只读追溯问题，服务端持久化会话与消息，并以可校验的证据引用（citation）支撑每个事实陈述。

## ADDED Requirements

### Requirement: Persistent session management

系统 SHALL 提供会话的创建（`POST /agent/sessions`，`title` 可选、缺省为空）、游标分页列表（按 `id` 倒序，`limit` 默认 20、上限 100，出参含 `next_cursor`）、详情查询与历史消息读取；历史默认按 `id` 升序返回最近消息，支持 `after_id` 续拉。MVP 无用户与鉴权，会话对全部调用方可见。

#### Scenario: Create then list sessions
- **WHEN** 调用方创建会话并随后查询列表
- **THEN** 新会话出现在列表首页，`next_cursor` 规则与现有游标分页口径一致

#### Scenario: Read history in chronological order
- **WHEN** 调用方读取一个已有多轮对话的会话历史
- **THEN** 消息按 `id` 升序返回，含每条的 `role`、`content` 与助手消息的 `citations` 数组

#### Scenario: Unknown session returns not found
- **WHEN** 查询不存在的会话 id 的详情、历史或发起对话
- **THEN** 返回 404 `not_found`，不泄露其他内部信息

### Requirement: Stateless chat compatibility

`POST /agent/chat` SHALL 保持 `FRONTEND_API.md` 5.1 的无状态契约：`messages` 全量传入（最多 50 条，最后一项须为 user）、请求体上限 256 KiB（超限 413）、`scope` 仅允许白名单字段；未声明字段返回 422 `validation_error`。此入口不读取或写入任何会话记录。

#### Scenario: Stateless round trip leaves no trace
- **WHEN** 调用方用两条 messages 调用无状态对话并收到完整回答
- **THEN** 回答以 SSE 到达，且 `agent_sessions`、`agent_messages` 行数在调用前后不变

#### Scenario: Oversized stateless history rejected
- **WHEN** `messages` 超过 50 条或请求体超过 256 KiB
- **THEN** 返回 413，不调用模型

### Requirement: Stateful chat turn

`POST /agent/sessions/{id}/chat` SHALL 接收新用户消息（`message` 必填非空，`scope` 可选同 5.1 白名单），以 SSE 流式返回回答；完成后在同一事务中落库用户消息、助手消息（含本轮 citations）并推进会话 `updated_at`。同一会话同时只允许一轮进行中，冲突返回 409 `session_busy`。

#### Scenario: Completed turn is persisted
- **WHEN** 一轮有状态对话正常结束
- **THEN** 会话历史新增一条 user 与一条 assistant 消息，助手消息的 `citations` 等于本轮已发送的 citation 事件集合

#### Scenario: Concurrent turn on same session rejected
- **WHEN** 同一会话已有进行中的对话轮次时再次发起对话
- **THEN** 返回 409 `session_busy`，且不新增任何消息行

### Requirement: SSE event protocol

两入口的 SSE SHALL 只使用四类事件：`delta`（`{"text"}` 增量文本）、`citation`（`{"citation":{...}}` 证据卡）、`done`（`{"finish_reason","citation_count"}`，有状态时附 `session_id` 与助手消息 id）、`error`（`{"code","message","request_id"}`）；每个请求恰好以一个 `done` 或 `error` 终态事件结束。

#### Scenario: Normal stream shape
- **WHEN** 模型正常完成一轮回答
- **THEN** 客户端按序收到零个或多个 `delta`/`citation` 交错事件，最后收到 `done`，无重复终态

#### Scenario: Mid-stream failure surfaces as error event
- **WHEN** 流已开始后模型或运行时失败
- **THEN** 客户端收到 `error` 事件且不再收到 `delta`，有状态入口不落库该轮助手消息

### Requirement: Read-only tools only

Agent SHALL 只能通过三个只读工具访问数据：按 `scope` 筛选查事件列表、按 `event_id` 查事件详情、按 `human_id` 查人物；工具不得写入或修改四张核心表与会话表以外的任何数据，不得返回 `feature`、`cover_path`、`image_path`、`file_path` 的值，`scope` 给定字段在服务端强制生效（与模型给出的筛选条件取交集）。

#### Scenario: Tool query does not mutate core tables
- **WHEN** 一轮对话调用任意工具完成
- **THEN** 四张核心表的行数与内容在调用前后一致

#### Scenario: Scope constrains tool results
- **WHEN** 请求带 `scope.shelf_id=E3` 且模型试图查询其他货架
- **THEN** 工具结果仍只含 E3 的行，模型须按实际筛选条件表述

### Requirement: Citation integrity

服务端 SHALL 仅放行引用本轮工具实际返回行的 citation：事件级引用含 `event_id`、`recording_id`、`human_id`、`action`、`started_at`、`shelf_id`、`levels`，关键帧级另含 `action_detail_id`、`frame_index`、`captured_at`；不属于本轮结果集的引用被丢弃且不计入 `citation_count`。查不到数据时回答须如实说明并报明实际筛选条件。

#### Scenario: Fabricated citation dropped
- **WHEN** 模型输出引用中包含本轮工具未返回的 `event_id`
- **THEN** 该 citation 不发送给客户端、不落库、也不计入 `citation_count`

#### Scenario: Empty result stated honestly
- **WHEN** 工具按条件查不到任何事件
- **THEN** 回答文本说明未查到数据及实际使用的筛选条件，不出现任何 citation

### Requirement: Disconnect stops generation

客户端中断连接时服务端 SHALL 停止本轮生成：有状态入口把已收文本作为助手消息落库（无 citations），无状态入口不保存；断开前端订阅不得触发任何重试或重复执行。

#### Scenario: Client abort saves partial answer
- **WHEN** 用户在有状态对话中途关闭连接
- **THEN** 已生成的部分文本出现在会话历史中，且之后无新的 delta 事件产生

### Requirement: Runtime unavailable handling

运行时不可用（SDK 未安装、无 API Key、无模型配置或初始化失败）时，对话入口 SHALL 在开始流之前返回 503 `dependency_unavailable` 的统一错误体，绝不返回伪造回答；会话的创建、列表与历史读取不受影响。

#### Scenario: Missing configuration yields 503
- **WHEN** 未配置模型凭据时调用任一对话入口
- **THEN** 返回 503 `dependency_unavailable`，且错误体不包含凭据或内部路径

#### Scenario: Sessions still readable without runtime
- **WHEN** 运行时不可用但会话中已有历史消息
- **THEN** 列表、详情与历史读取接口仍正常返回

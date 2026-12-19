# 前端只读接口层

## ADDED Requirements

### Requirement: 事件与人物只读查询
接口层 SHALL 提供与 `FRONTEND_API.md` 第 3 节一致的调用：`GET /events`（含 `human_id`、`action`、`camera_id`、`shelf_id`、`levels`、`time_from`、`time_to`、`recording_id`、`cursor`、`limit` 筛选）、`GET /events/{event_id}`、`GET /person-profiles`、`GET /person-profiles/{human_id}`、`GET /home/summary`（含 `time_from`、`time_to`），返回类型与文档第 8 节一致。

#### Scenario: 筛选参数按需拼装
- **WHEN** 调用事件列表并只传入 `action`、`shelf_id`、`levels`、`limit`
- **THEN** 请求只包含这些查询参数，未传入的参数不出现在 URL 中

#### Scenario: 游标分页原样回传
- **WHEN** 上一页响应返回 `next_cursor`
- **THEN** 下一页请求原样把该值作为 `cursor` 传入，接口层不自行拼装或修改游标

#### Scenario: 人物标识编码
- **WHEN** `human_id` 含需要转义的字符并作为路径参数
- **THEN** 请求路径对该值做百分号编码

### Requirement: 媒体 URL 口径
接口层 SHALL 为录像、关键帧、人物封面提供 URL 拼装函数，返回带 `/api/v1` 前缀的媒体路径；对应 `*_available` 为 false 时 SHALL 返回 `null`，且接口层自身不发起媒体请求。

#### Scenario: 媒体不可用
- **WHEN** 关键帧的 `image_available` 为 false
- **THEN** 关键帧媒体函数返回 `null`，不产生请求

#### Scenario: 媒体可用
- **WHEN** 录像的 `media_available` 为 true
- **THEN** 录像媒体函数返回 `/api/v1/recordings/{recording_id}/media` 形式的路径

### Requirement: 孪生快照与增量
接口层 SHALL 提供 `GET /twin/snapshot` 与 `GET /twin/events?after_id=&limit=`，返回类型与文档 6.1、6.2 一致；增量响应包含计算字段 `next_after_id`。

#### Scenario: 增量轮询
- **WHEN** 以 `after_id` 调用孪生增量接口
- **THEN** 返回 `id > after_id` 的事件与 `next_after_id`，调用方可直接回写游标

### Requirement: Agent 对话流式调用
接口层 SHALL 提供 `POST /agent/chat` 的 SSE 调用，解析 `delta`、`citation`、`done`、`error` 四类事件并分发给调用方；停止方式为中断连接，不另设停止接口；默认空闲 30 秒超时并中断。

#### Scenario: 正常流式结束
- **WHEN** 服务端依次发送 `delta`、`citation`、`done`
- **THEN** 调用方依次收到增量文本、结构化引用与结束事件

#### Scenario: 用户停止
- **WHEN** 调用方触发 `AbortController.abort()`
- **THEN** 连接中断且不抛出非中断类错误

#### Scenario: 空闲超时
- **WHEN** 30 秒内没有收到任何事件
- **THEN** 接口层中断连接并抛出 `agent_timeout` 错误

### Requirement: 错误映射
接口层 SHALL 把文档第 1 节的错误体 `{code, message, request_id, details?}` 映射为 `ApiError(status, code, request_id)`，网络失败映射为 `ApiError(0, "network_unavailable")`。

#### Scenario: 行级资源不存在
- **WHEN** 服务端返回 404 且 `code` 为 `not_found`
- **THEN** 抛出 `ApiError`，其 `status` 为 404、`code` 为 `not_found`、`requestId` 为响应中的 `request_id`

#### Scenario: 网络不可用
- **WHEN** 请求无法建立连接
- **THEN** 抛出 `ApiError`，其 `status` 为 0、`code` 为 `network_unavailable`

### Requirement: 本地样例数据模式
在后端实现这些接口前，接口层 SHALL 在 mock 模式下返回与文档同形状的本地样例响应，派生字段按文档 2.2 的公式计算；real 模式 SHALL 请求 `${baseUrl}${path}`。

#### Scenario: mock 模式
- **WHEN** 服务配置为 mock 模式并调用事件详情
- **THEN** 返回本地样例的事件、录像、关键帧与人物封面可用性，不发起网络请求

#### Scenario: real 模式
- **WHEN** 服务配置为 real 模式并调用事件详情
- **THEN** 请求发往配置的服务地址与文档路径

### Requirement: 不影响现有页面
新增接口层 SHALL NOT 被任何页面或组件引用，且 SHALL NOT 修改现有 `client.ts`、`types.ts`、`mock.ts` 与页面代码。

#### Scenario: 页面行为不变
- **WHEN** 新增接口层后运行类型检查与生产构建
- **THEN** 类型检查通过，页面渲染与交互与变更前一致

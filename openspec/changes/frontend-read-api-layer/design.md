# 设计

## 文件划分

新增三个文件，均在 `Frontend_web/H5/src/api/`，不改动现有文件：

| 文件 | 职责 |
| --- | --- |
| `readTypes.ts` | `FRONTEND_API.md` 第 8 节的类型（`Action`、`Presence`、`PersonProfile`、`EventItem`、`RecordingInfo`、`FrameInfo`、`EventDetail`、`Citation`、`ChatMessage`、`TwinPerson`、`TwinSnapshot`）与各接口的查询参数类型 |
| `readClient.ts` | 调用入口：mock/real 分流、请求拼装、错误映射、媒体 URL 拼装、Agent SSE 解析 |
| `readSample.ts` | 本地样例数据与派生字段计算，形状与文档示例一致 |

页面不引用这些文件，因此不进入打包产物，页面行为不变。

## 模式分流

复用 `client.ts` 已导出的 `getServiceConfig()` 与 `isMockMode()`：mock 模式返回 `readSample.ts` 的样例，real 模式请求 `${baseUrl}${path}`。不新增配置项与设置入口。

## 请求与错误

- 只读接口用 `GET`，参数经 `URLSearchParams` 拼装，值为 `undefined`/`null` 时不传；`human_id` 入路径时用 `encodeURIComponent`。
- 响应错误体按文档第 1 节解析为 `{code, message, request_id, details?}`，映射为 `ApiError(status, code, request_id)`；网络失败映射为 `ApiError(0, "network_unavailable")`，与现有 `client.ts` 一致。
- 游标分页原样回传 `next_cursor`，不自行拼装 cursor。
- 时间入参由调用方换算为 ISO 8601 UTC（毫秒、`Z` 结尾）。

## 媒体

三个媒体接口（录像、关键帧、人物封面）只提供 URL 拼装函数，返回带 `/api/v1` 前缀的路径或 `null`，不发起请求；`*_available` 为 false 时返回 `null`，由调用方显示占位。

## Agent 对话

`streamAgentChat(body, handlers, signal)`：POST JSON + `Accept: text/event-stream`，按 `\n\n` 分块解析 `event:` 与 `data:`，分发 `delta`、`citation`、`done`、`error` 四类事件；停止即 `AbortController.abort()`，不另设停止接口。空闲超时默认 30 秒，超时抛 `ApiError(0, "agent_timeout")` 并中断。

## 样例数据

`readSample.ts` 与文档示例对齐：事件 `21`（interaction，货架 `E3` 第 3 层）、录像 `11`、关键帧 `31`–`35`、人物 `person-a-001`；另含 `in`/`out` 事件、`human_id` 为 `null` 的事件、媒体缺失的帧与封面，用于覆盖边界。派生字段（`duration_ms`、`offset_seconds`、`frame_index`、`captured_at`、`frame_offset_seconds`、`presence`、`event_count` 等）按文档 2.2 的公式在样例侧计算，保证与后端口径一致。

## 影响范围

- 新增 3 个文件；不改动页面、组件、样式与构建配置。
- `tsc --noEmit` 覆盖新文件；生产构建产物不变（未被引用）。
- 后端实现这些接口前，real 模式调用会返回 404；接入前提是后端按 `FRONTEND_API.md` 实现。

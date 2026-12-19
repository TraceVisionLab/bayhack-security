# 前端只读接口层（对齐 FRONTEND_API.md）

## 背景

`Frontend_web/FRONTEND_API.md` 定义了 11 个前端只读接口（事件列表与详情、人物列表与详情、首页汇总、三个媒体接口、Agent 对话 SSE、孪生快照与增量），但 `Backend/` 目前只实现了 `openapi.yaml` 里的 3 个边缘上报接口（`POST /person-profiles`、`POST /person-profiles/exists`、`POST /edge/recordings`），文档也写明前端不调用它们。

H5 现有接口层 `src/api/client.ts` + `src/api/types.ts` 是另一套契约（摄像头、分组、区域、录像、证据、审核、告警、Agent 会话与运行），与 `FRONTEND_API.md` 的字段和口径不一致，页面目前全部依赖这套本地演示数据。

## 目标

- 在 H5 新增一套与 `FRONTEND_API.md` 一致的接口层：类型、请求调用、游标分页、媒体 URL 拼装、错误映射、Agent SSE 解析。
- 在后端未实现这些接口前，由本地样例数据提供同形状响应，便于验证字段与派生口径。
- 复用现有服务配置（mock/real、baseUrl、bearer）与 `ApiError`，不引入新的配置入口。

## 非目标

- 不修改任何页面、组件与现有 `client.ts` / `types.ts` / `mock.ts` 契约。
- 不修改 `Backend/`，不实现文档 7.2 节的降级（告警、审核、设备状态、云台语音、会话历史等保持现状）。
- 不把 AI 追溯页改为 SSE 流式对话，只提供接口函数。
- 不接入鉴权，不实现登录/注册的真实请求。

# 对话页接入真实 Agent 会话

## Why

H5 的 `/trace` 目前使用演示数据和旧版 `conversations/plans/runs` 契约。后端已实现持久化会话、SSE 对话、事件及媒体查询，需要将追溯助手接入这些接口，支持实际的前后端联调和证据核查。

## What Changes

- `/trace` 默认连接真实后端，保留 `VITE_TRACE_MODE=mock` 演示入口，沿用现有页面布局、输入区、气泡、范围选择、历史抽屉和证据卡样式。
- 真实模式发送问题后直接发起有状态 SSE 对话，实时显示回答与引用，支持停止、失败提示和用户主动重试。
- 从真实事件列表提取录像与货架范围，默认允许不限范围提问，选定的范围按后端 `scope` 字段提交。
- 使用服务端会话 ID 和持久化历史支持多轮对话、新建会话、历史分页与继续对话。
- 引用按实际返回的事件及关键帧展示，点击证据卡在对话页内打开真实事件、关键帧和录像抽屉。
- 调整 H5 开发代理以适配 Compose 默认宿主机端口 18000，保留后端地址配置能力。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

- `agent-conversation` 添加 H5 有状态对话、范围选择、会话历史、流式交互和真实证据展示的前端行为要求。

## Impact

- H5 追溯页及其专用 API 类型、请求层、SSE 处理、媒体展示组件、联调配置和说明文档。
- 复用 `POST/GET /agent/sessions`、`GET /agent/sessions/{id}/messages`、`POST /agent/sessions/{id}/chat`、事件查询和媒体接口。后端 API、数据库结构及 Agent 运行时沿用当前实现。
- 其他页面继续遵循现有全局数据源设置。`trace-assistant-render` 与 `frontend-read-api-layer` 为独立的待实施变更，其涉及旧运行流程的任务需要结合本次接入后的真实模式契约另行评估。

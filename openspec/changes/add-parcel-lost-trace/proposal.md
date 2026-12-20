# Proposal

## Why

对话页（AI 追溯）目前只能按事件逐条引用回答，无法支撑"快递丢失"这一核心追溯场景：用户报出快递单号后，系统已有 `POST /parcels/lost-search` 能收敛出锚点货架层与时间窗内的候选人，但该能力没有接入对话链路，前端也没有"人物 → 事件视频时间线"的呈现方式。用户需要在不改动边缘采集上报接口的前提下，在对话框内直接看到"这段时间谁碰过这个位置"，并一键回放每个人的相关视频片段。

## What Changes

- Agent 新增第 4 个只读 MCP 工具 `bayhack_parcel_lost_search(parcel_no)`：按单号派生入库锚点、时间窗（入库时刻至查询时刻，被出库截断）与窗口内在锚点货架层有过交互的人物摘要，并登记到本轮工具 trace。
- 新增引用标记 `[[cite:parcel=<单号>]]`：服务端仅放行本轮工具 trace 中登记过的单号，并据此构建结构化"丢失追溯"结果（含人物 icon、每人事件时间线与媒体 URL）。
- SSE 协议新增 `trace` 事件承载结构化追溯结果；助手消息新增 `attachments` 字段持久化该结果，历史恢复时原样回放。
- 系统提示词放开"丢失追溯"表述：允许陈述包裹入库位置、时间窗与该位置的交互人物，但仍不得认定责任或断言某人取走了包裹。
- 前端对话页在助手回答下方渲染"人物 icon 行"：按 `human_id` 去重，每人一个 icon（图像取该人物窗口内事件关键帧的确定性伪随机一张，回退档案封面，再回退占位），未识别人物的事件合并为一个"未识别"icon。
- 点击 icon 弹出时间线 Sheet：顶部单一播放器，下方按时间排列该人物的交互事件节点（时间、货架层、关键帧缩略图），点击节点切换录像源并定位到事件偏移。
- 新增迁移 `009` 为 `agent_messages` 增加 `attachments JSONB` 列；不触碰四张核心表与包裹表。
- 边缘采集上报接口（`POST /person-profiles`、`/person-profiles/exists`、`/edge/recordings`、`/parcels/scan-records`）与现有 `POST /parcels/lost-search` 契约保持不变。

## Capabilities

### New Capabilities

（无）

### Modified Capabilities

- `agent-conversation`：工具数量由 3 个增至 4 个并新增单号登记；SSE 事件由四类增至五类（新增 `trace`）；引用校验扩展到 `cite:parcel`；助手消息持久化并回放 `attachments`；系统提示词允许丢失追溯表述。
- `parcel-tracking`：新增丢失追溯人物时间线派生要求（按 `human_id` 去重、每人事件时间线、确定性随机关键帧 icon 与回退、未识别人物合并），复用现有锚点与窗口口径且保持只读。
- `database-schema`：新增迁移 `009` 为 `agent_messages` 增加 `attachments` 列，核心表与包裹表不变。

## Impact

- 后端：`migrations/009_agent_attachments.sql`（新）、`app/domain/lost_trace.py`（新）、`app/agent/tools.py`、`app/agent/runtime.py`、`app/routes/agent.py`、`tools/mcp_servers/bayhack_readonly.py`。
- 前端：`src/api/agentTypes.ts`、`src/api/agentStream.ts`、`src/pages/AgentPage.tsx`、`src/components/LostTrace.tsx`（新）、`src/styles.css`。
- 测试：Agent 运行时单元测试、Agent 集成测试、新增 lost trace 领域测试。
- 不涉及：边缘设备 SDK、`POST /parcels/lost-search` 的请求与响应契约、现有 citation 卡片渲染。

# Design

## Context

动机见 proposal.md。与本设计直接相关的现状：

- 对话链路是「模型调工具 → 输出引用标记 → 服务端按本轮工具 trace 校验 → 结构化 SSE 事件 → 前端渲染」。`TurnTrace` 以 JSONL 文件记录本轮工具返回过的 `(event_id, action_detail_id)`，MCP 子进程与后端进程共写同一文件；`CitationMarkerParser` 负责把 `[[cite:event=…]]` 从流式文本中剥离并保留跨 chunk 的半截缓冲。
- `POST /parcels/lost-search` 已定义锚点、窗口（含出库截断）、货架层命中判定与 `human_id` 分组口径，但结果只有候选人的 `event_ids`，没有事件时间线细节、媒体地址与人物 icon，且未接入对话链路。
- 工具层（`app/agent/tools.py`）刻意不返回 `cover_path`、`image_path`、`file_path`，媒体地址只在前端读取层由 `app/domain/derive.py` 的 `cover_url`、`frame_media_url`、`recording_media_url` 派生。
- `agent_messages` 已有 `citations JSONB` 列；助手消息通过 `_message_item` 回放。
- 前端 `AgentEvidence` 已有「卡片 → Sheet → `RecordingPlayer`（按 `offset_seconds` seek）」的展示方式，`Sheet`、`Tag`、`agentMediaUrl`、`timeLabel` 可直接复用。
- `shelf_id` 自迁移 `008` 起为 INTEGER；`parcel_no` 允许任意 1–100 个非控制字符。

## Goals / Non-Goals

**Goals:**

- 复用现有引用校验机制，把「快递丢失」做成可校验、可回放的结构化附件，而不是模型自由发挥的文本。
- 领域口径与 `lost-search` 保持一致（锚点、出库截断、层命中判定、未知层不计入），避免两个入口给出不同答案。
- 前端复用现有 Sheet / 播放器 / 缩略图组件模式，新增的只有人物 icon 行与时间轴节点。

**Non-Goals:**

- 不重构 `POST /parcels/lost-search` 的实现（契约与行为保持不变，见决策 3）。
- 不新增独立的 REST 追溯接口；附件只经 SSE 下发并随消息持久化。
- 不处理 `unknown_level_events`（层未知待核事件）进入人物时间线；它们仍只在 `lost-search` 中出现。
- 不做时间线虚拟滚动与分段加载；命中事件数量沿用 `lost-search` 的不设上限口径。

## Decisions

### 1. 由模型调工具、服务端校验 trace，而不是服务端正则或前端识别

**选择**：新增 MCP 工具 `bayhack_parcel_lost_search(parcel_no)`，模型从自然语言中提取单号并调用；工具把单号写入本轮 trace；模型输出 `[[cite:parcel=<单号>]]`；服务端只在 trace 登记过该单号时放行并构建附件。

**理由**：单号没有格式约束，正则识别不可靠；该路径与现有 `cite:event` 完全同构，防编造机制天然覆盖新标记。

**备选**：服务端用关键词 + 单号规则预处理（误判风险，绕开 trace 校验）；前端识别后直接调 REST（与回答割裂、规则脆弱）。均否决。

### 2. 领域函数输出「带行键的中间结构」，由两个调用方各自投影

**选择**：新建 `app/domain/lost_trace.py`，`lost_trace(conn, parcel_no, as_of)` 一次查询返回中间结构：锚点、窗口、按 `human_id` 分组的人物（每人含 `human_id`、档案封面可用性、按时间升序的事件列表、选定的 icon 行键）、合并的未识别条目、结论。事件项携带 `event_id`、`action`、`started_at`、`recording_id`、`camera_id`、`levels`、录像开始时刻、首个可用关键帧的 `action_detail_id`。icon 行键为 `(event_id, action_detail_id)` 或「封面」或「无」。

- 工具层投影：去掉行键与时间戳以外的存储相关信息，只给模型人类可读摘要（人物、事件数、时间线时刻），并登记单号到 trace。
- 路由层投影：用 `derive.py` 的 helper 把行键变成 `media_url` / `thumbnail_url` / `icon_url`，用 `offset_seconds(event_started_at, recording_started_at)` 计算偏移。

**理由**：工具层维持「不返回路径」的既有契约；路由层是唯一派生 URL 的地方，与前端读取层口径一致；一次查询避免两套 SQL 漂移。

### 3. 不复用 `lost-search` 的 SQL，独立实现同口径查询

**选择**：`lost_trace.py` 独立实现锚点、出库截断与命中查询（`COALESCE(e.shelf_id, 首条 action_details.shelf_id)`，层同理），不改 `parcels.py`。

**理由**：`lost-search` 已归档稳定且有集成测试覆盖；两者查询形状不同（分组 + 时间线 + 关键帧 + 封面），强行抽公共函数会改动已归档接口的实现。代价是口径重复，通过在同一测试文件中对同一数据集断言两个入口的人物集合一致来守护。

**备选**：抽出共享查询函数供两处调用（改动已归档实现，收益不足以承担回归风险）。否决。

### 4. 确定性伪随机 icon

**选择**：对每个人物，把其窗口内全部可用关键帧按 `(事件 started_at, action_detail id)` 排序，用 `random.Random(f"{human_id}\x1f{parcel_no}").randrange(n)` 取索引；无关键帧回退档案封面；再无则为空。未识别条目取按时间最早的一张可用帧。

**理由**：`ORDER BY random()` 会让同一消息刷新后 icon 跳变，且与「附件持久化快照」语义冲突；以 `(human_id, parcel_no)` 为种子在重复查询时稳定，又满足「随机选一张」的视觉多样性。

### 5. trace 文件兼容扩展

**选择**：trace JSONL 新增行形态 `{"parcel_no":"…"}`；`TurnTrace` 增加 `_parcels` 集合、`record_parcel()`、`allowed_parcel()`，`_refresh_from_file` 同时解析两种行（`event_id` 为整数的行进事件集合，`parcel_no` 为字符串的行进单号集合）。MCP 侧新增 `_trace_parcel()` 写同一文件。

**理由**：文件格式向后兼容，旧格式行仍被正确解析，无需迁移或版本号。

### 6. 标记解析器引入类型化标记

**选择**：`MARKER_RE` 扩展为 `event=(\d+)(?::detail=(\d+))?` 或 `parcel=([^\]]+)`；`feed` 返回 `list[CitationMarker]`（`NamedTuple`：`kind`、`event_id`、`action_detail_id`、`parcel_no`），`emit_raw` 按 `kind` 分发到 `_validate_marker` 或 `_validate_parcel`。

**边界**：单号含 `]` 时标记无法匹配，模型只能用文字描述（工具摘要仍可见）。该情形极罕见，接受。

### 7. 附件随消息持久化为快照

**选择**：`agent_messages.attachments JSONB` 保存本轮全部已发送的 `trace` 事件载荷（含当时的窗口右界与媒体地址）；`_message_item` 回放。无状态入口发送 `trace` 事件但不落库（与 citations 一致）。

**理由**：窗口右界是查询时刻，持久化即「当时的追溯结论」，历史回放不应随时间漂移。媒体地址基于行主键而非存储路径，不会因文件搬迁失效。

### 8. 工具错误以结构化文本返回、不登记 trace

**选择**：领域函数在单号未登记 / 从未入库时抛 `ApiError`（404 / 422）；MCP 工具层捕获后返回 `{"error": code, "message": …}` 文本结果且不登记单号；模型据此如实回答。路由层构建附件时同样捕获异常并跳过该标记（防御性，正常路径不会触发）。

### 9. 系统提示词调整

工具清单增加第 4 个工具；引用纪律增加 `[[cite:parcel=单号]]`（每个单号一次，紧跟在描述该包裹追溯结果的句子后）；把「不得下丢失结论」改写为「不得断言某人取走了某件物品或认定责任；涉及快递丢失须先调用单号工具，只陈述工具返回的入库位置、时间窗与交互人物」。

### 10. 前端结构

- `agentStream.ts`：新增 `isTrace` 严格校验（与 `isCitation` 同风格）与 `trace` 事件分支。
- `agentTypes.ts`：`AgentTrace`、`AgentTracePerson`（含 `timeline: AgentTraceEvent[]`、`icon_url`、`icon_source`）、`AgentTraceEvent`（含 `media_url`、`offset_seconds`、`thumbnail_url`）；`AgentMessage` 增 `attachments`。
- `components/LostTrace.tsx`：`LostTraceStrip` 渲染 icon 行（已建档人物 + 可选「未识别」），每个 icon 为圆形头像 + 短标签，`human_id` 作为 key；`PersonTimelineSheet` 为单一 `<video controls preload="metadata">` + 时间轴节点列表，点击节点设置当前事件并在 `loadedmetadata` 时 seek 到 `offset_seconds`；缩略图复用 `agentMediaUrl` 与失败占位。
- `AgentPage.tsx`：`ChatEntry` 增 `attachments`，流式过程中追加，历史恢复时从消息读取；渲染顺序为文本 → 人物 icon 行 → 既有 citation 卡片。

## Risks / Trade-offs

- [模型未调用工具却输出 `cite:parcel`] → 与 `cite:event` 同样被 trace 校验丢弃，不产生附件；提示词明确要求先调工具。
- [窗口内命中事件极多导致附件过大] → 与 `lost-search` 口径一致不设上限；附件中每事件只保留必要字段，前端单一播放器避免并发加载；若后续出现性能问题再引入上限与分页（需规范变更）。
- [口径与 `lost-search` 漂移] → 同一测试文件内对同一数据集断言两个入口的人物集合与窗口一致。
- [单号含 `]` 无法被标记匹配] → 罕见；模型仍可文字描述；记录为已知边界。
- [持久化附件体积增长] → 仅助手消息且只在丢失追溯轮次产生；JSONB 存储，不做索引。

## Migration Plan

1. 应用迁移 `009_agent_attachments.sql`：`ALTER TABLE agent_messages ADD COLUMN IF NOT EXISTS attachments JSONB NOT NULL DEFAULT '[]'` 并加 `jsonb_typeof = 'array'` 约束；回滚脚本 `009_rollback.sql` 删除该列。
2. 部署后端（迁移由 `entrypoint.sh` 既有流程自动应用）。
3. 部署前端。旧前端收到未知 `trace` 事件会按现有逻辑抛 `invalid_response`，因此前后端需同批发布；新前端对旧后端无影响（不会收到 `trace`）。

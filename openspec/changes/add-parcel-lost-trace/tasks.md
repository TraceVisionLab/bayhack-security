# Tasks

## 1. 数据库迁移

- [x] 1.1 新增 `Backend/migrations/009_agent_attachments.sql`（`agent_messages` 增加 `attachments JSONB NOT NULL DEFAULT '[]'` 并约束 `jsonb_typeof = 'array'`）与 `009_rollback.sql`（删除该列）；验证：在容器内依次应用 001–009 后 `\d agent_messages` 含 `attachments` 列，既有行值为 `[]`，写入非数组值被拒绝，其他表列集合不变

## 2. 后端领域：丢失追溯人物时间线

- [x] 2.1 新建 `Backend/app/domain/lost_trace.py`：实现 `lost_trace(conn, parcel_no, as_of)` 的锚点查询、出库截断窗口、锚点货架层命中事件查询（`COALESCE` 事件级/首条动作详情）与 `location_incomplete` / `parcel_never_inbound` / `parcel_not_registered` 分支；验证：新增 `Backend/tests/test_lost_trace_integration.py` 覆盖未登记单号 404、无入库流水 422、锚点层为空返回 `location_incomplete`
- [x] 2.2 在 `lost_trace.py` 中实现按 `human_id` 分组、每人事件按 `started_at` 升序的时间线（含录像开始时刻与首个可用关键帧 id）以及未识别事件合并条目；验证：测试断言同一人物只出现一次、时间线升序、零帧事件仍列入、未识别事件合并为单一条目且无未识别事件时不出现
- [x] 2.3 实现 icon 选择：每人按 `(human_id, parcel_no)` 种子对可用关键帧确定性伪随机选一张，回退档案封面，再回退为空；未识别条目取按时间最早的可用帧；验证：测试对同一数据调用两次得到相同 icon 行键，无关键帧时来源为封面，两者皆无时为空
- [x] 2.4 编写口径守护测试：对同一数据集分别调用 `POST /parcels/lost-search` 与 `lost_trace`，断言窗口起止、`anchor_outbound_at` 与候选 `human_id` 集合一致；验证：测试通过

## 3. Agent 运行时：标记解析与单号 trace

- [x] 3.1 在 `Backend/app/agent/runtime.py` 中扩展 `TurnTrace`：新增 `record_parcel()`、`allowed_parcel()`，`_refresh_from_file` 兼容解析 `{"parcel_no": …}` 行与既有事件行；验证：`test_agent_runtime_unit.py` 新增用例——写入含单号行与事件行的 trace 文件后 `allowed_parcel` 返回真、`allowed` 对未登记事件返回假
- [x] 3.2 引入 `CitationMarker` 类型并扩展 `MARKER_RE` 与 `CitationMarkerParser.feed`，识别 `[[cite:parcel=<单号>]]` 且保留跨 chunk 半截缓冲行为；验证：单元测试覆盖 `cite:parcel` 完整标记被剥离、拆成两个 chunk 的标记仍被识别、`cite:event` 既有用例不变
- [x] 3.3 更新 `_SYSTEM_INSTRUCTIONS`：工具清单增加 `mcp__bayhack__bayhack_parcel_lost_search`，引用纪律增加 `[[cite:parcel=单号]]`（每单号一次），改写禁止「丢失」结论的条款为禁止断言取走物品或认定责任、要求涉及快递丢失先调用单号工具；验证：`test_agent_runtime_unit.py` 断言提示词含新工具名与 `cite:parcel`

## 4. MCP 工具与工具层投影

- [x] 4.1 在 `Backend/app/agent/tools.py` 新增 `parcel_lost_search(conn, parcel_no)`：调用 `lost_trace` 并投影为无路径、无 URL 的人类可读摘要（锚点、窗口、人物与事件时刻、未识别条目、结论与说明），捕获 `ApiError` 转为 `{"error": code, "message"}`；验证：新增工具层单元/集成测试断言摘要不含 `cover_path`、`image_path`、`file_path`、`/api/v1/`
- [x] 4.2 在 `Backend/tools/mcp_servers/bayhack_readonly.py` 注册 `bayhack_parcel_lost_search`（`parcel_no` 必填字符串），调用工具层、成功时通过新增 `_trace_parcel()` 把 `{"parcel_no": …}` 写入 `AGENT_TOOL_TRACE`，不与 `scope` 取交集；验证：新增 MCP 集成测试——以 stdio 驱动脚本调用工具后 trace 文件含该单号行，单号未登记时返回 `error` 且 trace 无该单号

## 5. Agent 路由：trace 事件与附件持久化

- [x] 5.1 在 `Backend/app/routes/agent.py` 中新增 `_validate_parcel()`（校验 trace 后调用 `lost_trace` 并用 `derive.py` 派生 `media_url`、`thumbnail_url`、`icon_url` 与 `offset_seconds`），`emit_raw` 按 `CitationMarker.kind` 分发，`attachments` 去重后以 `trace` SSE 事件发送；验证：`test_agent_integration.py` 新增用例——`FakeRuntime` responder 先 `trace.record_parcel` 再输出 `cite:parcel`，客户端收到一个 `trace` 事件且人物按 `human_id` 无重复、每事件含 `media_url` 与 `offset_seconds`
- [x] 5.2 实现伪造单号标记丢弃与重复标记合并；验证：集成测试断言未登记单号的标记不产生 `trace` 事件且可见文本不含标记，同一单号两个标记只产生一个 `trace` 事件
- [x] 5.3 扩展 `_insert_assistant` 与 `_message_item`：助手消息落库 `attachments`，历史读取返回 `attachments` 数组（旧消息为 `[]`）；验证：集成测试断言有状态轮次结束后历史中助手消息 `attachments` 等于已发送的 `trace` 集合，无状态入口发送 `trace` 事件但 `agent_messages` 行数不变
- [x] 5.4 扩展 `_active_state` 之外的 SSE 生成器以转发 `trace` 事件并保持 `done` 终态唯一；验证：集成测试断言事件顺序为 `delta`/`citation`/`trace` 交错后恰好一个 `done`

## 6. 前端 API 层

- [x] 6.1 在 `Frontend_web/H5/src/api/agentTypes.ts` 新增 `AgentTrace`、`AgentTracePerson`、`AgentTraceEvent` 类型，`AgentMessage` 增加 `attachments`，`AgentStreamEvent` 增加 `trace` 分支；验证：`npm run build` 类型检查通过
- [x] 6.2 在 `Frontend_web/H5/src/api/agentStream.ts` 新增 `isTrace` 严格校验（单号、锚点、窗口、人物 `human_id`、时间线事件 id/录像 id/偏移、URL 可空）并解析 `trace` 事件；验证：构建通过，且既有 `parseEvent` 对未知事件名仍返回 `null`

## 7. 前端组件与对话页

- [x] 7.1 新建 `Frontend_web/H5/src/components/LostTrace.tsx`：`LostTraceStrip` 渲染人物 icon 行（已建档人物按 `human_id` 为 key，可选「未识别」条目，icon 使用 `agentMediaUrl` 并在失败或为空时显示占位），点击打开 `PersonTimelineSheet`；验证：`npm run build` 通过，组件对 `icon_url` 为 `null` 的条目渲染占位
- [x] 7.2 在 `LostTrace.tsx` 实现 `PersonTimelineSheet`：顶部人物信息与单一 `<video controls preload="metadata">`，点击时间轴节点切换录像源并在 `loadedmetadata` 时 seek 到 `offset_seconds`，节点显示时刻、货架层与缩略图，末尾标注窗口结束；验证：构建通过，切换节点时播放器 `src` 更新且 `currentTime` 被定位
- [x] 7.3 在 `Frontend_web/H5/src/pages/AgentPage.tsx` 中为 `ChatEntry` 增加 `attachments`，流式 `trace` 事件追加，历史恢复时从 `AgentMessage.attachments` 读取，助手气泡按「文本 → 人物 icon 行 → citation 卡片」顺序渲染；验证：构建通过，历史会话恢复后人物 icon 行可见
- [x] 7.4 在 `Frontend_web/H5/src/styles.css` 增加人物 icon 行、头像占位、时间轴节点与播放器容器样式并复用既有变量；验证：`npm run build` 通过，`prefers-reduced-motion` 下无新增动画

## 8. 集成验证

- [x] 8.1 在容器内运行后端全部测试（`test_agent_runtime_unit.py`、`test_agent_integration.py`、`test_lost_trace_integration.py`、`test_parcels_integration.py`、`test_shelf_migration.py`）；验证：全部通过，且 `test_parcels_integration.py` 无需修改（`lost-search` 契约不变）
- [x] 8.2 运行 `cd Frontend_web/H5 && npm run build`；验证：类型检查与生产构建通过
- [x] 8.3 运行 `openspec validate add-parcel-lost-trace --strict`；验证：无错误
- [x] 8.4 在 `Backend/docs/FRONTEND_API.md` 或对话接口说明中补充 `trace` SSE 事件与 `attachments` 字段说明；验证：文档中的字段名与 `agentTypes.ts` 一致

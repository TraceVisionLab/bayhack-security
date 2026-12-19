# 设计

## 1. 运行阶段：真实进度 + 轮询

- `confirmPlan` 调用 `startRun`；若返回 `run.status === "running"`，以 400ms 间隔轮询 `getRun(runId)`，直到 `completed` / `stopped` / `failed`。轮询用 `AbortController`，用户停止、turn 卸载、页面卸载时中断。
- 轮询期间把最新 `run` 写回对应 turn，UI 用 `run.progress` 渲染；后端未返回 `progress` 时回退到现有 `TOOL_STEPS` 逐步动画，避免空白。
- 工具名 → 中文标签：

| tool | 标签 |
| --- | --- |
| `load_skill` | 加载核查流程 |
| `search_events` | 检索区域事件 |
| `semantic_search_events` | 语义检索事件 |
| `get_event` | 读取事件详情 |
| `get_evidence` | 读取关键帧资料 |
| `read_recording` | 读取录像信息 |

- 状态 → 图标：`running` 转圈、`completed` 打勾、`failed` 红色、`unavailable` / `cancelled` 灰色。
- 进度条 = 已完成工具数 / 工具总数；右侧计时 `m:ss`，从确认时刻起算，终态即停。
- mock：`mockStartRun` 返回 `status: "running"` 且 `progress` 只含前两步；`mockGetRun` 每次推进 1–2 个工具调用，约三次轮询后返回 `completed`。`Run` 形状不变。

## 2. 分阶段渲染

| 阶段 | 元素 | 呈现 |
| --- | --- | --- |
| `pending` | 用户气泡 + 计划骨架 | 气泡弹入 180ms；骨架 shimmer |
| `draft` | 计划卡 | `query_text` 淡入；步骤逐条 60ms 错峰；按钮按压反馈 |
| `running` | 进度条 + 工具步骤 + 计时 | 进度条宽度过渡；步骤状态切换淡入；计时每秒跳动 |
| `done` | 结论摘要 | 打字机 14ms/字，点击气泡跳过 |
| `done` | 统计条 | 事件数 / 关键帧数 / 引用证据数 count-up 600ms |
| `done` | 事件卡 | 每张 90ms 错峰上浮淡入；关键帧占位 → 淡入 |
| `done` | 底部引用说明 | 全部卡片入场后淡入 |

实现：CSS keyframes + `--stagger` 变量；打字机与 count-up 用两个小 hook（`useTypewriter`、`useCountUp`），`prefers-reduced-motion` 下直接给终值。

## 3. 加载态清单

- 首屏（station 未就绪）：欢迎区标题骨架 + 3 条 prompt 骨架，替换整块 spinner。
- 计划生成中：3 行骨架 + 「正在生成分析计划…」。
- 事件卡摘要：`getEvent` 返回前显示两行骨架；失败保持现状（静默，卡片仍按 payload 渲染）。
- 关键帧：`EvidenceFrame` 外层包 `.frame-slot`，先显示 shimmer 占位，再淡入（程序化绘制是同步的，用 160ms 延迟呈现「渲染中」过程；reduced-motion 下不延迟）。
- 历史会话 Sheet：3 条骨架。
- 按钮进行中：发送中 spinner（已有）；停止中 spinner + 禁用。

## 4. 交互展示

- 结果卡：hover 抬升 + 阴影、按下缩放、右上角箭头提示；点击仍跳转事件详情。
- 失败态：`run.error` 或请求异常显示 `errorMessage` + 「重试」按钮，重试 = 用同一 plan 重新 `startRun`。
- 停止：`stopRun` 后渲染 `run_status` 卡（已停止）与已有卡片，状态文案不再显示「核查完成」。
- 补渲染 `run_summary` 卡与 `run_status` 卡（目前未渲染）。

## 5. 样式

新增 `.trace-skeleton`、`.frame-slot`、`.run-progress`、`.run-timer`、`.result-stats`、`.stagger` 等类；全部动效在 `@media (prefers-reduced-motion: reduce)` 下关闭并直接呈现终态。不引入新依赖。

## 6. 影响范围

- 改动：`src/pages/AssistantPage.tsx`、`src/api/mock.ts`、`src/components/EvidenceFrame.tsx`、`src/components/ui.tsx`（新增骨架组件）、`src/styles.css`
- 不改：`src/api/client.ts`（`getRun` 已存在）、`src/api/types.ts`、其他页面

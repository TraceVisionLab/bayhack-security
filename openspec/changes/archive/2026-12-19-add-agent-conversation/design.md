# Design

## Context

后端现状：单容器（supervisord 跑 PostgreSQL 16 + 单进程 uvicorn）、裸 psycopg3 连接池、手工 SQL 迁移（启动时按文件名顺序执行 `migrations/*.sql`）、`Settings` 为手写 dataclass、错误体为扁平 `{"code","message","request_id"}`、路由统一挂 `admit` 准入点（MVP 直通）、分页为游标口径（`id` 倒序 + `next_cursor`）。前端契约 `FRONTEND_API.md` 第 5 节已定义无状态流式对话、四类 SSE 事件、三个只读工具与引用纪律；`DATABASE_DESIGN.md` 8.3 已预留 `agent_sessions`/`agent_messages` 表结构与启用条件。本设计在此基础上，用 DeepSeek Harness SDK（已核查 PyPI：`deepseek-harness-sdk==0.3.0rc2`，Requires-Python ≥3.10，自带同版本 `deepseek-harness-runtime-bin` 运行时二进制）实现运行时适配。

## Goals / Non-Goals

**Goals:**

- 适配层封装全部 SDK 细节，业务层只依赖「运行一轮、回推增量文本」的窄接口；真实 Harness 与测试用 FakeRuntime 可互换。
- 服务端是会话历史唯一真源：每轮新建临时 Harness 会话并回放历史，不依赖 Harness 内部会话恢复（`resume_session`），避免双存储对账。
- 引用真实性由服务端保证：工具行迹可追溯、citation 字段由数据库行重建、越界引用不透传不落库。
- 断开即停：客户端断开后取消本轮生成，有状态会话保存已收部分文本。

**Non-Goals:**

- 不实现 MCP 之外的工具扩展、Skills、文件上传、工具审批、长期记忆（后续变更）。
- 不实现 Harness 内部会话的跨重启恢复与空闲回收策略；进程重启后进行中的轮次直接失败，不自动续跑。
- 不承诺首包延迟数值；冷启动耗时由实现阶段 PoC 实测后回填配置默认值。

## Decisions

**D1：每轮短命 Harness 会话 + 历史回放，不用 `resume_session`。**
适配层持有一个进程级 `DeepSeekHarness` 实例（串行执行，与设计方案 §5.2 的 MVP 串行约束一致）；每轮 `start_session(f"turn-{uuid}")`，把系统指令、`scope`、历史转录与本轮问题拼成单个 prompt 提交，轮末以 `RunResult.final_response` 为准，通知回调里的增量只作流式预览（按累计文本前缀差分下发，防止快照重复拼接）。备选是按 DB 会话映射 Harness 会话并 `resume_session` 恢复——PoC 已确认 SDK 支持，但双存储一致性（Harness 完成、业务库写入失败如何对账）对单用户 MVP 过重；历史回放的代价是每轮多送一遍历史文本，用「最近 N 条 + 字符上限」截断控制。`dsh_home` 固定在 `AGENT_DATA_ROOT/dsh-home`，`cwd` 用空工作目录；Harness 自带会话被弃用不清理，靠 `dsh_home` 目录整体快照即可，清理策略留待后续变更。

**D2：工具走独立 MCP stdio 服务器进程，权限只读优先、提示词其次。**
三个只读工具实现为 `tools/mcp_servers/bayhack_readonly.py`（纯标准库 JSON-RPC/stdio，实现 `initialize`/`tools/list`/`tools/call`），通过 SDK 的 MCP 配置注入 Harness（具体配置键由实现阶段 PoC 对真实 SDK 确认后写入适配层；PoC 不通则该变更不得合并对话入口）。适配层启动时执行 `/permission read-only` 命令自检，失败即判定运行时不可用。MCP 服务器以与主应用相同的 PG 环境变量连接数据库，只执行 `agent_tools` 中的参数化 SELECT；无任何 Shell/文件工具注册，Harness 内置工具由只读权限预设关闭，MCP 层不提供写路径。备选「在 FastAPI 进程内回调工具」——SDK 的工具执行发生在 Harness 子进程内，进程内回调不可达，故选独立进程。

**D3：行迹文件 + 标记解析 + 数据库重建，三段式 citation 校验。**
模型按系统指令在文本中输出引用标记 `[[cite:event=21:detail=31]]`（关键帧级带 `detail`，事件级省略）。服务端三层把关：① MCP 服务器每次工具返回把可引用键 `(event_id, action_detail_id?)` 追加到本轮行迹文件（JSONL，路径由环境变量传入适配层，轮次唯一）；② 事件适配器从增量文本流中解析完整标记（跨 chunk 未闭合部分在内部缓冲，不下发），标记不进入 `delta` 文本；③ 服务端用标记的 id 回查数据库重建完整 citation 对象（字段一律取自核心表行，不采信模型给出的描述字段），且 `(event_id, action_detail_id)` 必须命中本轮行迹，命中才发 `citation` 事件并计入落库数组，未命中丢弃并记日志。时序上保证工具结果先于引用文本返回，因此标记到达时行迹已齐备（留 200ms 内文件刷新重试以吸收文件落盘延迟）。

**D4：同步阻塞 SDK 在专用线程执行，队列桥接 SSE，取消靠回调抛错 + 关实例。**
`Session.run` 是阻塞调用；在有界线程池（`max_workers=2`，全局串行由运行时锁保证）的线程中执行，`on_notification` 回调把文本增量放入线程安全队列，路由层从队列组装 SSE。客户端断开（`request.is_disconnected()`）时置位取消事件：回调检测到后抛错中断本轮，工作线程收尾关闭该轮会话资源并按「已停止」语义落已收部分文本。备选「仅停止转发、任由后台跑完」会持续烧模型额度且无法满足契约的停止语义，弃用。注意工作线程实际终止依赖回调抛错能中断 SDK 等待循环，此点列入 PoC 验证项；PoC 不通过则降级为「停止转发 + 丢弃结果、不落助手消息」，并同步修订 spec 的断开场景。

**D5：有状态轮次的落库时机——用户消息轮首插入，助手消息轮终同事务插入。**
`chat` 工作线程开始时先插入 user 行（并发互斥也在此刻以进程内会话级集合判定，冲突直接 409 而非入队）；正常结束时单事务插入 assistant 行（`content` 为已校验的纯文本、`citations` 为已放行引用数组）并更新 `agent_sessions.updated_at`；运行失败不插 assistant 行；断开停止插入已收纯文本（`citations` 置 `[]`，与 spec 对齐，理由是停止轮次的引用未经完整时序校验）。无状态入口全程不写会话表。标题缺省时取首条用户消息前 50 字回填 `title`。

**D6：适配项目现有约定，不引入新框架件。**
不引入 SQLAlchemy/Alembic/pydantic-settings/Redis：迁移用手写 `004_agent_sessions.sql` 沿用 `003` 风格；配置扩展现有 `Settings` dataclass（`DEEPSEEK_API_KEY`、`DEEPSEEK_BASE_URL`、`AGENT_MODEL` 默认 `deepseek-v4-flash`、`AGENT_PROVIDER` 默认 `deepseek-official`、`AGENT_PROFILE` 默认 `sdk`、`AGENT_DATA_ROOT` 默认 `/data/agent`、`AGENT_TURN_TIMEOUT_SECONDS` 默认 180、`AGENT_MAX_HISTORY_MESSAGES` 默认 50、`AGENT_MAX_HISTORY_CHARS` 默认 60000）；错误用现有 `ApiError` 扁平错误体（新码仅 `session_busy`）；校验复用 `validation.py`（未知字段 422、`parse_action_filter` 等）；历史接口因聊天转录必须按时间正序，用 `after_id` 升序游标（对全局倒序游标口径的显式例外，仅限此端点）。

**D7：运行时可用性预检与会话读路径解耦。**
对话入口在建流前调用运行时的同步预检（配置齐备 + SDK 可导入 + 权限自检通过，进程内缓存结果，预检在线程池执行避免阻塞事件循环）；不通过直接 503 `dependency_unavailable`。预检不调真实模型（不产生费用）。会话的建/列/详/历史只依赖数据库，不触碰 SDK，运行时不可用时仍可用。

## Risks / Trade-offs

- [SDK 的 MCP 配置键、通知事件字段结构与文档示例不完全一致] → 实现第一步即 PoC：对 `0.3.0rc2` 实测权限命令、`tools/list` 注入、增量通知字段与回调抛错中断四点；适配层集中吸收差异，PoC 结论回填本设计后才继续。
- [历史全量回放使 token 成本随会话变长线性增长，且超长会话后段历史被截断可能丢上下文] → 截断策略（最近 50 条 / 6 万字符）在服务端强制；截断发生时在 prompt 中标注「更早历史已省略」，模型须如实回答。
- [每轮新建会话的冷启动（子进程拉起 + 模型首包）可能逼近前端 30 秒无首包超时] → 复用进程级 Harness 实例，只新建会话不重启子进程；PoC 实测首包延迟，超限时在前端契约评审中重议 30 秒口径，不靠服务端硬凑。
- [MCP 子进程与主容器共用 PG 信任认证（`initdb --auth-host=trust`）] → MCP 服务器只读连接且工具代码只含 SELECT；敏感列在工具 SQL 层与 citation 重建层双重拦截；容器仍只允许部署在受信网络（与现有接口一致），此风险在文档中明示。
- [回调抛错若不能中断 SDK 等待，断开停止语义退化] → PoC 验证；退化方案见 D4，且须同步修订 spec 后才能合并。
- [SDK 为 0.3.0rc2 预发布版，API 可能漂移] → `requirements.txt` 精确锁定 `deepseek-harness-sdk==0.3.0rc2`（含其绑定的同版本运行时二进制），升级走新变更。

## Migration Plan

1. 部署顺序：先合入迁移 `004` 与代码（启动时现有迁移机制自动建表，核心表不变）；回滚只需回退代码、保留两张空会话表（无外键指向核心表，删表与否不影响既有接口）。
2. 环境变量在部署平台注入 `DEEPSEEK_API_KEY`、`AGENT_MODEL`；`AGENT_DATA_ROOT` 落在已有 `/data` 卷。
3. 文档同步：`DATABASE_DESIGN.md` 8.3 改为已启用状态、迁移顺序表加 `004` 行；`FRONTEND_API.md` 5.1 增补有状态接口与 `session_id` 说明、7.2 降级表述中「历史由前端持有」改为「双入口并存，无状态入口不保存」。

## Open Questions

- Harness 的 MCP 服务器配置键与 `sdk` Profile 的工具禁用方式细节，以 PoC 实测为准（不改变本设计边界，仅影响适配层实现）。
- `AGENT_MODEL` 在目标 DeepSeek 账户下的确切可用模型名由部署方在环境变量中给出，代码只提供默认值。

## PoC 记录（2026-12-19，实施期回填）

已验证（源码与 wheel 探查级）：

- PyPI `deepseek-harness-sdk==0.3.0rc2`：Requires-Python ≥3.10，依赖同版本 `deepseek-harness-runtime-bin`（manylinux x86_64 wheel ~101 MB，内含 ~187 MB Bun 编译运行时二进制）。
- Python API 面：`DeepSeekHarnessConfig`（provider/model/profile/cwd/dsh_home/env/api_key/base_url/request_timeout_seconds）; `DeepSeekHarness.start()/start_session()/resume_session()`; `Session.run(input, on_notification=...)` 同步阻塞并回推通知；`RunResult.final_response/finish_reason/events`；通知为 `Notification.payload["event"]={type,data}`，最终文本取自 `assistant/message` 事件的 content blocks（sdk `api.py:final_response`）。
- 客户端启动子进程的命令行支持 `--patch <path>`，默认 profile 为 `sdk`。

未验证（当前环境无 `DEEPSEEK_API_KEY`，官方文档抓取被网络限制拦截，运行时二进制字符串探查未发现公开 MCP 配置键）：

- `/permission read-only` 预设的真实语义与其工具禁用范围；
- 增量文本通知的事件 type 与字段确切位置；
- `on_notification` 回调抛错能否中断 SDK 等待循环（D4 取消语义依赖此点）；
- MCP 服务器注册方式（`.mcp.json` 等候选位置为最佳努力写入，待真实环境实测确认）。

适配层防御：增量/累计快照双形态差分、权限探针自检失败即 503、取消时抛 `TurnCancelled` 并丢弃 Harness 实例。结论：真实模型链路在凭据就绪前不得视为已验证；补验清单即上四项，补验后回填本节并按需修订 D2/D4（必要时同步 spec 的断开场景）。

## PoC 补验记录（2026-12-19，真实凭据，隔离调试容器端到端）

- **接入端点**：Harness SDK 走 Anthropic Messages 协议，`DEEPSEEK_BASE_URL` 必须为 `https://api.deepseek.com/anthropic`；填裸域名 `https://api.deepseek.com` 时请求 404、空值时报 Invalid URL。`/models` 实测可用模型为 `deepseek-flash`、`deepseek-v4-pro`，`deepseek-v4-flash` 不存在。两者默认值已同步修正到 `Settings`、`docker-compose.yml` 与 `.env.example`。
- **`/permission read-only`**：已验证。探针命令完成并返回 `preset read-only`，运行期 system-reminder 明示 `Current DSH file policy: read-only`。
- **增量通知**：`0.3.0rc2` 实测无 delta 类事件，每步仅下发完整的 `assistant/message` 事件（reasoning 块须跳过）。调试中发现解析器误把 `system/message`、`user/message` 的 content blocks 当答案下发（系统提示泄漏），已修复为仅接受 `assistant/message` 并加回归测试。直接影响：SSE `delta` 实质为按步整段下发，不是逐 token 流式；最终文本以 `RunResult.final_response` 为准，D2 的流式预览预期据此降级。
- **回调抛错中断**：仍未验证（未做中途断开测试），D4 取消语义的风险项保留。
- **MCP 注册方式**：已验证且与原最佳努力方案完全不同——不存在 `.mcp.json` 约定。正确机制为 Cordis patch：`DeepSeekHarnessConfig.patches` 传 `--patch <yml>`，patch 中 `insert` `@deepseek-ai/dsh-mcp-client`（`transport: stdio`、`serverName: bayhack`、command/args/env/cwd、`failOnStartupError: true`）；工具公开名为 `mcp__bayhack__bayhack_*`，系统提示词已对齐。旧的四处 `.mcp.json`/`mcp.json` 写入已移除。
- **附带修复**：权限探针会话名固定导致 Harness 重启后 `session "permission-probe" already exists`、预检整体 503，已加随机后缀。
- **端到端结果**：无状态对话工具调用+引用校验+行迹落盘通过；有状态会话创建/两轮历史回放/citations 落库通过；全量测试 99 通过、1 既有失败（`test_lost_search_branches_and_truncation`，与本变更无关）。

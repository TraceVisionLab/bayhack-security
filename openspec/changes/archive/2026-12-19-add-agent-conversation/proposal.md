# Proposal

## Why

前端「AI 追溯」页面需要一个真实可用的对话 Agent 后端：能回答关于事件、人物、货架层级的问题，并给出可点击核查的证据引用。`FRONTEND_API.md` 第 5 节已定义契约（无状态 `POST /agent/chat`、三只读工具、四类 SSE 事件），但后端尚未实现；同时产品决策改为对话历史由服务端持久化（新建会话、刷新可恢复），因此需要启用 `DATABASE_DESIGN.md` 第 8.3 节预留的 `agent_sessions`/`agent_messages` 两表，并基于 DeepSeek Harness 落地 Agent 运行时。整套系统当前默认只有一个用户，MVP 不实现鉴权。

## What Changes

- 新增迁移 `004_agent_sessions.sql`：建 `agent_sessions`、`agent_messages` 两表（SQLAlchemy/Alembic 方案让位于项目现有裸 SQL 迁移流程），不改四张核心表任何字段、约束或外键；`citations` 以 JSONB 数组存引用对象。
- 新增 Agent 运行时适配层（`app/agent_runtime.py`）：封装 DeepSeek Harness SDK，每轮对话创建一个临时 Harness 会话并回放服务端历史，工具仅限三个只读 DB 工具（查事件列表、查事件详情、查人物），禁用 Shell/文件类内置工具，权限只读。SDK 不可用或无模型配置时对话接口返回 503 `dependency_unavailable`，不降级为假回答。
- 保留无状态契约 `POST /api/v1/agent/chat`（`FRONTEND_API.md` 5.1 原样）：前端全量传历史（≤50 条、请求体 ≤256 KiB），继续兼容现有前端页面。
- 新增有状态接口：`POST /api/v1/agent/sessions` 建会话、`GET /api/v1/agent/sessions` 游标分页列表、`GET /api/v1/agent/sessions/{id}` 详情、`GET /api/v1/agent/sessions/{id}/messages` 历史读取、`POST /api/v1/agent/sessions/{id}/chat` 提交一轮对话（SSE 流式，增量落库）。
- SSE 事件协议沿用前端契约四类：`delta`、`citation`、`done`、`error`；服务端校验引用：`citation` 只能引用本轮工具实际返回的行，模型输出的越界引用被丢弃并记录，绝不透传未验证引用或 `feature` 等敏感字段。
- 停止语义沿用前端契约：客户端断开连接即停，已生成部分文本仍落库（无状态模式不保存）；同一会话同时只允许一轮进行中，冲突返回 409 `session_busy`。
- 配置与鉴权：新增 `DEEPSEEK_API_KEY`、`AGENT_MODEL` 等环境变量（`Settings` dataclass 扩展，不引入 pydantic-settings）；所有 Agent 路由挂现有 `admit` 准入点，MVP 直通不验凭据，与现有接口一致（仅受信网络部署）。
- 同步文档：`DATABASE_DESIGN.md` 第 8.3 节与第 9 节迁移顺序、`FRONTEND_API.md` 第 5.1/7.2 节按新契约更新（历史真源改为服务端会话，无状态接口保留为兼容入口）。

不新增：用户系统与鉴权、Redis、SQLAlchemy/Alembic、Run 任务表与断线重放、MCP 对外工具市场、文件上传、Skills、长期记忆、工具审批。这些留待后续变更。

## Capabilities

### New Capabilities
- `agent-conversation`：对话 Agent 能力——会话持久化（建/列/详/历史）、两入口流式对话（无状态兼容 + 有状态）、三只读工具、引用校验、四类 SSE 事件、断开即停与同会话单轮互斥。

### Modified Capabilities
- `database-schema`：「Auxiliary tables are deferred」Requirement 修订：`agent_sessions`、`agent_messages` 由迁移 `004` 正式建表（`cameras`、`shelves` 仍延期），且四张核心表保持不变、无新增外键指向核心表。

## Impact

- 后端代码：`app/main.py`（注册路由、注入运行时）、`app/config.py`（新增配置字段）、新增 `app/routes_agent.py`、`app/agent_runtime.py`、`app/agent_tools.py`（三工具的只读查询实现，与现有前端读面 SQL 口径一致）。
- 数据库：新增 `Backend/migrations/004_agent_sessions.sql`，启动时由现有迁移机制自动应用。
- 依赖：`requirements.txt` 新增锁定版本的 `deepseek-harness-sdk`（版本与 Python 兼容性以实现阶段 PoC 验证为准；SDK 不可用时代码须可降级启动，会话接口仍可用、对话接口 503）。
- 部署：Docker 单容器不变；需注入 `DEEPSEEK_API_KEY` 与 `AGENT_MODEL` 环境变量，Harness 临时工作目录落在已有 `/data` 卷内。
- 前端：`FRONTEND_API.md` 第 5 节契约补充有状态接口与 `session_id`；无状态接口行为不变，现有 AI 追溯页面可直接切换到真实后端。

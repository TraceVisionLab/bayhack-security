# 基于 DeepSeek Harness 的对话 Agent 后端技术方案

> 版本：v1.0  |  日期：2026-12-19  |  状态：设计提案（待评审）
>
> 范围：仅后端。前端由其他开发人员负责，本方案通过 API 契约支持前后端并行开发。

## 1. 项目目标

构建一个基于 DeepSeek Harness 的独立对话 Agent 后端，支持多轮对话、会话持久化、流式响应、工具调用和能力扩展，并为 Web、移动端等客户端提供统一接口。

核心原则是将 Harness 作为 **Agent Runtime**，而非整个业务应用框架。后端负责用户、权限、会话索引、消息展示、执行任务和运行资源管理；Harness 负责模型交互、Agent Loop、模型上下文、工具执行编排及其内部会话持久化。

### 1.1 建设范围

| 优先级 | 功能 | 交付阶段 |
| --- | --- | --- |
| P0 | SDK 接入、基础多轮对话、会话创建与恢复 | MVP |
| P0 | SSE 流式输出、统一事件协议、历史消息接口 | MVP |
| P0 | 用户身份校验、会话归属校验、工具最小权限 | MVP 对外联调前 |
| P0 | 日志、错误处理、并发限制、接口文档及测试 | MVP |
| P1 | MCP 工具、Skills、自定义 Agent 配置、文件管理 | 能力扩展 |
| P1 | 持久化执行事件、断线重连、任务取消、运行资源回收 | 稳定性扩展 |
| P2 | RAG、跨会话长期记忆、多 Agent 协作 | 高级能力 |

暂不建设前端、通用工作流编排平台、自研 LLM 推理框架或自研 Agent Loop。未明确需要的外部系统、工具和业务领域不预先绑定。

## 2. 技术选型

| 层次 | 技术 | 用途 |
| --- | --- | --- |
| 语言 | Python 3.12（以 SDK wheel 兼容性验证为准） | 后端开发 |
| API | FastAPI + Uvicorn | REST、SSE、OpenAPI |
| Agent | `deepseek-harness-sdk` | 启动和驱动 Harness Runtime |
| 数据库 | PostgreSQL + SQLAlchemy 2.x + Alembic | 业务数据与数据库迁移 |
| 校验配置 | Pydantic / pydantic-settings | 请求与配置校验 |
| 缓存协调 | Redis（后续按需） | 跨进程锁、事件传递、资源状态 |
| 工具扩展 | MCP、Harness Skills、DSH Plugin | 外部能力接入 |
| 部署 | Docker / Docker Compose | 服务运行与资源隔离 |
| 测试 | pytest、HTTPX | 单元、接口及集成测试 |
| 开发规范 | OpenSpec、Git、AGENTS.md | 需求变更、实现与验收 |

初期采用模块化单体架构。数据库可以在本地原型中用 SQLite 临时验证，但团队联调建议使用 PostgreSQL；Redis 不作为单进程 MVP 的硬依赖。锁定经过测试的 SDK 与其他依赖版本，不直接依赖 GitHub master 的未发布行为。

## 3. 总体架构

```mermaid
flowchart TD
    C[客户端：由前端团队负责] -->|REST / SSE| API[FastAPI API 层]
    API --> AUTH[身份认证与资源授权]
    AUTH --> SVC[业务服务层]
    SVC --> DB[(PostgreSQL)]
    SVC --> RUN[Run Manager / Runtime Manager]
    RUN --> ADP[DeepSeekRuntime 适配器]
    ADP -->|Python SDK / stdio JSON-RPC| DSH[DeepSeek Harness Runtime]
    DSH --> LLM[DeepSeek 模型 API]
    DSH --> TOOLS[MCP / Skills / Plugins]
    DSH --> STORE[独立 DSH Home / Workspace]
    ADP --> EVT[Event Adapter]
    EVT -->|规范化事件| SVC
    SVC -->|SSE| C
    RUN -. 多进程阶段 .-> REDIS[(Redis)]
```

### 3.1 职责边界

| 模块 | 后端负责 | Harness 负责 |
| --- | --- | --- |
| 对话 | API、消息展示、请求幂等、运行状态 | 模型调用、Agent Loop、上下文 |
| 会话 | 用户归属、会话索引、恢复策略 | 内部会话历史与运行状态持久化 |
| 工具 | 工具注册白名单、业务授权、安全边界 | 工具选择与执行编排 |
| 流式响应 | 事件映射、SSE、断线策略 | SDK 通知与运行结果 |
| 安全 | 认证、容器、文件和网络访问限制 | Profile、权限预设及相关组件 |
| 记忆 | 跨会话记忆、知识库、检索策略 | 当前会话上下文与压缩 |

### 3.2 模块调用约束

- API 层只调用 Service，不直接使用 Harness SDK 或内部持久化文件。
- Service 通过 Runtime 接口驱动 Agent；SDK 相关细节全部封装在适配层。
- 事件适配器负责把 SDK 通知转换成业务事件；前端不依赖 Harness 原生协议。
- 所有外部输入经过校验；Agent 输出、工具输出及上传文件均视为不可信数据。

## 4. 项目目录

```text
agent-backend/
├── app/
│   ├── main.py
│   ├── api/v1/
│   │   ├── sessions.py
│   │   ├── messages.py
│   │   ├── runs.py
│   │   ├── agents.py
│   │   └── health.py
│   ├── core/
│   │   ├── config.py
│   │   ├── security.py
│   │   ├── errors.py
│   │   └── logging.py
│   ├── runtime/
│   │   ├── base.py
│   │   ├── deepseek_runtime.py
│   │   ├── manager.py
│   │   └── event_adapter.py
│   ├── services/
│   │   ├── session_service.py
│   │   ├── chat_service.py
│   │   └── run_service.py
│   ├── models/
│   ├── schemas/
│   ├── repositories/
│   └── db/
├── configs/
│   └── harness/              # 经版本验证的 Profile / Patch 配置
├── tools/mcp_servers/        # P1
├── skills/                   # P1，须注册到 Harness 加载机制
├── plugins/                  # P2
├── tests/
│   ├── unit/
│   ├── integration/
│   └── e2e/
├── migrations/
├── openspec/
├── docs/
├── data/                     # 本地运行数据，不纳入 Git
├── .env.example
├── .gitignore
├── pyproject.toml
├── Dockerfile
├── docker-compose.yml
├── AGENTS.md
└── README.md
```

目录是建议结构，空模块按需创建，避免第一阶段出现大量无实现的抽象。

## 5. DeepSeek Harness 接入设计

### 5.1 SDK 验证

先执行本地技术验证（PoC），确认目标操作系统、Python 版本、SDK wheel、模型凭据、Profile 和权限设置均可用。

```bash
python -m venv .venv
# Linux/macOS
source .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install deepseek-harness-sdk
# 通过安全的环境变量注入 DEEPSEEK_API_KEY，不写入代码和 Git
```

以下示例用于验证真实 SDK 的基本调用链，不是生产服务代码。模型名称通过环境变量配置，需使用当前账户有权访问且 SDK 支持的模型。

```python
import os
from pathlib import Path
from uuid import uuid4
from deepseek_harness import DeepSeekHarness

root = Path('data/poc').resolve()
workspace = root / 'workspace'
home = root / 'home'
workspace.mkdir(parents=True, exist_ok=True)
home.mkdir(parents=True, exist_ok=True)
session_id = f'session-{uuid4().hex}'

with DeepSeekHarness(
    provider='deepseek-official',
    model=os.environ['AGENT_MODEL'],
    profile='sdk',
    cwd=str(workspace),
    dsh_home=str(home),
    env={'DSH_PERMISSION_MODE': 'read-only'},
) as harness:
    session = harness.start_session(session_id)
    permission = session.run('/permission read-only')
    if permission.finish_reason == 'error':
        raise RuntimeError('Permission configuration failed')
    print(session.run('请记住，本次对话代号是 Blue。').final_response)
    print(session.run('本次对话代号是什么？').final_response)

with DeepSeekHarness(
    provider='deepseek-official',
    model=os.environ['AGENT_MODEL'],
    profile='sdk',
    cwd=str(workspace),
    dsh_home=str(home),
    env={'DSH_PERMISSION_MODE': 'read-only'},
) as harness:
    session = harness.resume_session(
        session_id, {'permission_mode': 'read-only'}
    )
    print(session.run('再次告诉我本次对话代号。').final_response)
```

重点验证：`start_session` 创建的是惰性句柄；不能把它等同于恢复持久化历史。恢复必须调用 `resume_session` 并使用原持久化存储。恢复失败不能静默新建空会话替代。`sdk-minimal` 并不天然更安全；生产 Profile 必须明确验证工具与权限配置。

### 5.2 Runtime 抽象

```python
from typing import Any, Callable, Protocol

class AgentRuntime(Protocol):
    def create_session(self, session_id: str) -> None: ...
    def resume_session(self, session_id: str) -> None: ...
    def run(self, session_id: str, message: str,
            on_event: Callable[[Any], None]) -> Any: ...
    def close(self) -> None: ...
```

适配层实现 `DeepSeekRuntime`，统一管理 SDK 对象、Session 句柄、权限配置、异常转换、通知订阅和资源关闭。对外不返回 SDK 的内部对象；实际实现应定义类型化 `RuntimeResult` 和 `RuntimeEvent`，避免业务层使用 `Any`。

MVP 对同一个 Runtime 串行执行，避免共享进程中不同任务的事件或权限混淆。后续在经过并发、通知归属和故障隔离测试后，再考虑更细粒度的并行执行。

### 5.3 Runtime 生命周期

```mermaid
stateDiagram-v2
    [*] --> Cold
    Cold --> Starting: 首次执行
    Starting --> Ready: 初始化成功
    Starting --> Failed: 初始化失败
    Ready --> Busy: 获得执行租约
    Busy --> Ready: 执行结束并确认状态
    Busy --> Failed: Runtime 异常退出
    Ready --> Closing: 空闲回收 / 停机
    Failed --> Closing: 清理进程和资源
    Closing --> Cold: 保留持久化数据
```

- 建议按会话分配独立 Runtime 作为初期隔离策略，并按需启动、空闲回收；若资源成本较高，再评估同租户 Runtime 复用。
- 同一会话只允许一个进行中的 Run；本地单进程使用会话锁，跨进程部署使用数据库约束或租约协调。
- 不因每条消息而重启 Runtime；恢复与初始化应在持有对应执行租约时完成。
- SDK 请求等待超时不等于任务结束；不得自动重试未知状态的工具执行。
- 关闭或回收时必须保证没有活动任务，并保留会话存储；异常关闭后的会话完整性需要验证。

## 6. API 契约

统一前缀 `/api/v1`，使用 JSON 请求/响应和 SSE 事件流。身份来自可信认证上下文，而不是请求体传入的 `user_id`。

### 6.1 接口清单

| 方法 | 路径 | 功能 | 阶段 |
| --- | --- | --- | --- |
| GET | `/health/live` | 进程存活检查 | P0 |
| GET | `/health/ready` | 依赖就绪检查 | P0 |
| GET | `/api/v1/agents` | 查询可使用的 Agent | P0 |
| POST | `/api/v1/sessions` | 创建会话 | P0 |
| GET | `/api/v1/sessions` | 分页查询会话 | P0 |
| GET | `/api/v1/sessions/{id}` | 会话详情 | P0 |
| PATCH | `/api/v1/sessions/{id}` | 修改标题 | P0 |
| DELETE | `/api/v1/sessions/{id}` | 删除会话（先软删除） | P0 |
| GET | `/api/v1/sessions/{id}/messages` | 分页查询消息 | P0 |
| POST | `/api/v1/sessions/{id}/runs` | 提交一轮对话 | P0 |
| GET | `/api/v1/runs/{id}` | 查询执行状态和结果 | P0 |
| GET | `/api/v1/runs/{id}/events` | SSE 订阅执行事件 | P0 |
| POST | `/api/v1/runs/{id}/cancel` | 请求取消 | P1，待验证实际能力 |
| POST | `/api/v1/files` | 上传文件 | P1 |
| GET | `/api/v1/skills` | 查询允许的 Skills | P1 |
| POST | `/api/v1/approvals/{id}` | 提交工具审批决策 | P1，待验证协议 |

这里采用“创建 Run + GET SSE 订阅”方案，而非直接 POST 返回 SSE，便于前端重连、独立查询状态和后续任务取消。浏览器原生 EventSource 不支持自定义 Authorization 请求头；使用安全同站 Cookie 或前端 fetch 流式客户端，不把长期 Token 放入 URL。

### 6.2 创建会话

`POST /api/v1/sessions`

```json
{"agent_id": "default", "title": "新对话"}
```

成功返回 HTTP 201：

```json
{
  "id": "8f6c1a67-36de-4c09-a2cb-2c03f0a65722",
  "agent_id": "default",
  "title": "新对话",
  "status": "active"
}
```

会话记录先写入业务库；首次 Run 再初始化 Harness Session。内部 Harness Session ID 不作为客户端资源标识。

### 6.3 提交对话

`POST /api/v1/sessions/{id}/runs`

```http
Idempotency-Key: 4e83cb42-6c43-4da7-9a4b-329c735b09d6
Content-Type: application/json
```

```json
{"message": "请总结一下我们刚才讨论的内容。"}
```

成功返回 HTTP 202：

```json
{
  "run_id": "f143af31-9161-4dea-af04-031daab1210a",
  "status": "queued",
  "events_url": "/api/v1/runs/f143af31-9161-4dea-af04-031daab1210a/events"
}
```

同一用户、同一会话、同一幂等键和相同请求体返回原 Run；键相同但内容不同返回 409。同一会话存在另一个活动 Run 时返回 409，不自动排入不可见任务队列。数据库事务中原子创建 Run、用户消息及幂等记录。

### 6.4 错误协议

```json
{
  "error": {
    "code": "SESSION_BUSY",
    "message": "当前会话正在执行其他任务。",
    "request_id": "req-123"
  }
}
```

| HTTP 状态 | 典型错误码 |
| --- | --- |
| 400 / 422 | INVALID_INPUT |
| 401 | UNAUTHENTICATED |
| 403 | FORBIDDEN |
| 404 | SESSION_NOT_FOUND / RUN_NOT_FOUND |
| 409 | SESSION_BUSY / IDEMPOTENCY_CONFLICT |
| 429 | RATE_LIMITED |
| 503 | RUNTIME_UNAVAILABLE / CAPACITY_EXCEEDED |

资源归属不匹配可统一返回 404，避免泄露资源是否存在。流已开始后发生的错误通过 SSE 终态事件返回，不尝试重新发送 HTTP 状态码。

## 7. SSE 与执行任务设计

### 7.1 统一事件协议

```text
id: 1
event: run_started
data: {"run_id":"run-001","seq":1}

id: 2
event: message_delta
data: {"run_id":"run-001","seq":2,"content":"你好"}

id: 3
event: message_delta
data: {"run_id":"run-001","seq":3,"content":"，有什么可以帮助你的？"}

id: 4
event: run_finished
data: {"run_id":"run-001","seq":4,"status":"succeeded","message_id":"msg-001"}

```

| 事件 | 含义 |
| --- | --- |
| `run_started` | Run 进入执行状态 |
| `message_delta` | 根 Agent 对话文本增量 |
| `tool_started` / `tool_finished` | 经脱敏的工具执行状态 |
| `agent_status` | 可公开的执行状态 |
| `approval_required` | 待审批请求（P1） |
| `usage` | SDK 能提供时的 Token 数据 |
| `run_finished` | 唯一逻辑终态，含状态及可选错误信息 |

心跳采用 SSE 注释 `: heartbeat\n\n`，不占用业务序号。事件 ID 为每个 Run 的单调递增序号，允许重放；客户端按序号去重。文本事件必须依据真实通知结构区分增量与快照，防止重复拼接。子 Agent 的通知不得覆盖根 Agent 的最终响应。

### 7.2 SDK 与异步服务桥接

```mermaid
sequenceDiagram
    participant Client as 客户端
    participant API as FastAPI
    participant DB as 业务数据库
    participant Worker as Run Worker
    participant SDK as Harness SDK
    Client->>API: POST sessions/id/runs
    API->>DB: 原子创建 Run 和用户消息
    API-->>Client: 202 + run_id
    Client->>API: GET runs/id/events
    Worker->>DB: 领取 Run / 获得租约
    Worker->>SDK: session.run(message, on_notification=...)
    loop SDK 通知
        SDK-->>Worker: notification
        Worker->>DB: 持久化规范化事件
        API-->>Client: SSE event
    end
    SDK-->>Worker: RunResult
    Worker->>DB: 原子保存最终消息、终态和终态事件
    API-->>Client: run_finished
```

- `session.run()` 是阻塞调用，使用受限线程池或独立 Worker，不阻塞 FastAPI 的事件循环。
- SDK 回调通过线程安全的有界缓冲传递事件，避免在回调中执行长时间 I/O。发生溢出时应显式记录并中止增量传输或切换为最终结果同步，不能悄悄丢失文本仍声称完整。
- 事件适配器按固定 SDK 版本映射通知，默认忽略未知事件；禁止将原始内部路径、凭据、模型内部推理或未经授权的工具参数直接发送给客户端。
- P0 推荐持久化规范化事件，实现 `Last-Event-ID` 重放；可对增量事件小批量合并以减少写入。若原型暂未提供重放，则必须明确只支持状态查询与最终消息恢复，不承诺无损重连。
- SSE 断开只取消订阅，不自动取消 Run；事件订阅和执行任务生命周期分离。
- 多进程阶段可引入 Redis 用于事件唤醒或消息传递，但持久化 Run 状态仍以数据库为准。

### 7.3 Run 状态机与取消限制

```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> running
    queued --> cancelled: 尚未开始，原子撤销
    running --> succeeded
    running --> failed
    running --> uncertain: 失联 / 超时且未确认停止
    running --> cancel_requested: 发出取消请求
    cancel_requested --> cancelled: 确认停止
    cancel_requested --> succeeded: 取消前已完成
    cancel_requested --> failed
    cancel_requested --> uncertain
    uncertain --> failed: 确认终止且无完整结果
    uncertain --> succeeded: 对账获得有效结果
```

**SDK 限制：** 截至本方案检索日期，所查 SDK JSON-RPC 资料没有提供可直接依赖的通用会话级中途取消接口。不能把关闭 SSE、取消 Python Future 或请求超时当成模型和工具已停止。

P0 不承诺活动 Run 的即时取消；P1 可以在独立会话进程和受控容器中验证进程级停止方案。只有确认执行停止才标记 `cancelled`，并明确已经发生的外部工具副作用不会自动撤销。强制终止可能影响会话恢复，不应无条件重试。未来 SDK 若提供稳定原生取消，再替换适配层实现。

## 8. 数据库与持久化

### 8.1 数据模型

```mermaid
erDiagram
    USERS ||--o{ SESSIONS : owns
    AGENTS ||--o{ SESSIONS : configures
    SESSIONS ||--o{ MESSAGES : contains
    SESSIONS ||--o{ AGENT_RUNS : executes
    AGENT_RUNS ||--o{ RUN_EVENTS : emits
    AGENT_RUNS ||--o{ MESSAGES : produces
```

| 表 | 核心字段 | 约束与索引 |
| --- | --- | --- |
| `users` | id, external_subject, status, created_at | external_subject 唯一 |
| `agents` | id, name, model, profile, config_version, enabled | 配置版本可追踪；无明文密钥 |
| `sessions` | id, user_id, agent_id, harness_session_id, runtime_key, title, status, created_at, updated_at, deleted_at | harness_session_id 唯一；user_id + updated_at 索引 |
| `messages` | id, session_id, run_id, role, content, status, seq, created_at | session_id + seq 唯一；消息分页索引 |
| `agent_runs` | id, session_id, status, idempotency_key, request_hash, config_version, worker_id, lease_until, error_code, usage_json, started_at, finished_at | session_id + idempotency_key 唯一；活动 Run 唯一约束 |
| `run_events` | run_id, seq, event_type, payload_json, created_at | run_id + seq 主键；保留期限可配置 |

所有时间戳使用 UTC 存储并以 ISO 8601 返回。PostgreSQL 可通过部分唯一索引确保每个会话最多一个活动 Run；`uncertain` 状态也应阻止新任务，直到对账完成。消息排序使用稳定序号，而不是依赖时间戳精度。

### 8.2 双存储职责

业务数据库保存展示消息、会话归属、Agent 配置版本和 Run 状态；Harness 自己保存其内部上下文和工具记录。不得直接修改 Harness 存储文件，也不得在 `resume_session()` 成功后再次注入整个历史消息。

两者不存在天然跨系统原子事务。若 Harness 完成而业务库写入失败，需要记录为待对账状态，并使用可验证的 SDK 恢复/查询能力或人工处理确认结果；不直接重发用户请求。会话删除需同时考虑业务软删除、运行任务终止、文件及 Harness 数据清理，实际删除策略需与数据保留政策一致。

## 9. 安全与多用户隔离

### 9.1 身份及权限

联调前确定与前端团队的认证接口；可接入现有 OIDC/JWT 身份提供者，不要求自行实现账户系统。服务端校验签名、issuer、audience、有效期和资源归属。会话、Run、消息、事件、文件均执行授权校验。

- 业务 Agent 默认 `read-only`，配置最小化工具集合；普通聊天不需要 Shell 时应禁用该能力。
- 用户不得直接切换 Profile、权限预设、模型凭据或任意工作目录。拒绝所有未授权原生命令及别名；必须基于实际版本测试命令识别，而非仅靠过滤 `/` 字符。
- 任何有外部副作用的工具必须独立校验权限、参数与业务身份，并按风险要求审批。MCP 工具权限不能仅依赖提示词。
- API Key 通过密钥管理或受控环境变量注入，不能暴露给前端、日志或任意工具进程；评估 Runtime 子进程环境继承风险。

### 9.2 文件与 Runtime 隔离

```text
data/tenants/<tenant-id>/sessions/<internal-session-id>/
├── dsh-home/
└── workspace/
```

目录名由后端生成并验证，禁止客户端传入任意文件系统路径。目录隔离不等同于安全沙箱。

生产环境要求独立受控 Runtime 容器或等效 OS 隔离，采用非 root 用户、最小挂载权限、限制 CPU/内存/PID/磁盘及出站网络，不挂载 Docker Socket 或宿主机敏感目录。不得将 FastAPI 控制服务的数据库凭据直接传给执行环境。上传文件功能开启后增加大小、类型、路径穿越和恶意内容检查。

正式公网部署前完成跨用户隔离、工具越权、提示注入、资源耗尽及子进程回收测试。Harness 为快速演进的依赖，不将其权限预设视为唯一安全边界。

## 10. 能力扩展

| 扩展方式 | 推荐用途 | 实现约束 |
| --- | --- | --- |
| System Prompt / Profile Patch | Agent 人设、默认行为和组件配置 | 由后端管理版本和配置，验证实际支持的字段 |
| MCP | 知识检索、业务查询、文档处理 | 优先选择，工具权限由业务服务控制 |
| Skills | 专项任务指引、领域流程 | 明确注册与加载路径，进行版本化管理 |
| DSH Plugin | Agent 内部机制扩展 | 确有必要时使用，避免直接 Fork 核心仓库 |
| RAG / 长期记忆 | 跨会话知识与用户偏好 | 按用户隔离、支持删除、限制自动写入 |

记忆分三层：Harness 管理当前工作上下文；业务数据库保存历史会话与任务；后续按需引入 pgvector 等检索组件用于跨会话记忆。记忆召回必须经过授权和可信来源判断，不把存储的文本当作系统指令。

## 11. 配置与部署

### 11.1 环境变量建议

```dotenv
APP_ENV=development
APP_HOST=127.0.0.1
APP_PORT=8000
DATABASE_URL=postgresql+psycopg://agent:CHANGE_ME@localhost:5432/agent
DEEPSEEK_API_KEY=
AGENT_MODEL=
AGENT_PROFILE=sdk
AGENT_PERMISSION_MODE=read-only
AGENT_DATA_ROOT=./data
AGENT_MAX_CONCURRENT_RUNS=4
AGENT_MAX_MESSAGE_CHARS=16000
AGENT_IDLE_TTL_SECONDS=600
SSE_HEARTBEAT_SECONDS=15
```

除 `DEEPSEEK_API_KEY` 外，这些是本项目建议定义的应用配置，不保证被 SDK 自动识别。并发数、长度和空闲 TTL 是初始建议值，须依据压力测试调整；密码和密钥不得使用示例值上线。

### 11.2 部署策略

本地 PoC 使用单进程 Uvicorn，方便验证 Runtime 和内存锁；团队测试使用 Compose 启动 API 与 PostgreSQL。生产阶段将运行 Worker 与控制 API 分离，通过数据库领取任务或专用消息队列协调，避免多 Uvicorn Worker 共享进程内状态的错误假设。

反向代理需允许 SSE 长连接，关闭相应接口缓冲并配置与心跳匹配的超时。健康检查不应每次调用真实模型 API；SDK 初始化和外部模型可用性通过专门诊断检查记录。

## 12. 可观测性与测试

每次请求记录 request_id、run_id、session_id、配置版本、状态、耗时和可用的 Token 用量；日志默认不记录完整对话、凭据和敏感工具内容。关注首字延迟、总执行耗时、错误率、排队时间、Runtime 数量、异常退出和资源使用量。

| 测试类别 | 验收标准 |
| --- | --- |
| SDK PoC | 完成两轮对话，并在关闭、重新启动后恢复原历史 |
| 会话管理 | 创建、查询、修改、分页、删除行为正确；跨用户访问被拒绝 |
| SSE | 文本无重复拼接、事件顺序正确、唯一逻辑终态、心跳可达 |
| 重连 | 能按已实现契约重放事件或获取最终结果，不重复执行 Run |
| 幂等与并发 | 同键重复请求不创建新 Run；同会话并发请求仅一个被接受 |
| 故障恢复 | 模型报错、SDK 退出、数据库异常和 Worker 失联不会被标记为成功 |
| 安全 | 权限切换、跨用户读取、未经授权的工具与文件访问均被拦截 |
| 资源回收 | 空闲 Runtime 可关闭；异常进程和容器可清理，无持续资源泄漏 |
| 接口联调 | OpenAPI 文档、请求示例、错误码和 SSE 契约可供前端独立使用 |

单元测试使用 FakeRuntime，不依赖 API Key；真实 SDK 集成测试通过单独的测试凭据与隔离目录运行。性能目标应在确定模型、部署硬件和预期并发量后制定，不能凭方案直接承诺固定延迟或 QPS。

## 13. 开发计划与 OpenSpec 变更

推荐分阶段合并，每个变更先明确需求、设计、任务和验收条件，再进入实现。

| 阶段 | OpenSpec Change | 交付内容 |
| --- | --- | --- |
| 1 | `init-agent-backend` | FastAPI 骨架、配置、健康检查、测试结构 |
| 1 | `integrate-deepseek-harness` | SDK PoC、Runtime 接口、Profile 与权限验证 |
| 1 | `implement-session-management` | 数据库迁移、会话接口、恢复逻辑 |
| 1 | `implement-agent-runs` | 任务生命周期、幂等、并发控制 |
| 1 | `implement-streaming-chat` | 事件映射、SSE、最终消息与重连策略 |
| 1 | `add-auth-and-isolation` | 身份接入、资源授权、最小权限及测试 |
| 2 | `implement-runtime-manager` | 进程回收、租约、故障恢复 |
| 2 | `integrate-mcp-tools` | MCP 工具及业务权限 |
| 2 | `integrate-agent-skills` | Skills 注册和测试 |
| 2 | `add-file-and-approval-support` | 文件、审批与工具安全 |
| 2 | `add-run-cancellation` | 取消能力 PoC 与明确的终态语义 |
| 3 | `implement-agent-memory` | RAG、长期记忆及数据治理 |
| 3 | `harden-agent-deployment` | 容器隔离、监控、负载测试、发布流程 |

P0 的本地原型可以按单用户运行，但对外联调前必须完成身份校验与必要隔离；生产安全加固不应等到功能上线以后。OpenSpec 变更名称为建议，不代表已在仓库执行初始化或生成规范文件。

### MVP 交付物

- [ ] 可启动的后端项目与锁定依赖
- [ ] SDK 基础对话及重启恢复 PoC
- [ ] Runtime 适配器、数据库迁移、会话与 Run 接口
- [ ] SSE 事件适配和历史消息接口
- [ ] 基础身份校验、授权、并发限制、错误处理
- [ ] OpenAPI 文档、curl 或 Postman 联调示例
- [ ] 自动化测试、部署说明及配置示例

## 14. 风险与待确认事项

| 风险或未定事项 | 处理策略 |
| --- | --- |
| SDK 快速迭代、版本差异 | 固定版本，验证 API、事件结构、Profile 与权限语义 |
| 运行中取消能力有限 | 不虚假承诺即时停止；验证独立进程取消方案 |
| Runtime 进程数量较多 | 按需启动、限制并发、空闲回收，再评估共享模式 |
| 业务库与 Harness 状态不一致 | 状态对账与未知状态隔离，不盲目重试 |
| Agent 工具安全及提示注入 | 最小权限、业务授权、容器隔离、敏感操作审批 |
| 前端认证方式未确定 | 联调前确认 Cookie 或 Bearer Token 及 SSE 客户端实现 |
| 业务场景、用户规模与部署环境未确定 | 当前按通用文本 Agent 设计，具体工具、容量和 SLA 待评审 |

## 15. 官方参考资料

以下 SDK 信息根据 2026-12-19 可检索的官方仓库资料整理。代码示例尚未通过真实 API Key 和目标环境执行；实现前应以选定发布版本为准，完成 PoC 后补充实际依赖版本和验证记录。

1. [DeepSeek Harness 官方仓库](https://github.com/deepseek-ai/deepseek-harness)
2. [Python SDK 中文教程](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/user/guide/python-sdk.zh.md)
3. [Python SDK 中文接口参考](https://github.com/deepseek-ai/deepseek-harness/blob/master/python/sdk/README.zh.md)
4. [Python SDK API 源码](https://github.com/deepseek-ai/deepseek-harness/blob/master/python/sdk/src/deepseek_harness/api.py)
5. [Python SDK 官方示例](https://github.com/deepseek-ai/deepseek-harness/tree/master/python/sdk/examples)
6. [SDK JSON-RPC 协议中文说明](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/sdk/protocol/README.zh.md)
7. [SDK 运行中取消能力讨论](https://github.com/deepseek-ai/deepseek-harness/discussions/14936)（社区需求讨论，不代表正式接口承诺）

---

**实施结论：** 先完成 FastAPI + DeepSeek Harness + 会话持久化 + Run/SSE 的最小闭环，提供稳定 API 给前端开发人员，再扩展工具、Skills、记忆和运行隔离。不要为了使用 Harness 而重写 Harness，也不要为了 MVP 过早引入微服务或复杂编排平台。

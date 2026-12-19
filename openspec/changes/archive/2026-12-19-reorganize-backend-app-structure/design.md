# Design

## Context

`Backend/app/` 现为 19 个模块的平铺结构（约 3990 行）：`config`、`db`、`errors`、`admission` 四个横切模块，`validation`、`derive`、`manifest`、`media`、`storage` 五个领域逻辑模块，六个 `routes_*.py` 路由模块，以及 `agent_runtime.py`、`agent_tools.py` 两个 Agent 模块全部同层放置。入口为 `app/main.py` 的 `app = create_app()`，`supervisord.conf` 以 `uvicorn app.main:app` 启动；模块间全部使用相对导入（`from .config import ...`）；`Backend/tests/` 与 `Backend/tools/mcp_servers/bayhack_readonly.py` 使用绝对导入（`app.validation`、`app.config`、`app.agent_runtime` 等）。`agent_runtime.py:241-242` 用 `Path(__file__).resolve().parent.parent` 计算 MCP 服务器脚本路径，模块下沉一层后该表达式的语义会改变，须同步修正。

约束：纯结构重构，任何对外行为（API 路径、契约、配置语义、启动方式、测试结果）不得变化；当前工作区含尚未提交的 Agent 功能改动，重构基线即工作区现状。动机见 proposal.md，此处不复述。

## Goals / Non-Goals

**Goals:**

- `app/` 按职责形成 `core/`、`domain/`、`routes/`、`agent/` 四个包，模块归属可从目录直接读出，依赖方向单向收敛（routes → core/domain/agent，agent → core/domain，domain → core）。
- `app/main.py` 保持原位与 `app.main:app` 启动目标不变，仅更新装配导入。
- 全部导入（内部相对导入、tests 绝对导入、MCP 脚本绝对导入）与 `agent/runtime.py` 的脚本路径计算同步更新，无旧路径残留。
- 以全量测试结果不变（99 通过 + 1 个既有失败）、容器 18000 端口冒烟、Agent 对话冒烟三重证据锁定行为不变。

**Non-Goals:**

- 不拆分大文件内部逻辑（`routes/agent.py` 601 行、`routes/parcels.py` 554 行等只移位不拆分）。
- 不引入 service 层、不抽取路由内嵌 SQL/业务逻辑、不改名测试文件。
- 不改任何 API 路径、请求/响应契约、配置项语义、数据库结构与迁移。

## Decisions

**D1：四包分层（core / domain / routes / agent），main.py 留原位。**

目标结构与文件映射（全部用 `git mv`，未跟踪文件用 `mv`，保留历史与内容逐字不变）：

| 现路径 | 新路径 |
|---|---|
| `app/config.py` | `app/core/config.py` |
| `app/db.py` | `app/core/db.py` |
| `app/errors.py` | `app/core/errors.py` |
| `app/admission.py` | `app/core/admission.py` |
| `app/validation.py` | `app/domain/validation.py` |
| `app/derive.py` | `app/domain/derive.py` |
| `app/manifest.py` | `app/domain/manifest.py` |
| `app/media.py` | `app/domain/media.py` |
| `app/storage.py` | `app/domain/storage.py` |
| `app/routes_agent.py` | `app/routes/agent.py` |
| `app/routes_events.py` | `app/routes/events.py` |
| `app/routes_frontend.py` | `app/routes/frontend.py` |
| `app/routes_media.py` | `app/routes/media.py` |
| `app/routes_parcels.py` | `app/routes/parcels.py` |
| `app/routes_profiles.py` | `app/routes/profiles.py` |
| `app/agent_runtime.py` | `app/agent/runtime.py` |
| `app/agent_tools.py` | `app/agent/tools.py` |
| `app/main.py` | 不变 |

每个新包放空的 `__init__.py`（与现有 `app/__init__.py` 风格一致）。备选方案及否决理由：(a) 只加 `routes/` 与 `agent/`、core/domain 模块继续平铺——层级仍不完整，横切与领域依赖无法从目录读出；(b) 完整 Clean Architecture（api/services/models/schemas）——需要从路由中抽取逻辑层，超出纯移位范围、引入行为风险，留待后续变更。

**D2：导入风格保持相对导入，只调整点数。**

同包用 `.`（如 `core/db.py` 的 `from .config` 不变、`domain/manifest.py` 的 `from .validation` 不变），跨包用 `..`（如 `routes/agent.py` 的 `from ..core.errors`、`from ..domain.validation`、`from ..agent.runtime`；`agent/tools.py` 的 `from ..domain.derive`；`domain/derive.py` 的 `from ..core.errors`）。内部导入以相对导入为准与代码库现行风格一致；备选全改绝对导入 `app.core...` 否决理由是无谓扩大 diff 且与现行风格不一致。tests 与 MCP 脚本继续使用绝对导入，仅改路径段：`app.validation`→`app.domain.validation`、`app.errors`→`app.core.errors`、`app.config`→`app.core.config`、`app.derive`→`app.domain.derive`、`app.manifest`→`app.domain.manifest`、`app.media`→`app.domain.media`、`app.agent_runtime`→`app.agent.runtime`，`app.main` 不变。

**D3：`admission`（7 行统一准入点）归入 `core/`。**

六个路由全部依赖 `admit`，它是与框架无关的横切切面而非任一路由的私有逻辑，放 `core/` 使依赖方向（routes → core）成立；备选放 `routes/__init__.py` 否决理由是 `__init__` 应保持空包标记、且准入点未来实现鉴权时属核心关切。

**D4：`_mcp_script` 路径改用 `parents[2]`。**

`app/agent/runtime.py` 中 `Path(__file__).resolve().parents[2] / "tools" / "mcp_servers" / "bayhack_readonly.py"`：`parents[0]` 为 `app/agent/`、`parents[1]` 为 `app/`、`parents[2]` 为 `Backend/` 根，与现行 `parent.parent`（自 `app/` 上溯至 `Backend/`）等价。备选写死绝对路径否决理由是破坏容器内可移植性。迁移后须以真实 Agent 对话（触发 MCP 工具）验证路径正确，而非仅靠导入成功。

## Risks / Trade-offs

- [相对导入点数写错导致 ImportError] → 分包迁移后立刻在容器内跑导入冒烟（`python -c "from app.main import app"`）再跑全量测试；另以全仓 grep 扫描旧模块名（`routes_`、`agent_runtime`、`agent_tools`、`from .admission`、`from .errors` 等在 `app/` 新路径下的残留形态）确认零残留，OpenSpec 文档中的历史记述除外。
- [`_mcp_script` 路径修正错误导致 MCP 工具静默不可用] → 不以导入成功为准，须发一轮真实对话验证工具调用与引用（已有调试过的种子事件可复用）；`failOnStartupError: true` 会让配置错误在启动预检阶段暴露为 503。
- [未跟踪文件无法用 `git mv`] → 跟踪文件用 `git mv`、未跟踪文件用普通 `mv`，移动前后以 `git status` 与文件行数核对内容未变。
- [重构基线含未提交的 Agent 改动，diff 难以评审] → 移动与改导入分开提交/呈现：先纯移动（内容零修改）再改导入，使评审可区分「搬家」与「改引用」。

## Migration Plan

1. 建包骨架：创建 `core/`、`domain/`、`routes/`、`agent/` 及各自 `__init__.py`。
2. 按 D1 映射表逐组移动文件（先纯移动、后改导入），每组移动后更新该组及被依赖方的相对导入。
3. 更新 `app/main.py` 装配导入为 `core`/`routes`/`agent` 新路径；`runtime.py` 同步修正 `_mcp_script`。
4. 更新 `Backend/tests/` 全部绝对导入与 `tools/mcp_servers/bayhack_readonly.py` 的两处导入。
5. 验证：容器内 `from app.main import app` 导入冒烟 → 全量测试（期望 99 通过、仅既有失败 `test_lost_search_branches_and_truncation`）→ `docker compose` 以默认 18000 端口启动健康检查 → 一轮真实 Agent 对话验证 MCP 工具与引用。
6. 回滚：反向移动全部文件并还原导入（`git restore`/`git mv` 反向操作）；无数据库与配置变更，数据卷无需处理；`openspec validate` 在实施完成时一并校验。

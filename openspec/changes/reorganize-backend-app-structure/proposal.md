# Proposal

## Why

`Backend/app/` 目前 19 个模块全部平铺在同一层（约 3990 行）：配置、数据库、错误处理、领域逻辑（校验/推导/清单/媒体）、六个路由文件与 Agent 运行时混在一起，模块边界只能靠文件名前缀猜测。随着功能持续增加，平铺结构让定位代码、判断依赖方向和评审改动范围的成本不断上升。本次在 Agent 对话功能刚落地、结构尚未继续膨胀时做一次纯组织重构：按职责分层，降低后续变更的认知负担，且不改变任何对外行为。

## What Changes

- 新增四个包并按职责归位现有模块：
  - `app/core/`：`config`、`db`、`errors`、`admission`（横切基础设施与统一准入点）。
  - `app/domain/`：`validation`、`derive`、`manifest`、`media`、`storage`（与框架无关的领域逻辑与工具）。
  - `app/routes/`：`agent`、`events`、`frontend`、`media`、`parcels`、`profiles`（由现有 `routes_*.py` 改名迁入，路由路径不变）。
  - `app/agent/`：`runtime`、`tools`（由 `agent_runtime.py`、`agent_tools.py` 改名迁入）。
- `app/main.py` 保持原位作为唯一入口，`uvicorn app.main:app` 启动目标不变；仅更新其装配导入。
- 同步更新全部相对导入的层级（同包用 `.`、跨包用 `..core.`/`..domain.`/`..agent.`）、`Backend/tests/` 中的导入路径、以及 `Backend/tools/mcp_servers/bayhack_readonly.py` 的导入。
- 修正 `agent/runtime.py` 中 MCP 服务器脚本路径计算：模块下沉一层后由 `parent.parent` 改为 `parents[2]`。
- **非目标**：不拆分大文件内部逻辑、不新增 service 层、不改任何 API 路径/请求响应契约/配置语义/数据库结构。

## Capabilities

### New Capabilities

- 无。本次为纯结构重构，不引入新能力。

### Modified Capabilities

- 无。所有现有能力（`database-schema`、`edge-event-ingest`、`event-read-api`、`media-delivery`、`parcel-tracking`、`person-profile-registry`、`person-read-api`）的规格行为均不改变，故不产生 delta spec，变更声明 `skip_specs: true`。

## Impact

- Affected code：`Backend/app/` 全部模块移动并改名；`Backend/tests/` 仅改导入行；`Backend/tools/mcp_servers/bayhack_readonly.py` 改两处导入。
- APIs：无变化。所有路由路径、SSE 事件、错误码与响应结构保持不变，以全量测试与冒烟测试锁定。
- Deployment：`Dockerfile` 按目录复制、无逐文件引用；`supervisord.conf` 的 `app.main:app` 不变；容器端口默认 18000 不变。
- Risk：主要风险是导入层级写错或旧路径字符串残留（如 MCP 脚本路径），通过全仓 grep 残留扫描 + 容器内全量测试 + Agent 端到端冒烟三重验证兜底。文件移动使用 `git mv` 保留历史，回滚为反向移动并还原导入。

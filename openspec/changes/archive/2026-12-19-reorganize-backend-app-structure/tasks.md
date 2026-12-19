# Tasks

## 1. 包骨架与 core / domain 迁移

- [x] 1.1 创建 `app/core/`、`app/domain/`、`app/routes/`、`agent/` 四个包及各自的 `__init__.py`，并用 `git mv`（未跟踪文件用 `mv`）迁入 `config`、`db`、`errors`、`admission` 至 `app/core/`；验证方式：新路径文件存在、旧路径不存在，且各文件行数与迁移前一致（内容零修改）。
- [x] 1.2 迁入 `validation`、`derive`、`manifest`、`media`、`storage` 至 `app/domain/`，并把 domain 模块中指向 errors 的相对导入改为 `..core.errors`（同包的 `.media`、`.validation` 等不变）；验证方式：容器内 `python3 -c "import app.domain.validation, app.domain.derive, app.domain.manifest, app.domain.media, app.domain.storage"` 成功。
- [x] 1.3 确认 `app/core/` 内部相对导入（`db` 的 `.config`、`.errors`）在同包下无需改动；验证方式：容器内 `python3 -c "import app.core.config, app.core.db, app.core.errors, app.core.admission"` 成功。

## 2. routes 与 agent 迁移

- [x] 2.1 用 `git mv` 把六个 `routes_*.py` 迁入 `app/routes/` 并更名（`agent`、`events`、`frontend`、`media`、`parcels`、`profiles`），更新相对导入：`.admission`→`..core.admission`、`.errors`→`..core.errors`、`.derive` / `.validation` / `.manifest` / `.media` / `.storage`→`..domain.*`、`.agent_tools`→`..agent.tools`、`.agent_runtime`→`..agent.runtime`；验证方式：容器内六个 `app.routes.*` 模块全部导入成功。
- [x] 2.2 把 `agent_runtime.py`、`agent_tools.py` 迁入 `app/agent/` 并更名为 `runtime.py`、`tools.py`；更新 `tools` 的 `.derive` / `.validation` 为 `..domain.*`，并把 `runtime` 中 `_mcp_script` 的路径计算由 `parent.parent` 改为 `parents[2]`；验证方式：容器内 `import app.agent.runtime, app.agent.tools` 成功，且计算出的 MCP 脚本路径（`Backend/tools/mcp_servers/bayhack_readonly.py`）断言存在。

## 3. 入口与外部导入更新

- [x] 3.1 更新 `app/main.py` 的装配导入为新路径（`.core.config`、`.core.db`、`.core.errors`、`.agent.runtime`、`.routes.*`），`app.main:app` 启动目标不变；验证方式：容器内 `python3 -c "from app.main import app"` 成功且 OpenAPI 路径集合与迁移前一致。
- [x] 3.2 更新 `Backend/tests/` 全部绝对导入（`app.validation`→`app.domain.validation`、`app.errors`→`app.core.errors`、`app.config`→`app.core.config`、`app.derive`→`app.domain.derive`、`app.manifest`→`app.domain.manifest`、`app.media`→`app.domain.media`、`app.agent_runtime`→`app.agent.runtime`，`app.main` 不变；涉及 test_validation、test_parcels_integration、test_agent_runtime_unit、test_agent_integration、test_derive、test_media、test_media_delivery_integration、test_api_integration、test_manifest、test_frontend_read_integration）；验证方式：容器内跑上述单元测试文件全部通过。
- [x] 3.3 更新 `tools/mcp_servers/bayhack_readonly.py` 的两处导入为 `app.core.config`、`app.domain.validation`；验证方式：容器内管道喂入 JSON-RPC `tools/list` 帧，断言返回三个 bayhack 只读工具。

## 4. 残留扫描与集成验证

- [x] 4.1 全仓扫描旧路径残留（`app.routes_`、`app.agent_runtime`、`app.agent_tools` 及 `app/` 内旧相对导入形态），期望零残留（`openspec/` 历史文档除外）；验证方式：`grep -rn` 输出为空（排除 openspec 目录）。
- [x] 4.2 在容器内跑全量 `tests/`，期望结果与迁移前基线一致：99 通过、仅既有失败 `test_parcels_integration.py::test_lost_search_branches_and_truncation`；验证方式：`pytest -q` 输出对比基线无新增失败。
- [x] 4.3 以默认端口 18000 用 `docker compose` 启动新镜像冒烟：`/health` 返回 ok，并发一轮真实 Agent 对话查询种子事件，期望工具调用成功、`done` 事件 `citation_count ≥ 1`（同时证明 `_mcp_script` 路径与 MCP 注册有效）；验证方式：SSE 输出含 citation 事件且 HTTP 200。
- [x] 4.4 运行 `openspec validate reorganize-backend-app-structure --strict`；验证方式：命令退出码 0。

## Workflow follow-up

- 实施完成后先汇报测试与冒烟结果；归档需经明确要求，不自动归档（见 AGENTS.md 第 2.6 节）。

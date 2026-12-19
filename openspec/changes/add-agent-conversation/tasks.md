# Tasks

## 1. SDK PoC 与依赖

- [x] 1.1 对 `deepseek-harness-sdk==0.3.0rc2` 做 PoC 并记录结论：确认 MCP 服务器配置注入方式、`/permission read-only` 命令语义、增量通知字段结构、回调抛错中断等待是否有效；验证方式为检查已下载 wheel 源码与（如有凭据）一次真实最小对话，结论回填 `design.md` 的 D2/D4（无凭据：源码级结论已回填 design.md「PoC 记录」，真实链路四项未验证）
- [x] 1.2 在 `requirements.txt` 锁定 `deepseek-harness-sdk==0.3.0rc2`；验证方式：在容器内 `/opt/venv` 安装成功且 `python3 -c "from deepseek_harness import DeepSeekHarness"` 可导入

## 2. 数据库与配置

- [x] 2.1 新增 `migrations/004_agent_sessions.sql` 建 `agent_sessions`、`agent_messages`（外键仅两者之间、citations JSONB 数组检查、`(session_id,id)` 索引），不触碰核心四表；验证方式：空库应用 001/002/004 后 `\dt` 恰好六表且核心四表结构不变（集成测试夹具断言）
- [x] 2.2 扩展 `Settings`（`deepseek_api_key`、`deepseek_base_url`、`agent_provider`、`agent_model`、`agent_profile`、`agent_data_root`、`agent_turn_timeout_seconds`、`agent_max_history_messages`、`agent_max_history_chars`）并补 `.env` 说明；验证方式：单元测试断言 `from_env` 在缺省与覆盖两种情况下的取值

## 3. 只读工具与 MCP 服务器

- [x] 3.1 实现 `app/agent_tools.py` 三个只读工具（查事件列表、查事件详情、查人物）与 `build_citation`（字段取自核心表行、敏感列不返回）；验证方式：集成测试用真实行断言返回字段集与 citation 规范对象
- [x] 3.2 实现 `tools/mcp_servers/bayhack_readonly.py` stdio MCP 服务器（`initialize`/`tools/list`/`tools/call`），scope 由行迹相邻文件强制、每次调用把可引用键写入行迹 JSONL；验证方式：管道喂入 JSON-RPC 帧断言 `tools/list` 三工具齐全，容器内真实调用断言只读与行迹落盘

## 4. 运行时适配层

- [x] 4.1 实现 `app/agent_runtime.py` 的运行时协议、`FakeRuntime`、引用标记流式解析器（跨 chunk 闭合）与行迹读取；验证方式：`tests/test_agent_runtime_unit.py` 覆盖标记跨 chunk、未闭合标记冲刷、行迹命中/未命中判定
- [x] 4.2 实现 `DeepSeekHarnessRuntime`：预检（配置 + 导入 + 权限自检缓存）、进程级实例串行复用、每轮临时会话与历史回放 prompt、通知累计文本差分增量、取消时抛错中断并关闭实例；验证方式：无凭据时 `ensure_ready` 抛不可用（单元测试）；有凭据时真实一轮对话见 1.1 结论，无凭据则如实标注未验证（真实一轮对话未验证：当前环境无 `DEEPSEEK_API_KEY`）

## 5. 路由、SSE 与落库

- [x] 5.1 实现 `app/routes_agent.py` 会话接口（建/列/详/历史，升序 `after_id` 游标）并挂 `admit`；验证方式：集成测试断言创建 201、列表游标、历史顺序、未知会话 404
- [x] 5.2 实现双入口对话引擎：无状态 `POST /agent/chat` 与有状态 `POST /agent/sessions/{id}/chat`，共用「预检→插 user 行→工作线程生成→标记校验→SSE 转发→终态落库」管线，同会话互斥 409、断开存部分文本、失败不落助手行；验证方式：集成测试以 FakeRuntime 覆盖完整轮次、引用落库、二轮历史回放、伪造引用被丢弃、并发 409、中断存部分、无状态不落库，运行不可用时对话 503 而会话读路径仍可用

## 6. 文档与整体验收

- [x] 6.1 同步 `DATABASE_DESIGN.md`（8.3 状态、迁移表加 004 行）与 `FRONTEND_API.md`（5.1 增补有状态接口与 `done` 的 `session_id`/`message_id`）；验证方式：`grep` 确认关键段落已更新且与代码路径一致
- [x] 6.2 容器内全量测试与规范校验；验证方式：`docker compose` 重建后在容器内跑完全部 `tests/` 通过，`openspec validate add-agent-conversation --strict` 通过（全量 94 通过；唯一失败 `test_parcels_integration.py::test_lost_search_branches_and_truncation` 经新库对照证明为既有问题，与本变更无关；validate --strict 通过）

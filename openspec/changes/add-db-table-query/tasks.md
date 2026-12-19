# Tasks

## 1. 实现查表接口

- [x] 1.1 新增 `Backend/app/routes/db_query.py`，实现 `GET /api/v1/db/tables/{table_name}`：表名正则 + `information_schema` 真实业务表双重校验（排除 `schema_migrations`）、按列清单取数并排除 `feature` 列、有 `id` 时按 `id` 升序、值递归序列化、统一 `ApiError` 错误体；并在 `Backend/app/main.py` 注册路由。验证：容器内手动请求 `parcels` 表返回 200 且结构为 `{table, columns, items, count}`
- [x] 1.2 编写 `Backend/tests/test_db_table_query_integration.py` 覆盖规格场景：正常查表、空表、未知表、非法/注入形态表名、`schema_migrations` 被拒绝、`feature` 列不输出、时间与 `null` 格式化、行序为 `id` 升序。验证：`python -m pytest tests/test_db_table_query_integration.py -q` 全绿

## 2. 回归与验收

- [x] 2.1 在隔离库上运行后端全量测试（`PGDATABASE` 指向一次性库，媒体目录指向临时目录），确认无回归。验证：`python -m pytest tests -q` 全绿且隔离库已清理
- [x] 2.2 重建运行中容器后对真实接口冒烟：查一张真实业务表、未知表、`schema_migrations`、注入形态表名各一次。验证：HTTP 状态与错误码同规格，`schema_migrations` 与 `feature` 不出现在响应中
- [x] 2.3 运行 `openspec validate add-db-table-query` 并逐条核对任务完成情况。验证：校验通过，无未完成任务

## Workflow follow-up

- 归档变更: 用户确认后运行 `openspec-archive-change`（本任务不自动归档）。

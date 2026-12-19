# Design

## Context

后端为 FastAPI + PostgreSQL（pgvector），路由按域拆分在 `Backend/app/routes/`，统一走 `admit` 准入依赖、统一错误体与 `ApiError`。现有只读接口都是按业务语义定制的（事件、档案、包裹），没有“任意指定表”读取。表集合由 `Backend/migrations/*.sql` 定义（共 10 张业务表 + `schema_migrations`），且以列名为 `feature` 的向量列为敏感列，既有接口从不回显。

## Goals / Non-Goals

**Goals:**
- 指定表名即返回全表行；表名经真实业务表校验后才查询，杜绝拼接注入面。
- `feature` 列在取数阶段排除，不取回、不输出。
- 与既有路由风格一致：`APIRouter` + `admit` 依赖、`ApiError` 统一错误体、时间格式化复用 `format_timestamp`。

**Non-Goals:**
- 不做分页、过滤、排序参数（本期就是“查全部”语义）。
- 不做写操作，不改现有接口与迁移。
- 不引入鉴权（沿用现有统一准入点；后续接入鉴权时在此收紧）。

## Decisions

- 表名合法性双重校验：先正则 `^[a-z_][a-z0-9_]*$`（拒绝大写、空格、引号、分号等形态，含注入尝试）；再查 `information_schema.tables` 确认该表是 `public` 模式下的 `BASE TABLE` 且不为 `schema_migrations`。备选的硬编码表名白名单被弃：新增表要同步改代码、易漏；动态查信息模式则与真实库结构自洽。两层校验失败统一回 422 `validation_error`（`field=table_name`）。
- 取数列清单同样来自 `information_schema.columns`（按 `ordinal_position`），在服务端排除列名 `feature`，再用 `psycopg.sql.Identifier` 逐个引用表名与列名拼 `SELECT`。不使用 `SELECT *`，避免把向量取回进程。
- 行序：若列清单含 `id`，`ORDER BY "id"`；否则不加排序。
- 值序列化：递归转换——`datetime` 用既有 `format_timestamp` 输出毫秒 UTC；`date/time` 输出 ISO 字符串；`Decimal` 中整数值输出 int、其余输出 float；`UUID` 输出字符串；`list/dict` 递归；其余原样交给 JSON 编码。
- 响应结构 `{table, columns, items, count}` 与仓库既有列表接口的 `items` 习惯对齐，另带 `columns` 使空表也可知列结构。

## Risks / Trade-offs

- [任意业务表可读（含文件路径、会话内容）] → 仅受信网络部署；文档标注后续在 `admit` 接入鉴权时须单独收紧本接口。
- [大表全量返回体积失控] → 本期按需求“全部数据”交付，不分页；数据量到万级前可接受，届时再加分页参数（届时属需求变更）。
- [新增表自动可查可能超出预期] → 校验限定 `public` 基础表且排除迁移登记表；新表默认可查是本接口的预期行为。
- [无主键表行序不确定] → 明确不在规格中承诺其行序，仅承诺有 `id` 的表按 `id` 升序。

## Migration Plan

無迁移。部署即重建后端容器；回滚为撤销新路由文件与 `main.py` 的注册行，库与媒体卷不受影响。

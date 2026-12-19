## Why

联调和排查时只能通过既有业务接口读数据，无法快速核对某张表当前到底落了什么；直接进容器跑 SQL 又依赖部署环境。需要一个与业务接口同源的只读入口：指定表名即可返回该表全部行，方便开发和验收阶段自助核查数据库状态，同时不新增写操作面。

## What Changes

- 新增只读接口 `GET /api/v1/db/tables/{table_name}`：按表名返回该表全部数据行。
- 表名必须命中数据库中真实存在的业务表（`public` 模式下的基础表，排除迁移登记表 `schema_migrations`）；表名格式不合法或表不存在返回 422，不存在的表不做任何 SQL 拼接。
- 响应中不输出任何列名为 `feature` 的列（人脸/人体特征向量沿用既有“永不返回”约定），其余列原样返回，时间列格式化为毫秒精度的 ISO 8601 UTC 字符串。
- 响应结构为 `{table, columns, items, count}`：`columns` 为返回的列名（按表定义序，排除 `feature` 列），`items` 为行数组（每行是列名到值的对象），`count` 为行数。
- 行序确定性：表有主键 `id` 时按 `id` 升序；新表沿用无主键列时按表物理序返回（实现上不额外排序）。
- 不分页、不做行数上限参数（本期按“全部数据”交付）；表数据量大时调用方自担响应体积。
- 接口走统一准入依赖（`admit`），与现有路由一致；当前系统无鉴权，本接口同样仅适用于受信网络。

## Capabilities

### New Capabilities

- `db-table-query`: 通用查表只读接口——按表名返回全表数据、表名校验、敏感列（`feature`）不输出、统一错误与准入。

### Modified Capabilities

- （无。）既有能力的需求不变；`person-reid-matching` 等能力“特征向量不回显”的既有约定在本接口同样生效，不修改其需求文本。

## Impact

- 代码：新增 `Backend/app/routes/db_query.py`，在 `Backend/app/main.py` 注册路由；不修改现有路由、迁移和配置。
- API：新增 `GET /api/v1/db/tables/{table_name}`。
- 测试：新增 `Backend/tests/test_db_table_query_integration.py`，覆盖正常查表、`feature` 列不输出、未知表名、非法表名（含注入形态）被拒绝。
- 安全注意：该接口可读任意业务表全部行（含媒体文件路径、会话内容等内部数据），仅应在受信网络使用；后续接入鉴权时应在本接口收紧准入。

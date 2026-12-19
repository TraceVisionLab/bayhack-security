# Proposal

## Why

按快递单号查询包裹位置、并在包裹疑似丢失时收敛出在目标货架/层数/时段内有过交互的候选人，是已确认的业务需求（`Backend/docs/EDGE_REQUIREMENTS.md` 第 5.4、5.5、6.4 节），但现有四张核心表（`person_profiles`、`events`、`action_details`、`recordings`）没有任何包裹字段，单号到货架/层号的映射无处维护。本 change 在核心四表字段、约束与既有写入语义零改动的前提下，通过新增两张包裹表与三个接口补上这层关系：快递员扫码上报建档并登记位置，调用方按单号查询，丢失时按锚点窗口只读收敛。单号全局唯一（已确认假设），当前实现以模拟数据联调验证为准。

## What Changes

- 新增迁移 `003_parcels.sql`：新建 `parcels`（单号本体，全局唯一）与 `parcel_records`（入/出库流水，含取件码、货架、层数）两张表；外键只存在于这两张新表之间；`001_init.sql` 与 `002_frontend_read_indexes.sql` 零改动。
- 新增扫码上报接口 `POST /parcels/scan-records`：快递员扫描后上报快递单号、取件码、货架号、层号与发生时间；首次入库扫码自动建档；以 `client_record_id` 幂等，同载荷重放返回原结果、异载荷返回 409。
- 新增单号查询接口 `GET /parcels/{parcel_no}`：返回包裹状态、当前位置、取件码与全部流水；状态与位置从流水派生并包含当前层数，不复制存储快照。
- 新增丢失收敛查询接口 `POST /parcels/lost-search`：按单号精确匹配定位包裹，取锚点入库的货架/层数，在时间窗内跨录像收敛候选人（已知人物分组、未知事件单列）；纯只读，不下责任结论，不输出概率分数。
- 同步文档口径：`DATABASE_DESIGN.md` 升至 v0.4（包裹两表正式纳入、迁移顺序更新、原“包裹暂停”表述改写），`FRONTEND_API.md` 接口清单与不支持功能表同步单号查询/收敛口径。
- 明确不在本范围：改动核心四表任何字段或边缘上报清单、不做包裹—事件自动归属绑定、多模态复核 Tier A 优先排序（复核表当前暂停）、责任认定与报告导出、鉴权改造（新路由与既有路由同走统一准入点）。

## Capabilities

### New Capabilities
- `parcel-tracking`: 包裹单号登记（扫码建档/流水幂等）、从流水派生的状态与位置（货架、层数、取件码）查询，以及丢失场景下按锚点与时间窗的只读候选收敛（含覆盖计数与结论枚举）。

### Modified Capabilities
- （无既有 capability 行为变更；主规格 `openspec/specs/` 当前为空，前序进行中 change 的 `database-schema` 将包裹列为延期范围，本 change 落地后由归档顺序衔接，不在本 change 内直接改写其增量。）
- **BREAKING**：无。核心四表结构、既有接口路径/字段/语义均不变。

## Impact

- 数据库：新增迁移 `003`，执行器按文件名顺序在 `002` 之后自动应用；已有环境只需补跑 `003`，无数据迁移；回滚为按序删除两张新表（仅在确认放弃包裹数据时执行）。
- 代码：新增 `Backend/app/routes_parcels.py`，在 `Backend/app/main.py` 注册路由；复用既有统一准入点、错误结构、校验助手与连接池，不引入新依赖。
- 契约：以 `Backend/docs/EDGE_REQUIREMENTS.md` 第 6.4、7.4、9 节为业务基线，但字段命名对齐现行四表口径（`human_id`、整数自增 `id`、`levels`）；冲突处以本 change 的 design 决策为准。
- 验收：以真实 PostgreSQL(pgvector) 容器应用 `001+002+003`、用模拟样本逐项断言三接口各分支与纯只读、核心表结构零变化为准（见 tasks 验证项）。

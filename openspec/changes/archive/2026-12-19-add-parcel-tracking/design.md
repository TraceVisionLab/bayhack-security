# Design

## Context

核心四表已由迁移 `001` 落地、前端读索引由 `002` 落地，字段与约束为硬约束（用户确认：可增表/新表字段，不可影响核心表和字段）。`Backend/docs/EDGE_REQUIREMENTS.md` 第 5.4/5.5/6.4/7.4/9/12.2 节给出了包裹流水、锚点、窗口、覆盖与结论口径，但其字段名（`person_id`、`sequence_no`、`shelf_level`）与迁移编号（005–007）属于旧口径，必须对齐现行库（`human_id`、整数 `id`、`levels`、迁移继续 `003`）。MVP 无鉴权：新路由与既有路由同走 `admit` 统一准入点，错误体沿用 `{code,message,request_id,details?}`。业务假设已确认：单号全局唯一；快递员扫码枪扫描是包裹建档时机（单号+取件码+货架号+层号主动上报）；当前先做接口与模拟数据验证。

## Goals / Non-Goals

**Goals:**

- 用两张新表维护「单号 → 流水 → 货架/层号/取件码」映射，状态与位置从流水单一派生、无快照漂移。
- 落地扫码上报（自动建档+幂等）、单号查询、丢失收敛三个接口，收敛输出与 EDGE 固定样例口径一致（经现行字段翻译）。
- 证明核心四表结构与既有边缘写入路径在迁移与运行期均不受影响（列集合、约束、无指向包裹的新增外键）。

**Non-Goals:**

- 修改核心四表字段、边缘上报清单（不新增扫码单号到 events），不做包裹—事件自动归属绑定。
- 多模态复核与 Tier A 优先排序（复核表暂停）；本期已知人物统一 `tier=B`，复核落地后可细化分层。
- 责任认定、概率分数、报告导出、追踪单建单；人工核查留痕触碰核心事实。

## Decisions

### D1. 两表结构与派生单源

`parcels(id BIGSERIAL PK, parcel_no TEXT NOT NULL UNIQUE, created_at)` 只存单号本体；`parcel_records(id, parcel_id FK→parcels RESTRICT, client_record_id TEXT NOT NULL UNIQUE, record_type inbound|outbound, pickup_code TEXT, shelf_id TEXT, levels SMALLINT, occurred_at TIMESTAMPTZ NOT NULL, created_at)` 存流水。库级 CHECK：`inbound` 时 `pickup_code/shelf_id/levels` 非空且 `levels` 1–20；`outbound` 时三者必须为 null。状态以 `(occurred_at, id)` 最大流水派生（入库→`in_stock` 含位置，出库→`outbound` 位置为空，无流水→`pending`），取件码取最新入库流水——本体不复制状态/位置，备选的「parcels 上存 current_shelf 快照」因双写漂移被否，与 EDGE 第 7.4 节一致。流水索引 `(parcel_id, occurred_at DESC, id DESC)` 一条足够（每单流水量小），不为 `record_type` 再加复合索引。

### D2. 扫码上报语义与幂等

`POST /parcels/scan-records`：入库时快递员扫码上报单号、取件码、货架号、层号、发生时间（`occurred_at`，ISO 8601 UTC）与幂等键 `client_record_id`；包裹不存在则自动建档（建档时机已确认），存在则追加流水（允许再次入库＝移位，以时间最新者派生位置）。出库只允许已登记单号（未登记 404 `parcel_not_registered`，不自动建档）且禁止携带取件码/货架/层号（422）。幂等键比较载荷：单号、类型、取件码、货架、层号、发生时间逐项相同→200 原结果；任一不同→409 `parcel_record_conflict`。建档与首条流水同事务；唯一冲突（并发重放）由事务回滚后重查比对，沿用既有路由的连接池/准入/错误结构风格。

### D3. 排序键：`occurred_at` 为主、`id` 决胜

不用 EDGE 的 `sequence_no`：以发生时间定先后、插入序 `id` 决胜，允许迟报流水按其真实发生时间归位（锚点与状态派生共用同一排序）。代价是边缘/扫码枪时钟错误会污染派生；与全系统已采信的「边缘 UTC、后端强校验格式」口径一致（D-07），本期接受。校验复用 `parse_timestamp`/`validate_id_text`，字符串不 trim、不改大小写。

### D4. 丢失收敛（纯只读）与覆盖口径

锚点＝`as_of`（缺省当前 UTC）前 `(occurred_at, id)` 最大入库；默认窗口 `[锚点, as_of)`，锚点后最早出库早于右界时截断并回显 `anchor_outbound_at`；人工窗口两端必填、`start<end` 且 `end<=as_of`，否则 422 `invalid_window`。命中事件＝`events.action='interaction'` 且 `started_at ∈ [start,end)` 且经 `action_details` 命中锚点货架+层号（用 EXISTS，详情 5 行同值）。覆盖计数按现行一录像一事件口径定义：`published_recording_count`＝窗口内有 interaction 事件的录像去重数，`uncovered_recording_count`＝货架/层号命中但 `started_at` 为 null 的录像去重数（无法定位、不得计作无事件），`matched_event_count`＝命中事件数。结论枚举沿用 EDGE 第 9 节（HTTP 映射：`parcel_not_registered` 404、其余校验失败 422、成功类 200）。固定样例按现行字段翻译后逐项断言（意图者 `person-a-001` 两事件、未知 1、覆盖 2/1/3）。`parcel_never_inbound` 与 `location_incomplete` 在正常扫码流中不可达（包裹只由入库自动建档、入库层号必填），保留防御分支供未来预登记/历史数据，测试中以直接写库的登记行覆盖。

### D5. 迁移、顺序与回滚

`003_parcels.sql` 只含两张 CREATE TABLE + 一条 CREATE INDEX + CHECK 约束，`IF NOT EXISTS` 与执行器事务内逐条切分兼容（避开字符串内分号）。顺序为 `001→002→003`，已有环境补跑 `003` 即可。回滚＝确认放弃包裹数据后按 `parcel_records→parcels` 逆序 DROP 两表；代码回滚只需摘除路由注册。归档顺序：建议先归档 `frontend-database-design` 再同步本能力，避免两份 delta 对同一批延期表的表述冲突；其规格中的「本 change 不建表」限定于该 change 自身迁移，与本 change 不冲突。

## Risks / Trade-offs

- [扫码时钟/补录时间错误污染派生状态与锚点] → 排序键全链路一致、迟报按发生时间归位；联调期以模拟数据校准上报时钟，必要时后续评审强制 `occurred_at` 不得晚于服务端时间。
- [候选人被误读为责任人] → 响应固定 `note` 声明不证明取走行为；不输出分数；名称用 candidates/候选，仅陈述窗口内交互事实。
- [不同 `client_record_id` 的重复扫码产生重复流水] → 幂等键由扫码端生成策略保证（同一次扫描重发同键）；派生只取最新流水，重复入库不改变结论口径。
- [无多模态复核时分层简化] → 已知人物统一 `tier=B` 并在文档标注；复核 change 落地后按 `consistent` 优先细化为 A/B，不改本表结构。
- [单号全局唯一假设与真实多承运商撞号] → 已按用户确认采用；若后续出现撞号，评审以 (承运商, 单号) 联合键另行迁移，本期不预留字段。

## Migration Plan

1. 新环境：执行器按序应用 `001`、`002`、`003`；校验用户表恰为核心四表+两张包裹表、核心列集合不变、无核心指向包裹的外键。
2. 已有环境：仅补跑 `003`；三个接口随新路由上线，边缘与前端既有调用不受影响。
3. 回滚：摘除路由注册；确认不要包裹数据后 `DROP TABLE parcel_records, parcels`（逆序）；核心四表与已验证数据不受影响。
4. 后续：多模态复核落地后细化 Tier 分层；如需中央预登记包裹，再评估开放 `pending` 建档入口。

## Open Questions

可延期且不改变当前规格/决策/任务拆分：B-02~B-04（冗余、无幂等上报、可空时间）在本能力下沿用对四表既有结论；预登记入口、多承运商联合键、复核分层细化均在出现真实需求时单独立项。

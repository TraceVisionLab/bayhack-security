# Design

## Context

数据库基线是迁移 `001_init.sql` 已落地的四张表（`person_profiles`、`recordings`、`events`、`action_details`）及初版索引，三个边缘接口已由前序 change `implement-backend-three-interfaces` 实现（主规格 `openspec/specs/` 尚未同步该 change，当前为空）。`Frontend_web/FRONTEND_API.md` 在此之上新增前端只读面（事件/人物查询、首页汇总、媒体、Agent 内部工具、孪生快照与增量），其第 2 节字段字典是本设计的输入。

先行约束均已与用户确认：不改变任何现有字段；直接更新既有 `Backend/docs/DATABASE_DESIGN.md` 而非新建文档；允许仅新增索引的迁移；录像按 MP4(H.264) 假定；允许另行设计辅助新表但不改变核心四表。需要如实记录的现状是：文档 v0.3 与迁移 `002` 已在本次 OpenSpec change 建立之前产出并验证过（真实 PostgreSQL 实跑、派生断言、EXPLAIN 索引命中、单元测试），本 change 的职责是把结论收编为规格与任务，apply 阶段按 tasks 逐项核验现有制品并勾选，不预期返工。

## Goals / Non-Goals

**Goals:**

- 证明前端每一个字段只来自持久化列、关联列或可复现的计算公式，给出可逐项核对的映射（规范细节见 `DATABASE_DESIGN.md` 第 6 节）。
- 让全部前端读查询都有明确索引落点，且只通过新增索引解决，不触碰字段。
- 把保密边界固化在数据库契约层：`feature` 与三个 `*_path` 永不返回，媒体缺失与行缺失严格区分错误码。
- 给辅助表给出可评审的字段设计与启用门槛，同时保证本 change 不建表、不加外键。

**Non-Goals:**

- 实现前端只读接口的路由与响应组装（后续 change）。
- 给核心表加列（含业务 ID 幂等列）、改类型/可空性/约束，或新建核心业务表。
- 建设设备状态、直播、转码等能力；`cameras`/`shelves`/Agent 会话表的实际建表。
- 修正 xlsx 遗留的冗余与无幂等口径（B-02~B-04），本 change 只记录其保留状态。

## Decisions

### D1. 派生字段只在查询层计算，不落库、不建视图

时长、事件偏移、帧序号/帧时间、在场、计数、最近事件等全部由应用查询按公式计算：`duration_ms` 与 `offset_seconds` 用时间差的毫秒/秒值（任一端为 null 结果即 null）；`frame_index` 用同事件内按 `id` 升序的 `ROW_NUMBER()`；`captured_at` 从 `image_path` 文件名取最后一个 `/` 之后、第一个 `.` 之前的段，按 `YYYYMMDDTHHmmssfffZ` 校验后转 UTC 时间，解析失败为 null；事件的 `shelf_id`/`levels` 用 `LEFT JOIN LATERAL` 取同事件 `id` 最小的一行，筛选时用同行 `EXISTS`；在场用 `LEFT JOIN LATERAL` 取每人 `action IN ('in','out')` 的最大 `id` 行派生；窗口计数按 `started_at ∈ [time_from, time_to)` 分组（null 时间天然不计入），最近事件不跟窗口走；`data_updated_at`（全表 `started_at` 最大值）与 `latest_event_id`（全表 `id` 最大值）是两个独立口径，不互相推导。

备选被否：新增计算列会违反「不改现有字段」硬约束且要维护与源列一致性；数据库视图虽不改字段，但把关联与派生语义藏进第二套对象、与应用查询骨架双份维护；汇总中间表需要写入路径，与只追加、无前端写入的边界冲突。

### D2. 读路径只加索引，迁移 `002` 五个索引

| 索引 | 支撑的查询 |
| --- | --- |
| `idx_events_human_id_id (human_id, id DESC)` | 按人事件列表、每人最近事件、每人最近 `in`/`out` |
| `idx_events_action_id (action, id DESC)` | 按动作筛选、最近 interaction 列表 |
| `idx_events_camera_id_id (camera_id, id DESC)` | 按摄像头最近事件、每编号最大事件 |
| `idx_events_started_at_action (started_at, action)` | 时间窗口按动作分组计数 |
| `idx_action_details_shelf_levels_event_id (shelf_id, levels, event_id)` | 按货架+层数关联筛选事件 |

全部列表仍按主键 `id` 游标（孪生增量 `id > after_id` 升序），无需额外索引；初版索引全保留不删（删除属回退操作，增加回滚成本也无必要）。`levels` 单独筛选时复合索引前导列缺失，为它再加一个 `(levels, ...)` 索引会放大每次写入成本，当前规模接受顺序扫描余量。迁移执行器在事务内逐条执行 SQL（见 `app/db.py`），`CONCURRENTLY` 不能在事务块内运行，故 `002` 用普通 `CREATE INDEX IF NOT EXISTS`；未来数据量使建索引阻塞写入时，由运维在迁移之外手动并发建同名索引。

### D3. 敏感列保密在应用组装层，数据库只存私有键

三个 `*_path` 与 `feature` 从不出现在前端响应；可用性按「路径非空且非空串」派生（防事务占位空串被当真），媒体 URL 由应用层用行主键与百分号编码后的 `human_id` 拼装。行不存在回 `not_found`、行在但私有存储无字节回 `media_missing`，两者不可合并，前端据此决定占位与禁用控件。备选「返回存储键让前端直连存储」被否：本设计为私有存储、不生成公网链接。

### D4. 视频按 MP4(H.264) 假定，不存格式列

不在 `recordings` 增加容器/编码列：扩展名已在入库探测时写入服务端生成的存储键（`app/media.py: probe_video`），格式信息可由键名与文件头得到。新增格式列既违反不改字段约束，又会与真实字节漂移。代价是非 MP4 容器可能通过探测入库却无法被浏览器直连播放；本 change 记录该假定（对应待确认项 F-01），转码或播放方案另行评审，不预留字段。

### D5. 辅助表只设计、延期建表，且不回头给核心列加外键

`cameras`/`shelves` 以现有文本编号本身作主键（自然键），只登记展示名、位置/层数上限与登记维护时间，刻意不存在线/信号/固件状态与三维坐标（状态本期明确不展示，坐标归前端静态配置，避免双份真源）；`agent_sessions`/`agent_messages` 用 `citations JSONB` 存引用键而非复制引用行本体。回头给 `events.camera_id`、`action_details.shelf_id` 加外键会改变既有列约束并可能拒绝历史数据，明确禁止；需要校验时由应用层可选读取登记表。会话表启用还须先给 `POST /agent/chat` 增加 `session_id` 并改前端历史真源（`FRONTEND_API.md` 5.1 的无状态口径随之修订），故四表整体从未来迁移 `003` 起逐项评审、本 change 不建。

### D6. 迁移顺序与回滚

顺序固定为 `001`（核心四表，已落地）→ `002`（本 change，仅索引）→ `003`（未来辅助表，逐项批准后）。执行器按文件名顺序、已执行版本记入 `schema_migrations`，`002` 全部 `IF NOT EXISTS` 可重入。回滚只需按名 `DROP INDEX` 五个 `002` 索引并回退文档版本，不涉及数据迁移。新库从零执行 `001`、`002` 后用户表恰为四张，可作延期验收的直接证据。归档顺序上，前序 change `implement-backend-three-interfaces` 尚未归档、主规格为空；本 change 的 `database-schema` 是独立 ADDED 能力，与其规格无同名冲突，归档时按先同步前序、再同步本 change 或一并归档均可。

## Risks / Trade-offs

- [在场派生在漏报 `out` 或时间为空时失真] → 标签只写「最近一次为进入/离开」的事实表述，无 `in`/`out` 显示未知；孪生增量只驱动动画、不在前端重算在场，结论以快照为准。
- [`captured_at` 只存在于文件名字段且入库截断到毫秒] → 解析失败一律 null 不猜测；模板由服务端生成保证恒定格式，与原始值的误差在 1ms 以内且只影响帧偏移展示。
- [恰好 5 帧与 5 行同货架层数只有事务层保证] → 查询用首行关联与同行 `EXISTS`，并在文档中标明该不变量来源；绕过上报接口直写库的数据不在保证内。
- [其他] → `levels` 单独筛选与窗口计数在数据量增长后可能成为慢查询：先观察 `EXPLAIN`/慢日志，再议补索引，不预先堆叠。
- [普通 CREATE INDEX 建索引期间锁定写入] → 当前只追加且量小可接受；量大时改运维并发建索引并保持同名。
- [非 MP4 容器在 `media_available=true` 时浏览器仍播不了] → 前端以关键帧与占位降级，假定记入待确认项，出现真实非 MP4 来源再开转码 change。
- [无业务 ID，断网补传可能产生重复行] → 本 change 维持该已知边界（边缘避免重发），因为补列与不改字段冲突，须独立评审。

## Migration Plan

1. 新环境：执行器按序应用 `001`、`002`；校验用户表恰为四张核心表、`pg_indexes` 含五个 `002` 索引、既有列无新增外键。
2. 已有环境：仅补跑 `002`；索引为 `IF NOT EXISTS`，重复执行无副作用。
3. 回滚：按名删除五个 `002` 索引、文档回退至 v0.2；四表数据与边缘接口不受影响。
4. 后续：辅助表在逐项评审通过、（会话表）接口契约先行修订后，从迁移 `003` 起单个表逐个落库；前端只读接口路由在独立 change 中实现并引用本设计查询骨架。

## Open Questions

以下项可延期且不改变当前规格、决策或任务拆分，仅作保留记录（详见 `DATABASE_DESIGN.md` 第 10 节）：B-02 录像表 `human_id`/`action` 与事件冗余是否接受（读面以 `events` 为准）；B-03 上报无幂等、重复上报产生重复行是否接受（边缘补传纪律）；B-04 时间字段库层可空、接口层必填是否接受（前端 null 口径已定）；F-03 辅助表各表启用时机（逐项评审后从 `003` 起）。

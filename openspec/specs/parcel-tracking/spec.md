# parcel-tracking Specification

## Purpose

包裹追踪能力：维护快递单号与货架、层数、取件码的映射流水，提供按单号派生当前位置的查询，并在包裹疑似丢失时按锚点与时间窗只读收敛出可能错取的候选人，全程不改动四张核心事件表。

## Requirements

### Requirement: Scan inbound registers parcel and location

系统 SHALL 通过 `POST /parcels/scan-records` 在 `record_type=inbound` 时接受 `parcel_no`、`pickup_code`、`shelf_id`（1–100 字符）、`levels`（整数 1–20）、`occurred_at` 与 `client_record_id`；单号全局唯一，包裹不存在时自动建档，并返回 201 与派生的在库状态。

#### Scenario: First inbound scan creates parcel

- **WHEN** 快递员首次扫到未登记单号并上报入库（单号、取件码、货架、层号、发生时间、幂等键齐全）
- **THEN** 系统新建包裹与一条入库流水，返回 201，状态为 `in_stock` 且当前位置为本次货架/层号

#### Scenario: Later inbound scan updates location

- **WHEN** 同一单号以新的 `client_record_id` 再次上报入库到另一货架/层号
- **THEN** 系统新增一条流水，包裹当前位置派生为最新入库位置，不改写旧流水

### Requirement: Scan outbound requires registered parcel and no location

系统 SHALL 仅接受已登记单号的 `outbound` 扫码（只含单号、幂等键与发生时间）；出库携带非空的取件码、货架或层号返回 422 `validation_error`，单号未登记返回 404 `parcel_not_registered`。

#### Scenario: Outbound scan for unknown parcel rejected

- **WHEN** 调用方对未登记单号上报出库
- **THEN** 系统返回 404 `parcel_not_registered`，且不新建包裹或流水

#### Scenario: Outbound with shelf fields rejected

- **WHEN** 调用方以 `outbound` 上报且 `shelf_id`/`levels`/`pickup_code` 任一非空
- **THEN** 系统返回 422 `validation_error`，不写入流水

### Requirement: Idempotent scan replay and conflict

系统 SHALL 按全局唯一的 `client_record_id` 幂等：载荷完全相同（含单号、类型、取件码、货架、层号、发生时间）时返回 200 与原流水结果且不新增行；同键载荷不同返回 409 `parcel_record_conflict`。

#### Scenario: Identical replay returns original

- **WHEN** 调用方以已成功的扫描载荷原样重放（同 `client_record_id`）
- **THEN** 系统返回 200，`record_id` 与首次相同，流水总数不变

#### Scenario: Conflicting replay rejected

- **WHEN** 调用方复用已存在的 `client_record_id` 但改变任一载荷字段
- **THEN** 系统返回 409 `parcel_record_conflict`，不新增行

### Requirement: Parcel status and location derived from records

包裹状态与位置 SHALL 从流水派生：无流水为 `pending`，按 `occurred_at`、再 `id` 取最新一条为入库时为 `in_stock`（含该条货架/层号），为出库时为 `outbound`（当前位置为空）；取件码取最新入库流水的取件码。

#### Scenario: Query parcel after inbound

- **WHEN** 调用方以 `GET /parcels/{parcel_no}` 查询已有入库流水的包裹
- **THEN** 系统返回 `status=in_stock`、当前货架/层号与取件码，并按时间升序返回全部流水

#### Scenario: Query parcel after outbound

- **WHEN** 包裹在入库后已有出库流水
- **THEN** 系统返回 `status=outbound`、当前货架/层号为 null，取件码仍为最新入库的取件码

### Requirement: Exact parcel number matching

单号查询 SHALL 按文本精确匹配 `parcel_no`（保留前导零与大小写，不转数值）；未登记返回 404 `parcel_not_registered`，不存在去零或大小写折叠的近似命中。

#### Scenario: Leading-zero mismatch does not hit

- **WHEN** 调用方以去掉前导零的单号查询已登记包裹
- **THEN** 系统返回 404 `parcel_not_registered`

### Requirement: Lost search anchor and window

丢失收敛 SHALL 取 `as_of` 前按 `occurred_at`、再 `id` 最大的入库流水为锚点；默认窗口为 `[锚点时间, as_of)`，锚点后最早的出库流水若早于窗口右界则截断右界并回显；人工窗口必须同时给出起止、满足开始小于结束且结束不晚于 `as_of`，否则 422 `invalid_window`。

#### Scenario: Derived window truncated by outbound

- **WHEN** 锚点入库后在 `as_of` 前已有出库流水
- **THEN** 窗口右界截断为该出库时间，`window_source=derived` 且回显 `anchor_outbound_at`

#### Scenario: Invalid manual window rejected

- **WHEN** 人工窗口起止倒置、只给一端或结束晚于 `as_of`
- **THEN** 系统返回 422 `invalid_window`，不执行收敛

### Requirement: Lost search convergence and coverage

系统 SHALL 在窗口内跨录像检索 `action=interaction` 且命中锚点货架与层数的事件（`started_at` 半开区间相交即纳入），命中判定以事件级 `shelf_id`/`levels` 为准（历史事件级列为空时回退首行动作详情）；已知人物按人分组为候选（当前统一层级 `B`），未知人物单列。锚点同货架但层未知（事件级 `levels=-1`）的事件不计入精确命中与覆盖命中计数，单列 `unknown_level_events` 待核（每项含 `event_id`、`human_id`（可为 null）、`recording_id`、`camera_id`、`started_at`）并给出 `unknown_level_event_count`；货架未知事件本期只计入已发布录像覆盖计数，不单列。响应含覆盖计数，且不输出概率分数、不认定责任。

#### Scenario: Candidates found in anchor location

- **WHEN** 窗口内锚点货架/层数有一名已知人物发生过交互事件
- **THEN** 系统返回 200 `conclusion=candidates_found`，该人物列入候选并带事件 id 列表与封面可用性，前导零单号精确命中

#### Scenario: Only unknown events in window

- **WHEN** 窗口内仅有未识别人物（`human_id` 为 null）的命中事件
- **THEN** 系统返回 200 `conclusion=only_unknown_events`，未知事件单列且不生成候选人

#### Scenario: Unknown-level events listed separately

- **WHEN** 窗口内同货架存在层为 -1 的交互事件、且没有任何精确层命中
- **THEN** 该事件出现在 `unknown_level_events` 并计入 `unknown_level_event_count`，不混入候选与精确 `matched_event_count`

#### Scenario: Zero-frame interaction is recallable

- **WHEN** 窗口内一条零帧 interaction 事件的事件级货架层与锚点一致
- **THEN** 该事件按精确命中纳入候选分组，不因无关键帧被漏检

### Requirement: Lost search edge conclusions

包裹已登记但在 `as_of` 前无任何入库流水时系统 SHALL 返回 422 `parcel_never_inbound`；锚点货架或层号为空时返回 200 `location_incomplete` 且不做层级收敛；覆盖内没有任何精确命中、也没有未知人物命中时，若存在未知层待核事件返回 200 `only_unknown_level_events`，否则返回 200 `no_candidates_in_coverage`。结论优先级为 `candidates_found` > `only_unknown_events` > `only_unknown_level_events` > `no_candidates_in_coverage`。

#### Scenario: Registered parcel never inbound

- **WHEN** 单号已建档（例如直接登记）但没有任何入库流水
- **THEN** 系统返回 422 `parcel_never_inbound`

#### Scenario: Only unknown-level events

- **WHEN** 锚点合法，窗口内没有精确命中事件，但同货架有层未知的交互事件
- **THEN** 系统返回 200 `conclusion=only_unknown_level_events`，候选为空且待核列表非空

#### Scenario: No matched events in coverage

- **WHEN** 锚点合法但窗口内没有任何命中锚点货架/层数的交互事件，也没有未知层事件
- **THEN** 系统返回 200 `conclusion=no_candidates_in_coverage`，候选与未知事件均为空

### Requirement: Lost search is read-only

丢失收敛查询 SHALL 只读：执行前后 `parcels`、`parcel_records` 与四张核心表的行数均不得变化，结果中候选仅表示窗口内在目标位置有过交互的已知人物，并附说明不证明其取走目标包裹。

#### Scenario: No writes during lost search

- **WHEN** 调用方执行任意一次丢失收敛查询（含命中与未命中分支）
- **THEN** 全部业务表行数与查询前一致，响应含覆盖计数与不证明责任的说明

### Requirement: Core tables remain unchanged

本能力 SHALL 只新增 `parcels`、`parcel_records` 两张表（外键只存在于两者之间）；四张核心表的结构变更新增列与约束由 `database-schema` 能力的迁移 `006`/`007` 统一规定，本能力的任何迁移 SHALL NOT 给核心表新增指向包裹表的外键或触发器。

#### Scenario: Schema applies without parcel foreign keys on core tables

- **WHEN** 在空数据库上依次应用迁移 `001`、`002`、`003`、`004`、`005`、`006`、`007`
- **THEN** 核心四表上不存在指向包裹表的外键，包裹两表的外键只存在于彼此之间

#### Scenario: Schema applies without core changes

- **WHEN** 在空数据库上依次应用迁移 `001`、`002`、`003`
- **THEN** 核心四表列集合与约束不变，核心表上不存在指向包裹表的外键

# parcel-tracking Specification

## MODIFIED Requirements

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

### Requirement: Core tables remain unchanged

本能力 SHALL 只新增 `parcels`、`parcel_records` 两张表（外键只存在于两者之间）；四张核心表的结构变更新增列与约束由 `database-schema` 能力的迁移 `006`/`007` 统一规定，本能力的任何迁移 SHALL NOT 给核心表新增指向包裹表的外键或触发器。

#### Scenario: Schema applies without parcel foreign keys on core tables

- **WHEN** 在空数据库上依次应用迁移 `001`、`002`、`003`、`004`、`005`、`006`、`007`
- **THEN** 核心四表上不存在指向包裹表的外键，包裹两表的外键只存在于彼此之间

#### Scenario: Schema applies without core changes

- **WHEN** 在空数据库上依次应用迁移 `001`、`002`、`003`
- **THEN** 核心四表列集合与约束不变，核心表上不存在指向包裹表的外键

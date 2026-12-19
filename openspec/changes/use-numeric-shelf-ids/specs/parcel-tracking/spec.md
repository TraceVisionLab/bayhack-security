# 货架号整数化

## MODIFIED Requirements

### Requirement: Scan inbound registers parcel and location

系统 SHALL 通过 `POST /parcels/scan-records` 在 `record_type=inbound` 时接受 `parcel_no`、`pickup_code`、`shelf_id`（JSON 整数 1–2147483647）、`levels`（JSON 整数 1–20）、`occurred_at` 与 `client_record_id`；单号全局唯一，包裹不存在时自动建档，并返回 201 与派生的在库状态。

#### Scenario: First inbound scan creates parcel

- **WHEN** 快递员首次扫到未登记单号并上报入库（单号、取件码、货架、层号、发生时间、幂等键齐全）
- **THEN** 系统新建包裹与一条入库流水，返回 201，状态为 `in_stock` 且当前位置为本次货架/层号

#### Scenario: Later inbound scan updates location

- **WHEN** 同一单号以新的 `client_record_id` 再次上报入库到另一货架/层号
- **THEN** 系统新增一条流水，包裹当前位置派生为最新入库位置，不改写旧流水

#### Scenario: 拒绝非整数或越界位置

- **WHEN** 入库的任一位置字段为字符串、布尔值、浮点数、空值或超出各自范围
- **THEN** 返回 422 `validation_error`，定位错误字段，包裹和流水均无新增

#### Scenario: 数字位置可幂等回放

- **WHEN** 原样重复提交货架 3 第 2 层的入库请求
- **THEN** 返回 200，位置仍为整数且只有一条入库流水，单号和取件码保留原字符串及前导零

### Requirement: Parcel status and location derived from records

包裹状态与位置 SHALL 从流水派生：无流水为 `pending`，按 `occurred_at`、再 `id` 取最新一条为入库时为 `in_stock`（含该条货架/层号）。扫码结果与单号查询中的 `shelf_id`、`levels`、`current_shelf_id`、`current_levels` 有值时均为 JSON 整数，最新记录为出库时为 `outbound`（当前位置为空）；取件码取最新入库流水的取件码。

#### Scenario: Query parcel after inbound

- **WHEN** 调用方以 `GET /parcels/{parcel_no}` 查询已有入库流水的包裹
- **THEN** 系统返回 `status=in_stock`、当前货架/层号与取件码，并按时间升序返回全部流水

#### Scenario: Query parcel after outbound

- **WHEN** 包裹在入库后已有出库流水
- **THEN** 系统返回 `status=outbound`、当前货架/层号为 null，取件码仍为最新入库的取件码

### Requirement: Lost search anchor and window

丢失收敛 SHALL 取 `as_of` 前按 `occurred_at`、再 `id` 最大的入库流水为锚点，锚点货架和层号以整数回显并按相同数值匹配事件；默认窗口为 `[锚点时间, as_of)`，锚点后最早的出库流水若早于窗口右界则截断右界并回显；人工窗口必须同时给出起止、满足开始小于结束且结束不晚于 `as_of`，否则 422 `invalid_window`。

#### Scenario: Derived window truncated by outbound

- **WHEN** 锚点入库后在 `as_of` 前已有出库流水
- **THEN** 窗口右界截断为该出库时间，`window_source=derived` 且回显 `anchor_outbound_at`

#### Scenario: Invalid manual window rejected

- **WHEN** 人工窗口起止倒置、只给一端或结束晚于 `as_of`
- **THEN** 系统返回 422 `invalid_window`，不执行收敛

### Requirement: Core tables remain unchanged

本能力 SHALL 只新增 `parcels`、`parcel_records` 两张表（外键只存在于两者之间）；四张核心表的结构变更新增列与约束由 `database-schema` 能力的迁移 `006`/`007`/`008` 统一规定，本能力的任何迁移 SHALL NOT 给核心表新增指向包裹表的外键或触发器。

#### Scenario: Schema applies without parcel foreign keys on core tables

- **WHEN** 在空数据库上依次应用迁移 `001`、`002`、`003`、`004`、`005`、`006`、`007`、`008`
- **THEN** 核心四表上不存在指向包裹表的外键，包裹两表的外键只存在于彼此之间

#### Scenario: Schema applies without core changes

- **WHEN** 在空数据库上依次应用迁移 `001`、`002`、`003`
- **THEN** 核心四表列集合与约束不变，核心表上不存在指向包裹表的外键

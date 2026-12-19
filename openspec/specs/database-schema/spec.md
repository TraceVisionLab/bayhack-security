# database-schema Specification

## Purpose

数据库结构能力：定义四表持久化结构及其不变量、前端派生字段的计算口径与保密边界、前端读路径索引，以及辅助表延期的启用条件，为边缘写入与后续前端只读接口提供唯一的数据库依据。

## Requirements

### Requirement: Core tables remain unchanged

系统 SHALL 保持 `person_profiles`、`recordings`、`events`、`action_details` 四表的字段、类型、可空性与约束与迁移 `001_init.sql` 完全一致；本 change 的迁移不得修改任何既有列。

#### Scenario: Index-only migration preserves schema

- **WHEN** 在已应用 `001` 的数据库上应用迁移 `002`
- **THEN** 四表字段与既有数据不变，仅新增索引

### Requirement: Derived fields are computed, not stored

前端读取面所需的时长、偏移、帧序号与帧时间、在场、计数及最近事件等字段 SHALL 由查询层从持久化列计算得出，不得为此新增列或中间表。

#### Scenario: Missing time yields null duration

- **WHEN** 事件的 `started_at` 或 `ended_at` 为 null
- **THEN** 其 `duration_ms` 为 null，不使用默认值填充

#### Scenario: Unparseable frame timestamp yields null

- **WHEN** 关键帧 `image_path` 的时间戳段无法按 `YYYYMMDDTHHmmssfffZ` 解析
- **THEN** 该帧的 `captured_at` 与 `frame_offset_seconds` 为 null，仅显示帧序

### Requirement: Shelf fields come from action details

事件的 `shelf_id` 与 `levels` SHALL 经同事件的 `action_details` 行关联取得；`in`、`out` 事件没有关联行时二者为 null。

#### Scenario: Interaction event carries shelf fields

- **WHEN** 查询一条 `interaction` 事件
- **THEN** 其 `shelf_id`、`levels` 等于该事件动作详情行的取值

#### Scenario: Enter event has no shelf fields

- **WHEN** 查询一条 `in` 事件
- **THEN** 其 `shelf_id` 与 `levels` 均为 null

### Requirement: Presence is derived from latest enter or leave

人物的在场状态 SHALL 由其最近一条 `in`/`out` 事件（按 `events.id` 最大）派生：最近为 `in` 时为 `present`，为 `out` 时为 `absent`，不存在 `in`/`out` 时为 `unknown`。

#### Scenario: Only-interaction person is unknown

- **WHEN** 某人物只有 `interaction` 事件、没有 `in`/`out` 事件
- **THEN** 其在场状态为 `unknown`，不推断为在场或离场

### Requirement: Sensitive columns are never returned

系统 SHALL 不向前端返回 `feature`、`cover_path`、`image_path`、`file_path` 的值，只返回可用性布尔与由主键拼装的媒体路径；行存在但存储文件缺失返回 404 `media_missing`，行级资源不存在返回 404 `not_found`。

#### Scenario: Missing file distinguished from missing row

- **WHEN** 录像行存在但私有存储中没有对应文件
- **THEN** 媒体请求返回 404 `media_missing`；录像行不存在时返回 404 `not_found`

### Requirement: Frontend read indexes exist

数据库 SHALL 提供支撑按人、按动作、按摄像头取最新事件，时间窗口内按动作分组计数，以及按货架与层数筛选事件的索引（迁移 `002` 的 5 个索引），且不得借此改变任何字段或约束。

#### Scenario: Read queries use the new indexes

- **WHEN** 以关闭顺序扫描的会话执行按 `human_id`、`action` 或 `camera_id` 取最近事件、窗口分组计数、按 `shelf_id`+`levels` 筛选的查询
- **THEN** 执行计划使用迁移 `002` 新增的对应索引

### Requirement: Auxiliary tables are deferred

本 change 的迁移 SHALL 只包含四张核心表与上述索引；`cameras`、`shelves`、`agent_sessions`、`agent_messages` 不得在本 change 建表，也不得给既有列新增外键。

#### Scenario: Deferred tables are absent after migrations

- **WHEN** 在空数据库上依次应用迁移 `001`、`002`
- **THEN** 用户表恰好为四张核心表，且 `events.camera_id`、`action_details.shelf_id` 无外键

### Requirement: Video playback assumes MP4 H.264

录像播放 SHALL 按 MP4(H.264) 可直连播放假定；数据库不得新增容器或编码列，`file_path` 的扩展名由入库时视频探测结果决定。

#### Scenario: Stored recording carries no format column

- **WHEN** 一段录像经探测通过后落库
- **THEN** `recordings` 行以服务端生成的存储键保存文件，表内不存在容器/编码字段

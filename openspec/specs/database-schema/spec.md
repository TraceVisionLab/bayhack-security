# database-schema Specification

## Purpose

数据库结构能力：定义四表持久化结构及其不变量、前端派生字段的计算口径与保密边界、前端读路径索引，以及辅助表延期的启用条件，为边缘写入与后续前端只读接口提供唯一的数据库依据。

## Requirements

### Requirement: Core tables remain unchanged

系统 SHALL 保持迁移 `001`–`005` 不变；`006_person_templates.sql` SHALL 新建 `person_templates` 并删除 `person_profiles.feature` 旧列（前置条件：部署方已备份并清空模拟数据，不回填旧单特征）；`007_edge_dual_media.sql` SHALL 只新增双媒体路径与事件级货架列并放宽两处层数检查。任何迁移不得改写既有列的类型或约束语义（006 删除旧列除外）。

#### Scenario: Fresh database reaches the new schema

- **WHEN** 在空数据库上依次应用迁移 `001`–`005`、`006`、`007`
- **THEN** `person_profiles` 无 `feature` 列，`person_templates`、`recordings.annotated_file_path` 与 `events` 货架列存在，`005` 的视频分析表不受影响

#### Scenario: Index-only migration preserves schema

- **WHEN** 在已应用 `001` 的数据库上应用迁移 `002`
- **THEN** `001` 定义的四表字段与既有数据不变，仅新增索引

#### Scenario: Upgrade after 005 preserves analysis rows

- **WHEN** 已应用 `005` 且含视频分析行的数据库升级到 `006`、`007`
- **THEN** 分析行逐值不变，仅新增模板表与双媒体列

### Requirement: Derived fields are computed, not stored

前端读取面所需的时长、偏移、帧序号、帧时间、在场、计数及最近事件等字段 SHALL 由查询层计算得出，不得为此新增列；例外是 `action_details.captured_at` 作为边缘声明的帧时间事实落库（迁移 `007` 新增，可空），新写入行必须填写该列，历史行为空时查询层按既有文件名时间戳段兜底解析，两者都不可得时为 null。

#### Scenario: Missing time yields null duration

- **WHEN** 事件的 `started_at` 或 `ended_at` 为 null
- **THEN** 其 `duration_ms` 为 null，不使用默认值填充

#### Scenario: Stored frame time wins over filename parsing

- **WHEN** 关键帧行 `captured_at` 非空
- **THEN** 读取面使用该值，不再从存储键文件名解析时间

#### Scenario: Legacy frame falls back to filename

- **WHEN** 关键帧行 `captured_at` 为空但存储键时间戳段可解析
- **THEN** 查询层按文件名兜底得出帧时间；不可解析时为 null

#### Scenario: Unparseable frame timestamp yields null

- **WHEN** 历史关键帧行的 `captured_at` 为空且其存储键时间戳段无法按 `YYYYMMDDTHHmmssfffZ` 解析
- **THEN** 该帧的 `captured_at` 与 `frame_offset_seconds` 为 null，仅显示帧序

### Requirement: Shelf fields come from action details

事件的 `shelf_id` 与 `levels` SHALL 以 `events` 事件级列为权威来源；`in`、`out` 事件两列恒为 null；`interaction` 事件在零帧时也保留事件级货架层（`shelf_id` 可为 null，`levels` 为 -1 或 1–20）。存量历史行的事件级列为空时，读取面回退到同事件 `action_details` 中 `id` 最小一行的货架层，双写期间新行同时写两处且必须一致。

#### Scenario: Interaction event carries shelf fields

- **WHEN** 查询一条 interaction 事件（事件级货架 E3 第 3 层）
- **THEN** 其 `shelf_id`、`levels` 等于事件级列的取值（与各行的双写明细一致）

#### Scenario: Zero-frame interaction carries shelf fields

- **WHEN** 查询一条零关键帧的 interaction 事件且事件级 `shelf_id=E3，levels=3`
- **THEN** 事件的 `shelf_id`、`levels` 分别为该值，不依赖动作详情行

#### Scenario: Enter event has no shelf fields

- **WHEN** 查询一条 `in` 事件
- **THEN** 其 `shelf_id` 与 `levels` 均为 null

#### Scenario: Legacy event falls back to first detail row

- **WHEN** 历史 interaction 事件的事件级列为空但其首行动作详情含货架层
- **THEN** 读取面回退显示该行货架层

### Requirement: Presence is derived from latest enter or leave

人物的在场状态 SHALL 由其最近一条 `in`/`out` 事件（按 `events.id` 最大）派生：最近为 `in` 时为 `present`，为 `out` 时为 `absent`，不存在 `in`/`out` 时为 `unknown`。

#### Scenario: Only-interaction person is unknown

- **WHEN** 某人物只有 `interaction` 事件、没有 `in`/`out` 事件
- **THEN** 其在场状态为 `unknown`，不推断为在场或离场

### Requirement: Sensitive columns are never returned

系统 SHALL 不向前端返回 `feature`（含模板向量）、`cover_path`、`image_path`、`annotated_image_path`、`file_path`、`annotated_file_path` 的值，只返回可用性布尔与由主键拼装、不带存储目录的媒体路径（标注版以 `variant` 查询参数区分）；行存在但存储文件缺失返回 404 `media_missing`，行级资源不存在返回 404 `not_found`。

#### Scenario: Missing file distinguished from missing row

- **WHEN** 录像行存在但私有存储中没有对应文件
- **THEN** 媒体请求返回 404 `media_missing`；录像行不存在时返回 404 `not_found`

#### Scenario: Annotated key never returned

- **WHEN** 调用方读取事件详情或请求双版本媒体
- **THEN** 响应中只出现可用性布尔与 `/api/v1` 媒体路径，不出现任何存储键与目录

### Requirement: Frontend read indexes exist

数据库 SHALL 提供支撑按人、按动作、按摄像头取最新事件，时间窗口内按动作分组计数，以及按货架与层数筛选事件的索引（迁移 `002` 的 5 个索引与 `007` 新增的 `events(shelf_id, levels, started_at)` 索引），且不得借此改变任何既有字段或约束。

#### Scenario: Read queries use the new indexes

- **WHEN** 以关闭顺序扫描的会话执行按 `human_id`、`action` 或 `camera_id` 取最近事件、窗口分组计数、按 `shelf_id`+`levels` 筛选的查询
- **THEN** 执行计划使用迁移 `002` 与 `007` 新增的对应索引

### Requirement: Auxiliary tables are deferred

迁移 `001`、`002` SHALL 只包含四张核心表与前端读索引；迁移 `004` SHALL 只新增 `agent_sessions`、`agent_messages` 两张 Agent 会话表（外键仅存在于两者之间），`cameras`、`shelves` 仍不得建表；任何迁移不得给四张核心表新增列、外键或触发器，`events.camera_id` 与 `action_details.shelf_id` 保持纯文本、无外键。

#### Scenario: Deferred tables are absent after migrations

- **WHEN** 在空数据库上依次应用迁移 `001`、`002`
- **THEN** 用户表恰好为四张核心表，且 `events.camera_id`、`action_details.shelf_id` 无外键

#### Scenario: Agent tables added without touching core tables

- **WHEN** 在空数据库上依次应用迁移 `001`、`002`、`004`
- **THEN** 用户表为四张核心表加 `agent_sessions`、`agent_messages`；核心四表的字段、类型与约束与迁移 `001` 完全一致，且 `agent_messages` 不外键引用任何核心表

### Requirement: Video playback assumes MP4 H.264

经边缘上报落库的录像 SHALL 只接受探测结果为 MP4 的视频（原始版与标注版同）；数据库不得新增容器或编码列，`file_path`/`annotated_file_path` 的扩展名由入库时视频探测结果决定且必为 `.mp4`。

#### Scenario: Stored recording carries no format column

- **WHEN** 一段录像经探测通过后落库
- **THEN** `recordings` 行以服务端生成的双版本存储键保存文件，表内不存在容器/编码字段

### Requirement: Person templates are append-only slots

`person_templates` SHALL 以 `(profile_id, slot)` 为唯一键，`slot` 只接受 1–5，`feature` 恒为 `vector(512)`，`captured_at` 与 `model_version` 必填；模板只追加不更新不删除，同一档案的全部模板在一次建档事务内整批写入或整批回滚。比对查询 SHALL 只读取服务端当前配置 `model_version` 的模板。

#### Scenario: Batch insert is atomic

- **WHEN** 一次建档提交 4 个模板，其中第 3 个不合法
- **THEN** 整单拒绝，人物档案与已写模板均不落库

#### Scenario: Other model templates are invisible to matching

- **WHEN** 库中另有其它 `model_version` 的模板行
- **THEN** 查人只用当前配置版本的模板计算，不跨版本混算余弦

### Requirement: 事件分析独立持久化

迁移 `005_video_analyses.sql` SHALL 仅新增 `video_analyses` 表及其索引，按 `event_id` 唯一关联已存在的 `events.id`，随事件删除清理对应分析。保留原有表的数据、列、约束和索引，核心表不增加反向引用，不为历史事件生成任务。（迁移 `006`/`007` 经 `edge-multitemplate-dual-media` 另行调整核心表列，不在本要求范围内；本要求所述存量升级以 `005` 落地时点为准。）

#### Scenario: 存量升级
- **WHEN** 含事件、包裹与会话的数据库从迁移 004 升级到 005
- **THEN** 新表初始为空，原有数据和结构不变，可按待领取时间及过期租约查找任务

#### Scenario: 拒绝重复或悬空记录
- **WHEN** 同一事件尝试写入第二条分析，或写入不存在的事件 ID
- **THEN** 数据库拒绝该写入，已有结果不变

### Requirement: 分析状态与结果相符

分析记录 SHALL 区分 `pending`、`running`、`completed` 和 `failed`，持久化任务类型、尝试次数、调度时间、执行租约、模型及提示词版本、处理时间、结果与受控错误。尝试次数不得为负，仅运行中持有租约，仅终态有完成时间，仅成功有描述与适用的复核结果，仅失败有终态错误码。

#### Scenario: 结果约束
- **WHEN** 写入缺描述的成功记录、缺错误码的失败记录或缺租约的运行记录
- **THEN** 数据库拒绝该写入，不暴露不完整结果

#### Scenario: 描述与复核分离
- **WHEN** 分别保存成功的描述任务和交互复核任务
- **THEN** 两者均保存非空描述，仅交互任务保存复核对象，结论限于 `consistent`、`inconsistent`、`inconclusive`，可见层号只能为 1–20 的整数

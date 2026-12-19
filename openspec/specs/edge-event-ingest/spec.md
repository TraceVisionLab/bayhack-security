# edge-event-ingest Specification

## Purpose

边缘事件上报入口：接收边缘设备上传的一段录像与一个事件（含 interaction 时的货架、层数与 5 张关键帧图片），校验后在单事务内成对落库，为后续读取与分析提供唯一的事实来源。

## Requirements

### Requirement: Upload recording and event without action detail

系统 SHALL 通过 `POST /edge/recordings` 接受 `manifest` 与两组文件附件 `original_files`、`annotated_files`（每组恰好包含清单声明的 1 段同名 MP4 视频）；在动作 `in`/`out` 时不写入动作详情行，并返回 201 与 `{recording_id, event_id, action, action_detail_ids=[]}`。`camera_id` 只做 1–100 字符格式校验，未在台账登记不拒收。启用视频分析时另建一条仅生成描述的任务。

#### Scenario: Enter-zone upload succeeds
- **WHEN** 调用方以 `action=in`、合法清单与两组各 1 段可探测 MP4 上报，且事件时间在录像窗口内
- **THEN** 系统返回 201，录像（原始与标注双路径）与事件成对落库，`action_detail_ids=[]`

#### Scenario: Leave-zone upload succeeds
- **WHEN** 调用方以 `action=out` 上报合法双组视频与事件
- **THEN** 系统返回 201，录像与事件成对落库，且不生成任何动作详情行

#### Scenario: Unconfigured camera accepted
- **WHEN** 调用方以台账之外的 `camera_id` 字符串上报录像
- **THEN** 系统正常落库，不因机位未配置拒绝（仅格式不合法时拒绝）

#### Scenario: 启用分析的出入事件
- **WHEN** 启用分析后成功提交一段出入录像
- **THEN** 同一事件有且仅有一条描述任务，无交互复核任务，原响应字段不变

### Requirement: Upload interaction with action detail

系统 SHALL 仅在 `action=interaction` 时接受并要求 `action_detail` 对象，包含可空的 `shelf_id`、`levels`（`-1` 或 1–20）、必填枚举数组 `review_reasons` 与 `images`（0–5 项，按实际采样帧数）；校验通过后按 `captured_at` 顺序写入对应行数的动作详情并返回其 ID 列表，零帧时不写行但事件仍落事件级货架层与 `review_reasons`。

#### Scenario: Interaction upload succeeds

- **WHEN** 调用方以 `action=interaction`、合法货架与层数、5 张时间递增的关键帧（原始与标注双组同名）及双组视频上报
- **THEN** 系统返回 201，录像、事件成对落库，另有 5 行动作详情，各行双版图片路径与 `captured_at` 齐全

#### Scenario: Interaction with two frames succeeds

- **WHEN** 调用方以合法货架层与 2 张时间递增关键帧（两组同名配对）上报
- **THEN** 系统返回 201 与 2 个 `action_detail_ids`，事件级货架层与明细行一致

#### Scenario: Zero-frame interaction succeeds

- **WHEN** 调用方以 `images=[]`、`shelf_id=null`、`levels=-1` 且 `review_reasons` 含对应原因的交互清单上报
- **THEN** 系统返回 201、`action_detail_ids=[]`，事件行保存事件级货架层与复核原因

#### Scenario: Interaction without action detail rejected

- **WHEN** 调用方以 `action=interaction` 上报但缺失 `action_detail`
- **THEN** 系统返回 422 `action_detail_image_count_invalid`，且不写入任何行

### Requirement: Reject action detail for non-interaction actions

系统 SHALL 在 `action` 为 `in` 或 `out` 且请求带有 `action_detail` 时返回 422 `unexpected_field_for_action`，不写入任何行。

#### Scenario: Enter-zone with shelf detail rejected

- **WHEN** 调用方以 `action=in` 并携带 `shelf_id`/`levels`/图片的 `action_detail`
- **THEN** 系统返回 422 `unexpected_field_for_action`

### Requirement: Validate upload times and frame order

系统 SHALL 要求录像结束时间晚于开始时间、事件起止不倒置且落在录像窗口内、关键帧拍摄时间落在录像窗口内并按数组顺序严格递增；关键帧时间允许落在事件窗口之外（动作前后预留帧），违反时分别返回 422 `invalid_time_range` 或 422 `frame_order_invalid`。

#### Scenario: Frame before event window allowed

- **WHEN** 某关键帧 `captured_at` 早于事件开始但不早于录像开始
- **THEN** 系统接受该帧，不因帧在事件窗外拒绝

#### Scenario: Event outside recording window rejected

- **WHEN** 事件结束时间晚于录像结束时间
- **THEN** 系统返回 422 `invalid_time_range`，整包不落库

#### Scenario: Non-increasing frame times rejected

- **WHEN** 关键帧中有相邻两帧拍摄时间不严格递增
- **THEN** 系统返回 422 `frame_order_invalid`，整包不落库

### Requirement: Require enrolled person for events

系统 SHALL 在 `event.human_id` 非空时要求该人物已建档，未建档返回 422 `person_not_enrolled`；`human_id` 为 `null` 表示未识别到人物，允许上报。系统不得自动建档。

#### Scenario: Unknown person rejected

- **WHEN** 调用方上报的 `human_id` 不在人物档案表中
- **THEN** 系统返回 422 `person_not_enrolled`，整包不落库

#### Scenario: Unidentified person allowed

- **WHEN** 调用方上报事件且 `human_id=null`
- **THEN** 系统正常落库，事件与录像的 `human_id` 均为 `null`

### Requirement: Validate files against manifest

系统 SHALL 分别按组要求 `original_files` 与 `annotated_files` 中的文件名（安全 basename）集合与清单声明完全一一对应（合组内重名返回 422 `invalid_filename`，缺件或多件返回 422 `file_set_mismatch`）；跨组同名是配对必需条件，缺失任一组对应文件整包拒绝。视频文件名 SHALL 匹配 `{首帧时间}_{末帧时间}.mp4` 且两段时间与 `recording.started_at/ended_at` 逐字一致，图片文件名 SHALL 匹配 `{帧时间}.jpg|png` 且时间段与该项 `captured_at` 逐字一致；双视频须可探测且为 MP4、时长与声明时长之差均不超过配置容差（默认 1 秒），双版图片须可解码且同名配对分辨率一致。两组合计受总媒体上限约束，不合格整包拒绝、不残留已写入文件。

#### Scenario: File set mismatch rejected

- **WHEN** 标注组缺少清单声明的一张关键帧
- **THEN** 系统返回 422 `file_set_mismatch`，不落库

#### Scenario: Filename time mismatch rejected

- **WHEN** 视频文件名中的起止时间与清单 `started_at/ended_at` 不一致
- **THEN** 系统返回 422，不区分是文件集问题还是时间问题整包拒绝

#### Scenario: Paired resolution mismatch rejected

- **WHEN** 同名原图与标注图分辨率不同
- **THEN** 系统返回 422 `invalid_media`，且录像、事件、动作详情均无新行

#### Scenario: Duration beyond tolerance rejected

- **WHEN** 任一版本视频探测时长与清单声明时长之差超过配置容差
- **THEN** 系统返回 422 `invalid_media`，整包不落库

#### Scenario: Invalid media rejected atomically

- **WHEN** 任一关键帧图片不可解码或视频不可探测
- **THEN** 系统返回 422 `invalid_media`，且录像、事件、动作详情均无新行，暂存文件已清理

### Requirement: Persist recording and event as a pair

系统 SHALL 在单个事务内写入录像行（原始与标注双路径）、事件行（含事件级货架层与 `review_reasons`）与 N 条动作详情行（双版图片路径、`captured_at`，且每行货架层与事件级一致）；`events.recording_id` 非空唯一指向录像行；任一步失败整包回滚。系统内不得存在无录像的事件，也不得存在无事件的录像（经此接口写入时）。请求清单原文 SHALL 以 `manifest.json` 存入该事件私有目录仅作内部审计，不注册对外下载路由。

#### Scenario: Pairing enforced

- **WHEN** 上报事务中任一写入失败
- **THEN** 录像、事件与动作详情全部回滚，不留半包事实

### Requirement: Review reasons must agree with declared fields

后端 SHALL 强校验 `review_reasons` 与声明字段的一致性：`levels=-1` 时必须包含 `level_unknown`；`images` 少于 5 项时必须包含 `insufficient_frames`；`shelf_id` 为 null 时必须包含 `shelf_unknown` 且 `levels` 必须为 -1；`interaction_uncertain` 可由设备自由声明。不一致返回 422 `validation_error` 并指出字段，不写入任何行。明确正常时 `review_reasons` 为 `[]`。

#### Scenario: Unknown level without reason rejected

- **WHEN** 调用方上报 `levels=-1` 但 `review_reasons` 未包含 `level_unknown`
- **THEN** 系统返回 422 `validation_error`，不落库

#### Scenario: Few frames declared without reason rejected

- **WHEN** 调用方上报 2 张关键帧但 `review_reasons` 未包含 `insufficient_frames`
- **THEN** 系统返回 422 `validation_error`，不落库

#### Scenario: Shelf unknown implies level unknown

- **WHEN** 调用方上报 `shelf_id=null`、`levels=3`
- **THEN** 系统返回 422 `validation_error`，不落库

### Requirement: 随上传创建持久化分析任务

启用视频分析时，系统 SHALL 在上报事件的事务内创建唯一的待处理分析记录，`interaction` 的描述和复核共用一条记录。仅在事务成功提交且本次全部媒体发布成功后允许调用模型。上传不等待推理，任务调度不改变 v0.5 清单、双组媒体限制、成功响应或既有错误契约。

#### Scenario: 交互上报成功
- **WHEN** 上传双版录像、事件级货架/层号与 0–5 张合法图片（不足 5 帧时 `review_reasons` 含 `insufficient_frames`），模型服务暂不可用
- **THEN** 原接口仍返回 201 和与帧数相等的动作详情 ID（零帧时为空列表），任务可在服务恢复后处理，模型故障不回滚事实

#### Scenario: 事务或文件发布失败
- **WHEN** 媒体校验未通过、任务入库失败、事务回滚或部分文件移动失败
- **THEN** 整包按既有错误契约失败，不遗留可执行任务，模型调用次数为零

#### Scenario: 尚未发布全部媒体
- **WHEN** 一段录像仅有部分文件进入最终目录
- **THEN** 任务不能触发模型调用，即使此时有空闲执行者

#### Scenario: 功能关闭
- **WHEN** 未开启视频分析时上传任一合法事件
- **THEN** 仅按原逻辑保存录像、事件及对应动作详情，不建任务，不调用模型，重新开启时不自动补跑这些事件

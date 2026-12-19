# edge-event-ingest Specification

## Purpose

边缘事件上报入口：接收边缘设备上传的一段录像与一个事件（含 interaction 时的货架、层数与 5 张关键帧图片），校验后在单事务内成对落库，为后续读取与分析提供唯一的事实来源。

## Requirements

### Requirement: Upload recording and event without action detail

系统 SHALL 通过 `POST /edge/recordings` 接受 `manifest` 与视频文件，在动作 `in`/`out` 时只写入一条录像与一条事件，并返回 201 与 `recording_id`、`event_id`，`action_detail_ids` 为空。

#### Scenario: Enter-zone upload succeeds

- **WHEN** 调用方以 `action=in`、合法清单与可探测的视频文件上报，且事件时间在录像窗口内
- **THEN** 系统返回 201，录像与事件成对落库，`action_detail_ids=[]`

#### Scenario: Leave-zone upload succeeds

- **WHEN** 调用方以 `action=out` 上报合法录像与事件
- **THEN** 系统返回 201，且不生成任何动作详情行

### Requirement: Upload interaction with action detail

系统 SHALL 仅在 `action=interaction` 时接受并要求 `action_detail` 对象，包含 `shelf_id`、`levels`（1–20）与恰好 5 张图片；校验通过后写入 5 行动作详情并返回其 ID 列表。每行 `image_path` SHALL 按对应帧的拍摄时间戳命名。

#### Scenario: Interaction upload succeeds

- **WHEN** 调用方以 `action=interaction`、合法货架与层数、5 张时间递增的关键帧图片及视频上报
- **THEN** 系统返回 201，录像、事件成对落库，另有 5 行动作详情，`image_path` 文件名由各帧时间戳构成

#### Scenario: Interaction without action detail rejected

- **WHEN** 调用方以 `action=interaction` 上报但缺失 `action_detail` 或图片数不是恰好 5
- **THEN** 系统返回 422 `action_detail_image_count_invalid`，且不写入任何行

### Requirement: Reject action detail for non-interaction actions

系统 SHALL 在 `action` 为 `in` 或 `out` 且请求带有 `action_detail` 时返回 422 `unexpected_field_for_action`，不写入任何行。

#### Scenario: Enter-zone with shelf detail rejected

- **WHEN** 调用方以 `action=in` 并携带 `shelf_id`/`levels`/图片的 `action_detail`
- **THEN** 系统返回 422 `unexpected_field_for_action`

### Requirement: Validate upload times and frame order

系统 SHALL 要求录像结束时间晚于开始时间、事件起止不倒置且落在录像窗口内、五张帧的拍摄时间在录像窗口内并严格递增；违反时分别返回 422 `invalid_time_range` 或 422 `frame_order_invalid`。

#### Scenario: Event outside recording window rejected

- **WHEN** 事件结束时间晚于录像结束时间
- **THEN** 系统返回 422 `invalid_time_range`，整包不落库

#### Scenario: Non-increasing frame times rejected

- **WHEN** 五张帧中有相邻两帧拍摄时间不严格递增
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

系统 SHALL 要求 `files` 中各文件（按安全 basename）与清单声明完全一一对应，真实图片必须可解码且仅限 PNG/JPEG、真实视频必须能探测出时长；不一致或媒体不合格时整包拒绝、不残留已写入文件。

#### Scenario: File set mismatch rejected

- **WHEN** 上传文件集合与清单声明不一致（缺失、多余或重名）
- **THEN** 系统返回 422 `file_set_mismatch`，不落库

#### Scenario: Invalid media rejected atomically

- **WHEN** 任一关键帧图片不可解码或视频不可探测
- **THEN** 系统返回 422 `invalid_media`，且录像、事件、动作详情均无新行，暂存文件已清理

### Requirement: Persist recording and event as a pair

系统 SHALL 在单个事务内写入录像行与事件行，`events.recording_id` 非空唯一指向录像行；任一步失败整包回滚。系统内不得存在无录像的事件，也不得存在无事件的录像（经此接口写入时）。

#### Scenario: Pairing enforced

- **WHEN** 上报事务中任一写入失败
- **THEN** 录像、事件与动作详情全部回滚，不留半包事实

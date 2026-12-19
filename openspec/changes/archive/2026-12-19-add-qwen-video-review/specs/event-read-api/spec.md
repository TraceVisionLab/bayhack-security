# Spec Delta

## MODIFIED Requirements

### Requirement: Get event detail

系统 SHALL 通过 `GET /events/{event_id}` 一次返回 `event`（字段同列表项）、`recording`（`id`、`started_at`、`ended_at`、`human_id`、`action`、`duration_ms`、`media_available`、`media_url`、`annotated_media_available`、`annotated_media_url`、`offset_seconds`）、`frames`、`person` 与可空的 `video_analysis`。标注版可用性按标注存储键非空派生，`annotated_media_url` 为带 `variant=annotated` 的录像媒体路径，不可用时为 null。事件不存在返回 404 `not_found`，`event_id` 不是正整数返回 422 `validation_error`。

#### Scenario: Interaction detail with frames and person
- **WHEN** 调用方查询一条已建档人物的 interaction 事件
- **THEN** 系统返回该事件、其录像、该事件全部关键帧与该人物的封面可用性

#### Scenario: Annotated media fields present
- **WHEN** 调用方查询的事件录像已保存标注版
- **THEN** `recording.annotated_media_available` 为 true 且 `annotated_media_url` 指向标注版媒体；无标注版时分别为 false 与 null

#### Scenario: Unknown event returns not_found
- **WHEN** 调用方查询不存在的事件 id
- **THEN** 系统返回 404 `not_found`

#### Scenario: Non-integer event id rejected
- **WHEN** 调用方以非正整数的 `event_id` 请求详情
- **THEN** 系统返回 422 `validation_error`

#### Scenario: 无分析记录
- **WHEN** 查询历史事件或功能关闭期间上传的事件，且无分析记录
- **THEN** 返回 200 和 `video_analysis=null`，其余字段保持原值

## ADDED Requirements

### Requirement: 只读展示分析状态与可核查结果

存在记录时，`video_analysis` SHALL 包含 `status`、`description`、`interaction_review`、`error_code`、`finished_at`。成功的交互复核对象包含 `verdict`、`checks`、`observed` 和 `evidence`，提供四项判定及理由、观察值和相对录像起点的毫秒区间。仅失败暴露受控错误码。查询不得触发模型、建任务、重试或更新数据，不得暴露存储键、内部配置和服务商原始消息。列表及首页响应保持不变。

#### Scenario: 等待或执行中
- **WHEN** 查询处于 `pending` 或 `running` 的分析
- **THEN** 立即返回当前状态，分析对象其余四个字段为 null，重复查询不增加调用

#### Scenario: 结果与原始层号不同
- **WHEN** 原事件上报第 3 层，已完成的交互分析观察到第 2 层
- **THEN** `event.levels`（事件级权威值）与帧行双写层号仍为 3，`video_analysis.interaction_review.observed.levels` 为 2，层号检查明确说明差异，并附可回放区间

#### Scenario: 仅描述成功
- **WHEN** 查询完成分析的 `in` 或 `out` 事件
- **THEN** 返回 `completed`、非空描述和 UTC 完成时间，`interaction_review` 与 `error_code` 均为 null

#### Scenario: 失败可识别
- **WHEN** 分析已因模型超时重试耗尽而失败
- **THEN** 返回 200，保留原录像及帧信息，分析状态为 `failed`，提供完成时间和 `model_timeout`，描述和复核对象为 null

# Spec Delta

## MODIFIED Requirements

### Requirement: Upload recording and event without action detail

系统 SHALL 通过 `POST /edge/recordings` 接受 `manifest` 与视频文件，在动作 `in`/`out` 时写入一条录像与一条事件，不写动作详情，并返回 201 与 `recording_id`、`event_id`、`action`，`action_detail_ids` 为空。启用视频分析时另建一条仅生成描述的任务。

#### Scenario: Enter-zone upload succeeds
- **WHEN** 调用方以 `action=in`、合法清单与可探测的视频文件上报，且事件时间在录像窗口内
- **THEN** 系统返回 201，录像与事件成对落库，`action_detail_ids=[]`

#### Scenario: Leave-zone upload succeeds
- **WHEN** 调用方以 `action=out` 上报合法录像与事件
- **THEN** 系统返回 201，录像与事件成对落库，且不生成任何动作详情行

#### Scenario: 启用分析的出入事件
- **WHEN** 启用分析后成功提交一段出入录像
- **THEN** 同一事件有且仅有一条描述任务，无交互复核任务，原响应字段不变

## ADDED Requirements

### Requirement: 随上传创建持久化分析任务

启用视频分析时，系统 SHALL 在上报事件的事务内创建唯一的待处理分析记录，`interaction` 的描述和复核共用一条记录。仅在事务成功提交且本次全部媒体发布成功后允许调用模型。上传不等待推理，任务调度不改变清单、媒体限制、成功响应或既有错误契约。

#### Scenario: 交互上报成功
- **WHEN** 上传交互录像、货架、层号与 5 张合法图片，模型服务暂不可用
- **THEN** 原接口仍返回 201 和 5 个动作详情 ID，任务可在服务恢复后处理，模型故障不回滚事实

#### Scenario: 事务或文件发布失败
- **WHEN** 媒体校验未通过、任务入库失败、事务回滚或部分文件移动失败
- **THEN** 整包按既有错误契约失败，不遗留可执行任务，模型调用次数为零

#### Scenario: 尚未发布全部媒体
- **WHEN** 一段录像仅有部分文件进入最终目录
- **THEN** 任务不能触发模型调用，即使此时有空闲执行者

#### Scenario: 功能关闭
- **WHEN** 未开启视频分析时上传任一合法事件
- **THEN** 仅按原逻辑保存录像、事件及对应动作详情，不建任务，不调用模型，重新开启时不自动补跑这些事件

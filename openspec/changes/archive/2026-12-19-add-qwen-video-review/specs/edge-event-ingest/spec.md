# Spec Delta

## MODIFIED Requirements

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

## ADDED Requirements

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

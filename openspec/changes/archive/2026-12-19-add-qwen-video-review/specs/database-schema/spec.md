# Spec Delta

## ADDED Requirements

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

# 货架号整数化

## MODIFIED Requirements

### Requirement: Read-only tools only

Agent SHALL 只能通过三个只读工具访问数据：按 `scope` 筛选查事件列表、按 `event_id` 查事件详情、按 `human_id` 查人物；工具不得写入或修改四张核心表与会话表以外的任何数据，不得返回 `feature`、`cover_path`、`image_path`、`file_path` 的值，`scope` 给定字段在服务端强制生效（与模型给出的筛选条件取交集）。会话和消息请求的 `scope.shelf_id` 与只读工具的货架筛选值在提供时必须为 1–2147483647 的 JSON 整数，`scope.levels` 仍为 1–20 的整数。

#### Scenario: Tool query does not mutate core tables
- **WHEN** 一轮对话调用任意工具完成
- **THEN** 四张核心表的行数与内容在调用前后一致

#### Scenario: Scope constrains tool results
- **WHEN** 请求带 `scope.shelf_id=3` 且模型试图查询其他货架
- **THEN** 工具结果仍只含货架 3 的行，模型须按实际筛选条件表述

#### Scenario: 拒绝字符串货架号
- **WHEN** 请求的 `scope.shelf_id` 为 `"3"`、`"E3"` 或布尔值
- **THEN** 返回 422 并指出错误字段，不写入会话或消息

### Requirement: Citation integrity

服务端 SHALL 仅放行引用本轮工具实际返回行的 citation：事件级引用含 `event_id`、`recording_id`、`human_id`、`action`、`started_at`、`shelf_id`、`levels`，关键帧级另含 `action_detail_id`、`frame_index`、`captured_at`；不属于本轮结果集的引用被丢弃且不计入 `citation_count`。流式回复、持久化引用与历史消息中有值的货架号和层号均为 JSON 整数，缺失时为 null。查不到数据时回答须如实说明并报明实际筛选条件。

#### Scenario: Fabricated citation dropped
- **WHEN** 模型输出引用中包含本轮工具未返回的 `event_id`
- **THEN** 该 citation 不发送给客户端、不落库、也不计入 `citation_count`

#### Scenario: Empty result stated honestly
- **WHEN** 工具按条件查不到任何事件
- **THEN** 回答文本说明未查到数据及实际使用的筛选条件，不出现任何 citation

#### Scenario: 流式与历史证据保持一致
- **WHEN** 对话页按货架 3 的第 2 层发起查询并收到对应事件引用，随后重新打开会话
- **THEN** 两次引用中的货架号和层号分别为整数 3 和 2，仍可打开对应事件证据

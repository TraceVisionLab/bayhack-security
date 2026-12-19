# 追溯助手数据渲染与加载体验

## ADDED Requirements

### Requirement: 核查进度按后端真实工具调用渲染
追溯页 SHALL 使用 `run.progress` 渲染核查步骤（工具名对应中文标签、状态对应图标），并在 `startRun` 返回 `status: "running"` 时轮询 `getRun` 直到终态；后端未返回 `progress` 时 SHALL 回退到本地逐步动画。

#### Scenario: 运行中返回进度
- **WHEN** `startRun` 或 `getRun` 返回 `status: "running"` 且 `progress` 含若干工具调用
- **THEN** 页面显示进度条（已完成工具数 / 工具总数）、各步骤状态与计时，并继续轮询

#### Scenario: 轮询到终态
- **WHEN** 轮询返回 `completed`、`stopped` 或 `failed`
- **THEN** 轮询停止，计时停止，页面按终态渲染结果或错误

#### Scenario: 后端未返回进度
- **WHEN** 运行中的 `run` 不含 `progress`
- **THEN** 页面显示本地逐步动画，不出现空白步骤区

#### Scenario: 轮询中断
- **WHEN** 用户点击停止或离开页面
- **THEN** 轮询请求被中止，不再产生后续状态更新

### Requirement: 结果分阶段呈现
追溯页 SHALL 分阶段呈现结论：摘要逐字出现、统计数字滚动到位、事件卡错峰入场、关键帧由占位淡入；`prefers-reduced-motion` 下 SHALL 直接呈现终态。

#### Scenario: 结论入场
- **WHEN** 运行进入 `completed`
- **THEN** 摘要逐字出现，随后统计数字滚动到位，事件卡按顺序错峰入场，底部引用说明最后淡入

#### Scenario: 减少动效
- **WHEN** 系统开启 `prefers-reduced-motion: reduce`
- **THEN** 摘要、统计数字、卡片与关键帧直接以终态显示，不播放过渡

### Requirement: 各阶段加载态
追溯页 SHALL 为首屏数据、计划生成、事件卡摘要、关键帧、历史会话与进行中的按钮提供加载态，且不因加载态改变既有数据口径。

#### Scenario: 首屏未就绪
- **WHEN** 站点数据尚未返回
- **THEN** 欢迎区显示标题与示例问题的骨架，不显示空白区域

#### Scenario: 事件卡摘要加载中
- **WHEN** 事件卡对应的 `getEvent` 尚未返回
- **THEN** 卡片显示摘要骨架；返回后显示摘要；失败时卡片仍按 payload 渲染

#### Scenario: 关键帧占位
- **WHEN** 关键帧缩略图开始渲染
- **THEN** 先显示占位再淡入；关键帧媒体缺失时仍显示既有的缺失提示

### Requirement: 失败、停止与重试
追溯页 SHALL 区分完成、停止与失败三种终态：失败时显示错误信息与「重试」，停止时显示 `run_status` 卡且不再显示「核查完成」。

#### Scenario: 运行失败
- **WHEN** `startRun`、`getRun` 失败或 `run.error` 非空
- **THEN** 页面显示 `errorMessage` 文案与「重试」按钮，重试使用同一计划重新发起运行

#### Scenario: 用户停止
- **WHEN** 用户在运行中点击停止并成功
- **THEN** 页面显示已停止状态与已有卡片，不显示「核查完成」

### Requirement: 不改动接口与数据口径
本变更 SHALL NOT 修改 `api/client.ts`、`api/types.ts` 与后端接口约定；mock 仅在既有 `Run` 形状内补充 `status` 与 `progress`。

#### Scenario: mock 模拟运行过程
- **WHEN** mock 模式下确认计划
- **THEN** `mockStartRun` 返回运行中状态与部分 `progress`，`mockGetRun` 逐步推进至 `completed`，字段不超出 `Run` 类型定义

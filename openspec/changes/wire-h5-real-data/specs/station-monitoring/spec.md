# Spec Delta

## Purpose

单驿站双机位的 H5 监控展示能力：前端默认从后端只读接口加载真实业务数据，按动作归类到门口与货架两个固定机位，双路预览循环播放批准的素材片段，事件详情只展示该事件关联的录像、关键帧与人物证据。

## ADDED Requirements

### Requirement: Default to real backend data

H5 SHALL 默认从后端只读接口加载业务数据，且任何区域在请求失败或无数据时 SHALL 显示明确的错误或空状态，不得静默回退到内置样例数据。后端未提供的资源（设备分组、设备在线状态、告警、人工审核记录）SHALL NOT 被编造展示，相关入口应隐藏或显示空状态。

#### Scenario: Default load uses backend

- **WHEN** 用户首次打开 H5（无任何本地模式配置）
- **THEN** 首页汇总、事件与人物数据来自后端接口响应

#### Scenario: Backend failure is explicit

- **WHEN** 后端不可达或接口返回错误
- **THEN** 对应区域显示错误提示与重试入口，其余区域（预览、本地登录态）仍可使用，页面不出现样例数据

### Requirement: Fixed two-camera role mapping

H5 SHALL 固定展示门口与货架两个机位。事件按动作归类：`in`/`out` 归门口，`interaction` 归货架；同一事件保留其原始 `camera_id`，并在事件详情中展示该编号。任何 `camera_id` 的事件都按动作进入对应机位，SHALL NOT 因此新增第三个机位或丢弃事件。

#### Scenario: Cross-camera events classified by action

- **WHEN** 某条 `interaction` 事件的 `camera_id` 不是货架机位的常用编号
- **THEN** 该事件出现在货架机位的事件列表中，详情展示其原始 `camera_id`

#### Scenario: Empty camera still shown

- **WHEN** 某个机位今日没有事件
- **THEN** 该机位卡片仍展示并显示零计数与空状态提示

### Requirement: Home summary window

首页计数 SHALL 使用后端汇总接口，时间窗口为浏览器本地今日零点至次日零点（转 UTC 传入）。门口计数为窗口内的 `in_count + out_count`，货架计数为 `interaction_count`，总数取后端 `total_count`。最近事件 SHALL 直接使用汇总接口返回的 `recent_events`，不得由分页列表反推。

#### Scenario: Today counts match backend

- **WHEN** 用户在本地时区今日打开首页
- **THEN** 门口与货架计数与汇总接口在同一窗口内按动作分组的计数一致

### Requirement: Event browsing with cursor pagination

事件列表 SHALL 使用后端游标分页并按 `id` 倒序展示，结果不得重复或遗漏。门口筛选 SHALL 合并 `in` 与 `out` 两路游标的事件并保持倒序，其中一路缓存耗尽且仍有下一页时先补齐该路再比较。切换筛选时 SHALL 重置分页状态；已失效的响应 SHALL NOT 覆盖当前筛选结果；单路请求失败时保留已展示结果并允许重试。

#### Scenario: Door filter merges in and out

- **WHEN** 用户在门口筛选中连续加载多页
- **THEN** 各页包含 `in` 与 `out` 事件、按 `id` 倒序排列且无重复

#### Scenario: Filter switch discards stale response

- **WHEN** 用户在请求未返回时切换筛选
- **THEN** 页面只显示当前筛选的结果

### Requirement: Event evidence playback

事件详情 SHALL 只展示该事件关联的录像、关键帧、人物封面与视频分析结果。录像可用时，播放器在元数据就绪后定位到服务端给出的事件偏移（`offset_seconds`）；点击关键帧时定位到该帧偏移（`frame_offset_seconds`）。任一媒体、人物或分析缺失时仅降级对应区域，不得以预览素材替代证据。

#### Scenario: Recording seeks to event offset

- **WHEN** 用户打开一条录像可用的事件详情
- **THEN** 播放器定位到事件在录像中的偏移处开始播放

#### Scenario: Missing media degrades locally

- **WHEN** 录像或封面不可用
- **THEN** 对应区域显示缺失占位，事件文字信息、关键帧与分析结果仍可查看

### Requirement: Dual preview playback

门口与货架预览 SHALL 分别循环播放经批准的对应片段（静音、自动播放、行内播放），正常播放时沿用实时监控 LIVE 样式，不显示回放提示和预览进度条。单路预览加载失败时仅该路显示失败提示，不得阻断事件等真实数据。预览进度 SHALL NOT 驱动孪生时间线，预览视频 SHALL NOT 作为事件证据出现。

#### Scenario: Two previews play independently

- **WHEN** 用户打开首页或机位详情
- **THEN** 门口与货架预览各自循环播放对应片段

#### Scenario: Preview failure isolated

- **WHEN** 某一路预览文件缺失或解码失败
- **THEN** 该路显示失败提示，另一路预览与全部业务数据不受影响

### Requirement: Person profiles from backend

人物列表与详情 SHALL 来自后端人物接口，只展示档案派生字段（最近事件、事件计数、封面可用性），SHALL NOT 出现特征向量。封面仅在服务端标记可用时请求；`human_id` 入路径时按 URL 规则编码。

#### Scenario: Profile without cover

- **WHEN** 某人物没有封面
- **THEN** 人物卡片显示占位图且不发出无效的封面请求

### Requirement: Twin uses backend source only

设备详情嵌入的 3D 孪生 SHALL 固定使用后端数据源（`source=api`），并在有选中事件时传入该事件编号。后端无事件或不可达时，孪生 SHALL 显示其空数据/离线状态，SHALL NOT 回退到自带回放轨迹。独立 3D 页面不在本能力约束内。

#### Scenario: Twin deep-links to event

- **WHEN** 用户从某事件进入设备详情页的孪生视图
- **THEN** 孪生以该事件为锚点定位时间线

### Requirement: Local session kept separate from detected persons

本地登录会话（手机号）与后端检测到的人物档案 SHALL 分区展示。“我的”页面不得将任何检测到的人物显示为当前登录用户。

#### Scenario: Profile page分区展示

- **WHEN** 未登录用户打开“我的”
- **THEN** 登录入口与人物档案列表分别展示，互不冒充

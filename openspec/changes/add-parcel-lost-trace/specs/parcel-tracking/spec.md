# Spec Delta

## ADDED Requirements

### Requirement: Lost trace person timeline

系统 SHALL 提供按单号派生丢失追溯人物时间线的只读能力。锚点与窗口口径与丢失收敛一致：`as_of` 前最新的入库流水为锚点，默认窗口为 `[锚点时刻, as_of)`，锚点后最早的出库流水若早于窗口右界则截断右界。窗口内在锚点货架与层数有过交互的事件 SHALL 按 `human_id` 分组：每位已建档人物恰好出现一次，并附其全部命中事件按 `started_at` 升序排列的时间线，每项含事件 id、动作、开始时刻、录像 id、事件在录像内的偏移秒数、机位、层数与关键帧缩略图可用性。

#### Scenario: Person appears once with ordered timeline
- **WHEN** 窗口内在锚点货架层有同一人物的三次交互事件，时间先后为 14:32、15:05、16:20
- **THEN** 人物列表中该人物只出现一次，其时间线恰好含三项并按 14:32、15:05、16:20 升序排列，每项带事件 id、录像 id 与偏移秒数

#### Scenario: Derived window truncated by outbound
- **WHEN** 锚点入库后在 `as_of` 前已有出库流水
- **THEN** 窗口右界截断为该出库时刻，时间线只含出库前的事件，并回显 `anchor_outbound_at`

#### Scenario: Zero-frame interaction is still listed
- **WHEN** 窗口内一条命中事件没有任何关键帧
- **THEN** 该事件仍出现在其人物的时间线中，缩略图可用性为 false

### Requirement: Lost trace unknown events merged

`human_id` 为空的命中事件 SHALL 合并为一个固定的「未识别」条目，仅在存在此类事件时出现，并按 `started_at` 升序携带其全部事件；该条目不得与任何已建档人物合并，也不得拆分为多个条目。

#### Scenario: Unknown events merged into one entry
- **WHEN** 窗口内有两条 `human_id` 为空的命中事件，分别发生在 14:40 与 15:10
- **THEN** 人物列表之后出现恰好一个「未识别」条目，其时间线按 14:40、15:10 升序含两项

#### Scenario: No unknown entry when all identified
- **WHEN** 窗口内所有命中事件都属于已建档人物
- **THEN** 响应中不出现「未识别」条目

### Requirement: Lost trace person icon

每位已建档人物的 icon 图像 SHALL 从该人物窗口内命中事件的关键帧中按 `(human_id, parcel_no)` 确定性伪随机选取一张，同一单号与人物重复查询 SHALL 得到同一张，并标注来源为关键帧；该人物无可用关键帧时回退为人物档案封面并标注来源为封面；两者皆不可用时 icon 为空。未识别条目的 icon SHALL 取其合并事件关键帧中按时间最早的一张可用帧，无则 icon 为空。

#### Scenario: Icon from deterministic keyframe
- **WHEN** 同一人物在同一单号的时间线内有多张可用关键帧，先后执行两次追溯
- **THEN** 两次返回的 icon 指向同一事件关键帧，来源标注为关键帧

#### Scenario: Icon falls back to cover
- **WHEN** 该人物在窗口内的命中事件均无可用关键帧，但其档案封面存在
- **THEN** icon 指向档案封面，来源标注为封面

#### Scenario: Icon empty when no image
- **WHEN** 该人物在窗口内无可用关键帧且档案封面不存在
- **THEN** icon 为空，来源标注为无

### Requirement: Lost trace edge conclusions and read-only

单号未登记时系统 SHALL 返回 404 `parcel_not_registered`；已登记但 `as_of` 前无入库流水时返回 422 `parcel_never_inbound`；锚点货架或层为空时返回 200 且结论为 `location_incomplete`，人物列表与未识别条目均为空。其余结论沿用丢失收敛的取值与优先级。整个追溯查询 SHALL 只读，执行前后包裹两表与四张核心表行数不变，并附不认定责任的说明。

#### Scenario: Unregistered parcel
- **WHEN** 以未登记的单号执行追溯
- **THEN** 返回 404 `parcel_not_registered`，不生成任何人物条目

#### Scenario: Location incomplete
- **WHEN** 锚点入库流水的货架或层为空
- **THEN** 返回 200 且结论为 `location_incomplete`，人物列表与未识别条目为空

#### Scenario: No writes during lost trace
- **WHEN** 调用方执行任意一次追溯查询（含命中与未命中分支）
- **THEN** 包裹两表与四张核心表行数与查询前一致，响应附不证明其取走目标包裹的说明

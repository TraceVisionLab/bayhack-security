# 货架号整数化

## MODIFIED Requirements

### Requirement: 分项比对并保守汇总

系统 SHALL 将独立观察与设备声明按 `action`、`time_window`、`shelf_id`、`levels` 四项比较，逐项给出依据。明确支持为 `consistent`，明确矛盾为 `inconsistent`，不可判断为 `inconclusive`。任一项有可靠反证则总体为 `inconsistent`，全部一致才为 `consistent`，其余为 `inconclusive`。位置只取同一交互目标的可辨正整数货架编号（1–2147483647）和自下而上 1–20 层，未知值为 null。不得用人物 ID 猜测画面目标。声明值以事件级权威列 `shelf_id`/`levels`/`review_reasons` 为准，事件级为空的历史行回退首行动作详情；声明 `shelf_id` 为 null 或 `levels=-1` 时对应项只能为 `inconclusive`，不得以观察值回填声明。

#### Scenario: 四项一致
- **WHEN** 声明为货架 3 第 3 层，画面中唯一人物在声明窗口内接触货架 3 第 3 层物品，标牌和层位均清晰
- **THEN** 四项及总体均为 `consistent`，证据包含录像内区间和可见动作

#### Scenario: 层号与声明矛盾
- **WHEN** 声明为货架 3 第 3 层，视频可数清手接触自下而上第 2 层，编号被遮挡
- **THEN** 层号为 `inconsistent`，观察层号为 2，货架编号为 null 且该项为 `inconclusive`，总体为 `inconsistent`

#### Scenario: 只经过货架
- **WHEN** 设备上报交互，但覆盖完整、无遮挡的画面清楚显示唯一目标仅路过，双手始终远离货架
- **THEN** 动作项及总体为 `inconsistent`，不生成虚构的交互位置或时间

#### Scenario: 动作明显发生在窗口之外
- **WHEN** 时间轴可信，录像中唯一可对应的交互与上报窗口明显分离且超过配置容差
- **THEN** 时间项和总体为 `inconsistent`，保留画面中的实际区间

#### Scenario: 遮挡或多人导致目标不确定
- **WHEN** 多人同时接触不同层位，无法将声明可靠对应到其中一人
- **THEN** 不混合多人的证据，不用声明选择看似匹配的人物，无法归属的项为 `inconclusive`，无可靠反证时总体为 `inconclusive`

#### Scenario: 货架观察结果以整数记录
- **WHEN** 可确认画面中交互目标的货架编号为 3
- **THEN** `observed.shelf_id` 为整数 3，与声明整数 3 一致，`checks.shelf_id` 仍保留分项判定及依据

#### Scenario: 无法确认数字编号
- **WHEN** 画面中只能辨认出没有明确映射的字母数字混合标牌
- **THEN** `observed.shelf_id` 为 null，对应判定为 `inconclusive`，不截取数字猜测编号

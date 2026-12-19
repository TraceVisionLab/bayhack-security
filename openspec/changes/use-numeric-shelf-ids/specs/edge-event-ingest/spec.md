# 货架号整数化

## MODIFIED Requirements

### Requirement: Upload interaction with action detail

系统 SHALL 仅在 `action=interaction` 时接受并要求 `action_detail` 对象，包含`shelf_id`（JSON 整数 1–2147483647 或 null）、`levels`（JSON 整数 `-1` 或 1–20）、必填枚举数组 `review_reasons` 与 `images`（0–5 项，按实际采样帧数）；校验通过后按 `captured_at` 顺序写入对应行数的动作详情并返回其 ID 列表，零帧时不写行但事件仍落事件级货架层与 `review_reasons`。

#### Scenario: Interaction upload succeeds

- **WHEN** 调用方以 `action=interaction`、合法货架与层数、5 张时间递增的关键帧（原始与标注双组同名）及双组视频上报
- **THEN** 系统返回 201，录像、事件成对落库，另有 5 行动作详情，各行双版图片路径与 `captured_at` 齐全

#### Scenario: Interaction with two frames succeeds

- **WHEN** 调用方以合法货架层与 2 张时间递增关键帧（两组同名配对）上报
- **THEN** 系统返回 201 与 2 个 `action_detail_ids`，事件级货架层与明细行一致

#### Scenario: Zero-frame interaction succeeds

- **WHEN** 调用方以 `images=[]`、`shelf_id=null`、`levels=-1` 且 `review_reasons` 含对应原因的交互清单上报
- **THEN** 系统返回 201、`action_detail_ids=[]`，事件行保存事件级货架层与复核原因

#### Scenario: Interaction without action detail rejected

- **WHEN** 调用方以 `action=interaction` 上报但缺失 `action_detail`
- **THEN** 系统返回 422 `action_detail_image_count_invalid`，且不写入任何行

#### Scenario: 货架编号随事件双写

- **WHEN** 合法交互清单上报货架号 3、层号 2 和一组关键帧
- **THEN** 事件与所属各帧的位置均为整数 3 和 2

#### Scenario: 拒绝非法位置

- **WHEN** 清单中的货架号为 `"3"`、`"E3"`、布尔值、小数、零、负数或超过 2147483647
- **THEN** 返回 422 并指出 `action_detail.shelf_id`，该请求不产生事件、媒体或分析任务

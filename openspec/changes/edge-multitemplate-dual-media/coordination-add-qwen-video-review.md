# 与 `add-qwen-video-review` 的协调记录

记录时间：2026-12-19。本变更 `edge-multitemplate-dual-media` 已实施完成；`add-qwen-video-review` 的 OpenSpec 文件未作任何修改，其后续修订/归档前须同步以下已变化口径：

1. **关键帧数量 0–5，非恰好 5**：`action_detail.images` 按实际采样帧数（0–5）上报，零帧交互不生成 `action_details` 行；复核逻辑不得再假设恰好 5 帧，帧数不足经 `review_reasons` 的 `insufficient_frames` 表达。
2. **货架/层数改读事件级权威列**：`events.shelf_id`（可空）、`events.levels`（-1 未知层或 1–20）、`events.review_reasons` 为权威来源；历史行事件级为空时回退首行 `action_details`。明细行货架层为双写镜像。复核结果中的层级校验应以事件级列为准，并处理 `levels=-1` / `shelf_id=null` 的未知状态。
3. **双版本媒体与新存储布局**：上传为 `original_files` + `annotated_files` 双组同名配对；落盘布局为 `events/{event_id}/{original|annotated}/{videos|keyframes}/<basename>`，清单原文存 `events/{event_id}/manifest.json`（仅审计，无下载路由）。读取录像/帧须带 `?variant=annotated` 取标注版，缺省为原始版；文件名与声明时间逐字一致、仅 MP4、双视频时长容差默认 1000ms。

附带说明：本变更已将共享测试辅助迁移到新契约（`Backend/tests/test_api_integration.py` 的 `_manifest`/`_upload`、`Backend/tests/test_video_worker.py` 端到端用例、`Backend/tests/test_video_schema.py` 迁移幂等断言），仅为保持全量测试通过；`add-qwen-video-review` 自身的 proposal/design/specs/tasks 未改动。

后续动作（由 `add-qwen-video-review` 单独修订后执行）：更新其 delta spec 中关于帧数、货架层来源与媒体取用的假设，再继续其 apply/归档；本变更新归档（sync specs）前应先确认该协调已完成，避免主规范与在途 delta 冲突。

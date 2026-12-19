# 边缘设备接口文档

适用于 BayHack Security 后端 v0.5.0。本版**直接替换** v0.4.0 边缘契约：旧载荷（含单 `feature`、`similarity_threshold`、客户端 `human_id` 建档、事件上报 `files` 字段、恰好 5 帧）返回 422 `validation_error`，不再兼容。

设备流程：门口设备先查人（`no_match` 时由调用方决定是否建档）→ 命中沿用返回的 `human_id`；未识别到人物用 `human_id: null` 直接上报事件。角色由 `action` 决定：`in`/`out` 走门口规则，`interaction` 走货架规则。`camera_id` 为后端随机生成的唯一字符串（1–100 字符），后端不校验机位台账，未配置机位不拒收。

## 通用约定

- 时间为 ISO 8601 UTC 且以 `Z` 结尾（毫秒精度）：`2026-12-19T09:00:01.000Z`。
- 特征向量恰好 512 维、有限非零；后端逐行 L2 归一化。行数 1–5，与 `captured_at` 等长对应。
- 本期**不支持 `Idempotency-Key`**：响应丢失时先对账（用事件标识/列表查询确认是否已落库）再决定是否重传，禁止盲重传。`X-Request-ID` 仅作链路追踪。
- 错误体统一 `{code, message, request_id, details?}`，`details` 为 `[{field, reason}]`。

## 1. 人物比对 `POST /api/v1/person-profiles/exists`

请求体上限 1 MiB（超限 413 `payload_too_large`）。未知字段 422。

| 字段 | 必填 | 说明 |
|---|---|---|
| `camera_id` | 是 | 1–100 字符，仅格式校验 |
| `action` | 是 | `in` / `out` / `interaction` |
| `started_at` / `ended_at` | 是 | 观察窗口，`ended_at > started_at` |
| `captured_at` | 是 | 1–5 个时刻，严格递增，必须落在窗口内 |
| `features` | 是 | 1–5 行 × 512 维，与 `captured_at` 等长 |
| `peers` | interaction 必填 | 0–7 条轨迹，每条与 `captured_at` 等长；每行 512 维或 `null`（缺测）。`in`/`out` 不得携带 |
| `thresholds` | 否 | 按动作覆盖判定参数，缺省用服务端配置 |

`thresholds` 字段组（其它动作字段、未知字段、越界值均 422）：

- 门口（`in`/`out`）：`best_score`（默认 0.75）、`no_match_below`（0.60）、`margin`（0.10）、`support_score`（0.70）、`min_support_frames`（3）
- 货架（`interaction`）：`match_score`（0.65）、`margin`（0.08）、`hold_score`（0.55）、`min_bound_observations`（3）、`min_coverage`（0.60）
- 取值域：分数 [-1, 1]、边距 [0, 2]、覆盖 [0, 1]、行数类整数 1–5（拒绝布尔）

响应 200：

```json
{
  "exists": true,
  "human_id": "H123",
  "similarity": 0.81,
  "metric": "cosine",
  "decision": "matched"
}
```

`decision` 取值：`matched`（仅此时 `exists=true` 且给出 `human_id`）、`no_match`、`ambiguous`、`insufficient_support`。门口未命中时 `similarity` 为最佳档案中位分（空库为 `null`）；货架未命中时 `similarity` 恒为 `null`。响应不回显阈值。

货架判定为单请求整段判定（一对一贪心分配、连续 3 次绑定、覆盖率 ≥0.60），不跨请求追踪。门口同机位占用在进程内保留 600 秒（可配）：与未过期窗口重叠超过 100ms 的不同人物会被降级为 `ambiguous`；进程重启清空，要求单进程部署。

## 2. 人物建档 `POST /api/v1/person-profiles`

`multipart/form-data`：`profile`（JSON）+ 可选 `cover`（单张 PNG/JPEG，≤5 MiB）。

`profile` 与查人探针同形，但：`action` 必须为 `in`、`first_seen_at` 必填且落在 `[started_at, ended_at]` 内、不含 `human_id`（未知字段 422）、不含 `peers`/`thresholds`。服务端生成 `human_id`（`H{id}`），同事务写入档案与 1–5 条模板（槽位按数组序，`model_version` 默认 `osnet_x0_5_msmt17`）；任一行不合法整单回滚。何时建档由调用方决定，后端不复查上一次查人结论、不按台账校验 `camera_id`。

响应 201：`{id, human_id, first_seen_at, cover_available}`，不回显特征向量。

## 3. 录像与事件上报 `POST /api/v1/edge/recordings`

`multipart/form-data`：`manifest`（JSON）+ `original_files` + `annotated_files` 两组附件。两组各自恰好包含清单声明的文件集合（1 段视频 + 交互 0–5 张关键帧，同名配对）：组内重名 422 `invalid_filename`，缺件/多件 422 `file_set_mismatch`。旧 `files` 字段按未知字段 422。

文件名与时间强校验（逐字一致）：

- 视频：`^\d{8}T\d{9}Z_\d{8}T\d{9}Z\.mp4$`，两段时间戳分别等于 `recording.started_at/ended_at`，如 `20261219T090000000Z_20261219T090001000Z.mp4`
- 图片：`^\d{8}T\d{9}Z\.(jpg|png)$`，时间戳等于该帧 `captured_at`

仅接受 MP4 容器；双视频须可探测且时长与声明时长之差 ≤1000ms（可配）；同名双版图片须可解码且分辨率一致（否则 422 `invalid_media`）。帧 `captured_at` 只须落在**录像**窗口内（可落在事件窗口外），严格递增。

`action_detail`（仅 `interaction` 必填，含零帧）：

| 字段 | 说明 |
|---|---|
| `shelf_id` | 可空 JSON 整数（1–2147483647），不接受字符串；为 `null` 时 `levels` 必须为 -1 且原因含 `shelf_unknown` |
| `levels` | -1（未知层）或 1–20 |
| `review_reasons` | 必填枚举数组：`level_unknown` / `shelf_unknown` / `interaction_uncertain` / `insufficient_frames` |
| `images` | 0–5 项 `[{file_name, captured_at}]` |

交叉校验（不一致 422 `validation_error`）：`levels=-1` ⇒ 含 `level_unknown`；帧数 <5 ⇒ 含 `insufficient_frames`；`shelf_id=null` ⇒ 含 `shelf_unknown` 且 `levels=-1`；`interaction_uncertain` 可自由声明；正常时 `review_reasons=[]`。

`event.human_id` 键必须出现：非空必须已建档（否则 422 `person_not_enrolled`），`null` 表示未识别人物。服务端将双版媒体与每帧存入事件私有目录（`events/{event_id}/{original|annotated}/{videos|keyframes}/`）并留存清单原文 `manifest.json`（仅内部审计，无下载路由）。

响应 201：`{recording_id, event_id, action, action_detail_ids}`。重复上报会产生新行（本期无幂等），重传前先对账。

## 4. 媒体读取

- 录像：`GET /api/v1/recordings/{id}/media`，关键帧：`GET /api/v1/events/{eid}/action-details/{did}/media`，均支持可选 `?variant=original|annotated`（缺省 original，无参 URL 与旧链接一致；非法值 422；标注版缺失 404 `media_missing`，不回退原始版）。
- 事件列表/详情的货架层以事件级列为准并含 `review_reasons`；`levels` 筛选接受 -1（未知层）。

## 5. 通用错误码

| code | HTTP | 含义 |
|---|---|---|
| `validation_error` | 422 | 字段/阈值/交叉校验失败（含旧载荷） |
| `invalid_vector` | 422 | 向量长度、有限性或全零不合法 |
| `invalid_filename` | 422 | 组内重名或文件名不安全 |
| `file_set_mismatch` | 422 | 分组文件集与清单不一致 |
| `invalid_media` | 422 | 视频不可探测/非 MP4/时长超差、图片不可解码/分辨率不一致 |
| `invalid_time_range` / `frame_order_invalid` | 422 | 时间窗口或帧序不合法 |
| `person_not_enrolled` | 422 | 非空 `human_id` 未建档 |
| `payload_too_large` | 413 | 超过体积上限 |
| `unsupported_media_type` | 415 | 图片格式不在 PNG/JPEG |
| `dependency_unavailable` | 503 | 数据库/存储故障，不得当作判定结果 |
| `media_missing` | 404 | 媒体行存在但文件缺失（标注版缺失不回退原始版） |
| `not_found` | 404 | 媒体行不存在 |
| `validation_error`（理由 `invalid_variant`） | 422 | 媒体 `variant` 非 `original`/`annotated` |

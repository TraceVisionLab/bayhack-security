# 接口文档 v0.5

> 状态：v0.5 已实现。依据：`bayhack_table.xlsx`、`DATABASE_DESIGN.md` 与联调变更单。
> 配套文档：`DATABASE_DESIGN.md`（表设计）、`openapi.yaml`（机器可读契约）。三者冲突时先修正文档再实现。
> 本版仅提供 3 个接口：人物建档、人物存在性判断、事件上报。


> **v0.5 修订（`edge-multitemplate-dual-media`，直接替换 v0.4 契约）**：人物探针改为 1–5 行多模板（`features`+`captured_at`+可选 `thresholds`），响应增加 `decision`；建档由服务端发号 `H{id}`，客户端不再提交 `human_id`；事件上报改为 `original_files`+`annotated_files` 双组，`action_detail` 支持 0–5 帧、`shelf_id` 可空、`levels=-1`、必填 `review_reasons` 并交叉校验；旧载荷（单 `feature`/`similarity_threshold`/`files`/恰好5帧）一律 422。本期不支持 `Idempotency-Key`（响应丢失先对账禁止盲重传）；同机位占用为进程内状态（默认 600s），要求单进程部署。媒体端点支持 `?variant=original|annotated`。边缘逐字段口径见 `docs/EDGE_API.md`。

## 1. 接口清单

| 接口 | 调用方 | 用途 |
| --- | --- | --- |
| `POST /person-profiles` | 边缘设备 | 人物建档：1–5 条 512 维特征模板与可选代表截图，服务端发 `human_id` |
| `POST /person-profiles/exists` | 边缘设备 | 提交 1–5 行探针特征与观察窗口，后端按动作规则多模板比对并返回 `decision` |
| `POST /edge/recordings` | 边缘设备 | 上报一段录像（原始版+标注版）、一个事件；仅 `interaction` 同时上报动作详情（货架、层数、复核原因、0–5 帧关键帧双版） |

> 视频分析由后端按部署配置触发。上报清单和 201 字段不变，201 表示媒体与事件发布成功，分析结果异步写入。任务按事件唯一，上传重传仍可能创建新事件。详情与状态见 [视频分析](VIDEO_ANALYSIS.md)。

## 2. 通用约定

| 项 | 约定 |
| --- | --- |
| 前缀 | `/api/v1` |
| 数据格式 | JSON 接口用 `application/json; charset=utf-8`；上传接口用 `multipart/form-data` |
| 时间 | ISO 8601 UTC，必须以 `Z` 结尾，小数秒最多 3 位。响应固定输出毫秒，如 `2026-12-18T09:10:00.000Z`。其他写法返回 422 |
| `human_id` | 建档时由服务端生成（`H{id}`），上报事件时可为 `null`（未识别）；1–100 字符、无控制字符 |
| `camera_id` | 文本编号，1–100 字符、无控制字符；无主表，仅校验格式 |
| `shelf_id` | JSON 整数 1–2147483647。事件查询参数使用 ASCII 十进制数字，非法值返回 422 |
| 层数 | 整数 1–20，自下而上；`-1` 表示层数未知。事件级 `shelf_id`/`levels`/`review_reasons` 为权威值，动作详情内同步双写 |
| 未知 | 用 `null`，不用默认值 |
| 请求关联 | 请求头 `X-Request-ID` 可选，缺省由服务端生成；响应头与错误体回传同一值 |
| 鉴权 | MVP 不鉴权，全部接口经统一准入校验点直通。存在性判断会返回命中的 `human_id`，未启用鉴权时只允许部署在受信网络，禁止暴露到公网 |

通用校验：请求体出现未声明字段返回 422；字符串不 trim、不改大小写；布尔值不算整数，浮点数不算整数。

限额（可配置，联调后冻结）：

| 配置 | 默认 | 超限 |
| --- | --- | --- |
| JSON 请求体（建档 `profile`、存在性判断请求，独立限额，`MAX_REID_JSON_BYTES`） | 1 MiB | 413 `payload_too_large` |
| 代表截图 | 5 MiB | 413 `payload_too_large` |
| 上报清单 `manifest` | 2 MiB | 413 `payload_too_large` |
| 上报媒体合计（`original_files` 与 `annotated_files` 各组分别计，`MAX_MEDIA_TOTAL_BYTES`） | 64 MiB | 413 `payload_too_large` |

媒体校验（先校验后落盘，失败不留文件）：

| 对象 | 校验 | 失败 |
| --- | --- | --- |
| 代表截图、关键帧图片 | 真实解码成功；只允许 PNG、JPEG（以解码结果为准，不信客户端类型与扩展名）；宽高大于 0 | 解码失败 422 `invalid_media`；格式不在白名单 415 `unsupported_media_type` |
| 视频 | 仅 MP4；`ffprobe` 可读出时长，与声明时长之差 ≤`RECORDING_DURATION_TOLERANCE_MS`（默认 1000ms）；原始版与标注版均校验 | 不可探测、非 MP4 或超差 422 `invalid_media` |
| 文件名 | 安全 basename：无 `/`、`\`、`..`、控制字符，≤255 字符；同组不重名；视频 `^\d{8}T\d{9}Z_\d{8}T\d{9}Z\.mp4$`、图片 `^\d{8}T\d{9}Z\.(jpg|png)$`，时间戳须等于清单声明时间 | 不安全或重名 422 `invalid_filename`；时间不一致 422 `validation_error`（`filename_time_mismatch`） |

错误响应：

```json
{
  "code": "validation_error",
  "message": "thresholds.best_score 必须在 -1 到 1 之间",
  "request_id": "7f9c2b1e-0a54-4c1e-9d2e-3f1b6a1c0001",
  "details": [{"field": "thresholds.best_score", "reason": "out_of_range"}]
}
```

`code` 为稳定机器码，调用方只依赖它；`message` 给人看；`details` 可选。错误响应与日志不得包含特征向量值、密钥；日志只记 `code`、`request_id` 与耗时。

| 状态码 | 用法 |
| --- | --- |
| 200 | 存在性判断成功 |
| 201 | 建档、上报新建成功 |
| 401 / 403 | 目标态鉴权失败（MVP 不产生） |
| 413 | 超过限额 |
| 415 | 媒体格式不在允许列表 |
| 422 | 校验失败 |
| 500 / 503 | `internal_error` / `dependency_unavailable`，故障不得伪装为判断结果 |

## 3. 人物建档

### 3.1 `POST /person-profiles`

`multipart/form-data`，仅允许 `profile`、`cover` 两部分：

| 部分 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `profile` | JSON（上限 `MAX_REID_JSON_BYTES`，默认 1 MiB） | 是 | 探针同形字段，见表下 |
| `cover` | 文件，PNG 或 JPEG（解码为准），≤5 MiB | 否 | 代表截图，存为 `person_profiles.cover_path` |

`profile` 字段（与存在性探针同形，差异标注于括号）：

| 字段 | 类型 | 必填 | 规则 |
| --- | --- | --- | --- |
| `camera_id` | string | 是 | 1–100 字符、无控制字符；不校验机位台账 |
| `action` | string | 是 | 必须为 `in` |
| `started_at` / `ended_at` | 时间 | 是 | 观察窗口，`ended_at > started_at` |
| `captured_at` | 时间[] | 是 | 1–5 个，严格递增，须落在窗口内 |
| `features` | number[][] | 是 | 1–5 行 × 512 维，与 `captured_at` 等长；逐值转 float32 后有限（非 NaN、非 Inf）、不得全为零；服务端逐行 L2 归一化 |
| `first_seen_at` | 时间 | 是 | 须落在 `[started_at, ended_at]` 内 |
| `human_id` | — | 禁止 | 出现即未知字段 422；由服务端生成 |
| `peers` / `thresholds` | — | 禁止 | 建档不接受，出现即 422 |

处理顺序：校验字段与向量 → 解码截图 → 单事务写入档案（服务端生成 `human_id = H{id}`）与 1–5 条模板（槽位按数组序 1..N，`model_version = REID_MODEL_VERSION`，默认 `osnet_x0_5_msmt17`），任一行不合法整单回滚 → 返回 201。无重复拒绝：相同特征可各自建档，本接口不按台账校验 `camera_id`、不复查上一次查人结论，何时建档由调用方决定。

响应 201：

```json
{
  "id": 1,
  "human_id": "H1",
  "first_seen_at": "2026-12-18T08:00:00.000Z",
  "cover_available": true
}
```

响应不回显特征向量。

## 4. 人物存在性判断

### 4.1 `POST /person-profiles/exists`

请求体 `application/json`，上限 1 MiB（独立于通用 64 KiB，`MAX_REID_JSON_BYTES`），未知字段 422。

| 字段 | 类型 | 必填 | 规则 |
| --- | --- | --- | --- |
| `camera_id` | string | 是 | 1–100 字符、无控制字符；仅格式校验 |
| `action` | string | 是 | `in` / `out` / `interaction`，决定判定规则 |
| `started_at` / `ended_at` | 时间 | 是 | 观察窗口，`ended_at > started_at` |
| `captured_at` | 时间[] | 是 | 1–5 个，严格递增，须落在窗口内 |
| `features` | number[][] | 是 | 1–5 行 × 512 维，与 `captured_at` 等长；逐行 L2 归一化 |
| `peers` | object[] | `interaction` 必填 | 0–7 条轨迹，每条 `features` 与 `captured_at` 等长对应、允许 `null` 缺测；`in`/`out` 不得携带 |
| `thresholds` | object | 否 | 按动作覆盖默认参数（下表）；外来字段或越界值 422；响应不回显阈值 |

`thresholds` 子字段（分数 [-1, 1]、边距 [0, 2]、覆盖 [0, 1]、行数类整数 1–5，拒绝布尔）：

| 动作 | 字段 | 服务端默认（可配） |
| --- | --- | --- |
| `in`/`out` | `best_score` | 0.75 |
| | `no_match_below` | 0.60 |
| | `margin` | 0.10 |
| | `support_score` | 0.70 |
| | `min_support_frames` | 3 |
| `interaction` | `match_score` | 0.65 |
| | `margin` | 0.08 |
| | `hold_score` | 0.55 |
| | `min_bound_observations` | 3 |
| | `min_coverage` | 0.60 |

评分（余弦相似度）：每探针行对每档案取模板余弦 top-3 均值（模板少于 3 时全取），档案行分为各探针行分的中位数。只在当前 `model_version` 模板内比对。

判定：

- 门口（`in`/`out`）：档案为空或最佳分 < `no_match_below` → `no_match`；达标行（行分 ≥ `support_score`）不足 `min_support_frames` → `insufficient_support`；最佳分 ≥ `best_score` 且领先第二名 ≥ `margin` 且支撑达标 → `matched`，否则 `ambiguous`。命中后同机位占用在进程内保留 `REID_OCCUPANCY_TTL_SECONDS`（默认 600s）：与未过期窗口重叠超过 100ms 的不同人物降级为 `ambiguous`；进程重启清空，要求单进程部署。
- 货架（`interaction`）：单请求整段判定，不做跨请求追踪。逐时刻对目标与 `peers` 打分，一对一贪心分配；候选须最佳模板分 ≥ `match_score`、领先第二名 ≥ `margin` 且无 peer 同等接近同一人物；连续 3 次支撑（间隔 ≤1000ms）绑定，连续 3 次反证解绑，`hold_score` 维持绑定；须 ≥`min_bound_observations` 个绑定观测且覆盖率 ≥`min_coverage` 才 `matched`；无完好候选 → `no_match`，有候选但绑定/覆盖不足 → `insufficient_support`，多候选或 peer 并列 → `ambiguous`。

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

`decision` ∈ `matched` / `no_match` / `ambiguous` / `insufficient_support`；仅 `matched` 时 `exists=true` 并给出 `human_id`。门口未命中时 `similarity` 为最佳档案中位分（空库为 `null`）；货架未命中（`no_match`）时 `similarity` 为 `null`。

## 5. 事件上报

### 5.1 `POST /edge/recordings`

`multipart/form-data`，仅允许 `manifest`、`original_files`、`annotated_files` 三组：

| 部分 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `manifest` | JSON（≤2 MiB） | 是 | 结构不变，见下 |
| `original_files` | 文件组 | 是 | 恰好包含清单声明集合：1 段视频（+ `interaction` 时 0–5 张关键帧） |
| `annotated_files` | 文件组 | 是 | 与清单集合完全相同、同名配对 |

组内重名 422 `invalid_filename`；缺件/多件 422 `file_set_mismatch`（`details` 列出 missing/extra）；旧 `files` 字段按未知字段 422。两组文件合计受媒体总量上限约束。

`manifest` 结构：

```json
{
  "recording": {"started_at": "2026-12-18T09:05:00.000Z", "ended_at": "2026-12-18T09:15:00.000Z"},
  "event": {"action": "interaction", "started_at": "2026-12-18T09:06:00.000Z", "ended_at": "2026-12-18T09:12:00.000Z", "camera_id": "cam-01", "human_id": "H1"},
  "action_detail": {
    "shelf_id": 3,
    "levels": 4,
    "review_reasons": [],
    "images": [{"file_name": "20261218T091000000Z.jpg", "captured_at": "2026-12-18T09:10:00.000Z"}]
  }
}
```

校验要点：

- 文件名与时间逐字一致：视频 `^\d{8}T\d{9}Z_\d{8}T\d{9}Z\.mp4$`，两段时间戳分别等于 `recording.started_at/ended_at`；图片 `^\d{8}T\d{9}Z\.(jpg|png)$`，时间戳等于该帧 `captured_at`。不一致 422 `validation_error`（reason `filename_time_mismatch`）。
- 仅接受 MP4 容器（扩展名之外以 ffprobe 探测为准）；双视频均须可探测，时长与声明时长之差 ≤1000ms（`RECORDING_DURATION_TOLERANCE_MS`，可配）；同名双版图片均须可解码且分辨率一致。不满足 422 `invalid_media`。
- 帧 `captured_at` 只须落在**录像**窗口内（可落在事件窗口外，事件窗口外帧仍合法），严格递增，0–5 帧。
- `action_detail` 仅 `interaction` 必填（零帧时也必填），`in`/`out` 携带即 422 `unexpected_field_for_action`：`shelf_id` 可空正整数；`levels` 为 -1（未知层）或 1–20；`review_reasons` 必填枚举数组 `[level_unknown, shelf_unknown, interaction_uncertain, insufficient_frames]`。
- 交叉校验（不一致 422 `validation_error`，reason `inconsistent_review_reasons`）：`levels=-1` ⇒ 含 `level_unknown`；帧数 <5 ⇒ 含 `insufficient_frames`；`shelf_id=null` ⇒ 含 `shelf_unknown` 且 `levels=-1`；`interaction_uncertain` 可自由声明；正常上报 `review_reasons=[]`。
- `event.human_id` 键必须出现：非空必须已建档，未建档 422 `person_not_enrolled`；`null` 表示未识别到人物。
- `camera_id`、`shelf_id` 只校验各自格式和范围，不校验台账、不拒收未配置机位。

落库：单事务写 1 行 `recordings`、1 行 `events`（事件级权威 `shelf_id`/`levels`/`review_reasons`，与动作详情双写），`interaction` 按帧写 0–5 行 `action_details`（双版 `image_path`/`annotated_image_path` 与帧 `captured_at` 列）。媒体存入事件私有目录：`events/{event_id}/{original|annotated}/videos/<文件名>` 与 `events/{event_id}/{original|annotated}/keyframes/<文件名>`，并留存 `events/{event_id}/manifest.json`（仅内部审计，无下载路由）。任一步失败整包回滚并清理暂存文件。

已知边界：本版无业务 ID 入库与幂等比较，响应丢失时先对账（用事件标识/列表查询确认是否已落库）再决定是否重传，禁止盲重传；同一段录像重复上报会产生新行。

响应 201：

```json
{
  "recording_id": 11,
  "event_id": 21,
  "action": "interaction",
  "action_detail_ids": [31, 32]
}
```

`in` / `out` 或零帧时 `action_detail_ids` 为 `[]`。

## 6. 错误码汇总

| `code` | HTTP | 位置 |
| --- | --- | --- |
| `validation_error` | 422 | 通用字段、格式、阈值范围、文件名时间不一致、复核原因交叉校验 |
| `invalid_vector` | 422 | 建档、存在性判断：行数非 1–5、每行长度非 512、NaN/Inf、全零 |
| `invalid_media` | 422 | 图片不可解码、视频不可探测/非 MP4/时长超差、双版图片分辨率不一致 |
| `unsupported_media_type` | 415 | 图片不在 PNG/JPEG |
| `invalid_filename` | 422 | 文件名不安全或组内重名 |
| `file_set_mismatch` | 422 | `original_files`/`annotated_files` 与清单集合不一致（缺件/多件） |
| `validation_error`（details 理由 `invalid_variant`） | 422 | 媒体读取 `variant` 非 `original`/`annotated` |
| `payload_too_large` | 413 | 超过限额 |
| `person_not_enrolled` | 422 | 上报非空 `human_id` 未建档 |
| `action_detail_image_count_invalid` | 422 | `interaction` 动作详情帧数 >5，或缺动作详情 |
| `unexpected_field_for_action` | 422 | `in` / `out` 带动作详情 |
| `invalid_time_range` | 422 | 时间倒置或越界 |
| `frame_order_invalid` | 422 | 帧 `captured_at` 未严格递增 |
| `resolution_mismatch` | 422 | 同帧双版图片分辨率不一致时 `invalid_media` 的 details 理由（见实现校验） |
| `media_missing` | 404 | 媒体行存在但存储键为空/文件缺失（标注版缺失不回退原始版） |
| `not_found` | 404 | 媒体行不存在 |
| `unauthenticated` / `forbidden` | 401 / 403 | 目标态鉴权（MVP 不产生） |
| `internal_error` / `dependency_unavailable` | 500 / 503 | 服务故障；不得伪装为 `exists=false` |

媒体读取端点：`GET /recordings/{id}/media`、`GET /events/{eid}/action-details/{did}/media`，可选 `?variant=original|annotated`（缺省 `original`，无参 URL 与旧链接一致；非法值 422 `validation_error`（details 理由 `invalid_variant`））。事件详情含 `annotated_media_available`/`annotated_media_url`，帧含 `annotated_image_available`/`annotated_image_url` 与帧 `captured_at`（列优先、文件名解析回退）；事件列表/详情含事件级 `shelf_id`/`levels`/`review_reasons`，`levels` 筛选接受 -1。

## 7. 待确认项

| 编号 | 事项 |
| --- | --- |
| C-01 | 余弦相似度与默认阈值为经验值（见第 4 节表），已可通过 `thresholds` 按请求覆盖；用真实样本标定默认值待联调样本 |
| C-02 | 同机位占用为进程内状态（默认 600s），要求单进程部署；多进程/双实例部署时需另行评审持久化方案 |
| C-03 | 存在性判断按全部当前 `model_version` 模板逐一计算，无向量索引；档案量增长后的性能目标待定 |
| C-04 | 视频：仅 MP4 容器、双视频与声明时长之差 ≤1000ms（可配）。暂无真实板端样片，编码细节与真实时长偏差未验证，默认容差运行 |
| C-05 | 代表截图尺寸不另行限制，非必传；是否必传待样本确认 |
| C-06 | 上报无幂等键、重复上报产生新行（本期已定，沿用 B-03）；响应丢失须先对账禁止盲重传 |
| C-07 | 货架判定为单请求整段判定；跨请求轨迹追踪、特征导出接口本期不做（非目标） |

## 货架与层号接口约定

- `POST /parcels/scan-records` 入库必须传数字，例如 `{"client_record_id":"in-001","parcel_no":"001","record_type":"inbound","pickup_code":"0012","shelf_id":3,"levels":2,"occurred_at":"2026-12-18T09:00:00Z"}`。层号 1–20。单号、取件码和幂等键保持字符串。出库省略位置和取件码。
- 单号查询、扫码结果和丢件锚点中有值的位置字段（含 `current_shelf_id` 和 `current_levels`）均返回整数。出库后当前位置为空。
- `GET /events?shelf_id=3&levels=2` 按整数匹配事件，未知层可用 `levels=-1` 筛选。详情和帧位置同样为整数或 null。
- 两种对话入口的 `scope.shelf_id` 及 MCP 列表工具的货架号须传 JSON 正整数，`scope.levels` 为 1–20。流式引用和历史消息使用相同位置类型。
- 视频复核的 `observed.shelf_id` 为可确认的数字货架号或 null。混合字母标牌不能截取数字，`checks.shelf_id` 仍为判定对象。

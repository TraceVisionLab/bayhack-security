# 接口文档 v0.1（草案）

> 状态：草案，待确认。依据：`EDGE_REQUIREMENTS.md`（下称“需求文档”）。
> 配套文档：`DATABASE_DESIGN.md`（表设计）、`openapi.yaml`（机器可读契约）。两者与本文冲突时，先修正文档再实现。
> 编号 `A-xx` 是本文自行做的假设，集中列在第 13 节，等待确认。

## 1. 总览

| 项 | 约定 |
| --- | --- |
| 前缀 | `/api/v1` |
| 数据格式 | 请求响应用 `application/json; charset=utf-8`；上传接口用 `multipart/form-data`；媒体读取返回真实字节 |
| 时间 | ISO 8601 UTC，必须以 `Z` 结尾，小数秒最多 3 位。响应固定输出到毫秒，如 `2026-12-18T09:10:00.000Z`。其他写法一律 422 |
| ID | 调用方生成，1–100 字符，不含控制字符。网络重试复用原 ID 与原字节，重新分析必须换新 ID |
| 层数 | 整数 1–20，自下而上；未知为 `null` |
| 未知 | 用 `null`，不用默认值 |
| 请求关联 | 请求头 `X-Request-ID` 可选，缺省时服务端生成；响应头和错误体都会回传 |
| 鉴权 | MVP 不鉴权，但所有接口都经过统一准入校验点（第 2 节） |

## 2. 准入校验点（预留鉴权）

每个路由声明自己的 `scope`，并只调用一个函数 `admit(request, scope)`。MVP 的实现直接放行。启用鉴权时只改这个函数，路由代码不动。

| scope | 接口 | 目标态凭据 |
| --- | --- | --- |
| `service` | `POST /person-profiles`、`GET /person-profiles*`、`POST /edge/recordings`、`GET /events/*` | 全局共享服务账号 |
| `admin` | `POST /parcels`、`POST /parcels/{parcel_id}/records` | 管理端凭据（A-03） |
| `readonly` | `POST /parcels/lost-search`、`GET /parcels*`、`GET /evidence/*/media` | 只读凭据（A-03） |

目标态下，凭据缺失或无效返回 401 `unauthenticated`，权限不足返回 403 `forbidden`。MVP 不产生这两个码。

**部署警告**：未启用鉴权时，`GET /person-profiles` 与 `GET /person-profiles/{person_id}` 会导出人物特征，只允许部署在受信网络或本机，禁止暴露到公网。部署说明必须原文标注这一条。

## 3. 错误响应

所有非 2xx 响应使用同一结构：

```json
{
  "code": "person_not_enrolled",
  "message": "event.person_id 未建档：person-x-009",
  "request_id": "7f9c2b1e-0a54-4c1e-9d2e-3f1b6a1c0001",
  "details": [{"field": "event.person_id", "reason": "not_enrolled"}]
}
```

- `code` 是稳定的机器码，调用方只依赖它。`message` 给人看，可以改措辞。
- `details` 可选。内容不得包含特征向量、密钥和完整提示词。
- 日志只记 `code`、`request_id` 和耗时。
## 4. 通用约定

### 4.1 状态码

| 状态码 | 用法 |
| --- | --- |
| 200 | 查询成功；写接口幂等重放；特征精确重复 |
| 201 | 新建成功 |
| 206 | 视频范围读取 |
| 401 / 403 | 目标态鉴权失败（MVP 不产生） |
| 404 | 资源不存在；媒体文件缺失时 `code=media_missing` |
| 409 | 同 ID 内容不同；状态冲突 |
| 413 | 请求或文件超过限额 |
| 415 | 媒体格式不在允许列表 |
| 422 | 校验失败 |
| 500 / 503 | `internal_error` / `dependency_unavailable`。数据库、存储、模型故障不得伪装成空结果或 404 |

### 4.2 幂等

写接口用调用方生成的 ID 做幂等键。同 ID 同内容重放返回 200 和原结果，不新增行。同 ID 内容不同返回 409。各接口“比较范围”写在接口小节里。

### 4.3 请求校验

- 请求体出现未声明字段，返回 422。边缘固件升级字段时用 `schema_version` 区分。
- 字符串不做 trim 和大小写归一化。`parcel_no` 以及所有 ID 都按原样保存和比较。
- ID 类字段（`person_id`、`recording_id`、`event_id`、`evidence_id`、`parcel_id`、`record_id`、`operator_id`、`camera_id`、`config_version`、`shelf_id`）：1–100 字符，不含控制字符。
- 时间字段格式：`YYYY-MM-DDTHH:MM:SS[.fff]Z`，小数秒 0–3 位，必须带 `Z`。带偏移（`+08:00`）或无时区一律 422。
- 层数：整数 1–20。布尔值、小数、字符串形式的数字都拒绝。

### 4.4 分页与 limit

- `limit` 默认 100，范围 1–500。小于 1 或大于 500 返回 422 `validation_error`，不静默钳制。响应里回显实际使用的 `limit`。
- 人物档案列表用不透明 `cursor`；包裹流水用 `after_sequence_no`。两者都按固定排序，翻页不漏不重。

### 4.5 限额（可配置，T-07 联调后冻结）

| 配置 | 默认值 | 超限响应 |
| --- | --- | --- |
| 建档 `profile` JSON | 64 KiB | 413 `payload_too_large` |
| 代表截图 | 5 MiB | 413 `payload_too_large` |
| 上报清单 `manifest` | 2 MiB | 413 `payload_too_large` |
| 上报媒体合计（视频加全部帧） | 64 MiB | 413 `payload_too_large` |
| 特征维度白名单 | `[512]` | 422 `unsupported_dimensions` |
| 视频时长容差 | 1000 ms | 422 `duration_mismatch` |

### 4.6 请求关联 ID

请求头 `X-Request-ID` 可选，1–100 个可见 ASCII 字符。缺省或不合法时服务端生成 UUID。响应头 `X-Request-ID` 和错误体 `request_id` 都回传同一个值，结构化日志每行带它。
## 5. 人物档案（M1）

### 5.1 `POST /person-profiles` 建档

`multipart/form-data`，两个部分：

| 部分 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `profile` | `application/json` | 是 | 字段见下表 |
| `cover` | 文件，PNG 或 JPEG | 否 | 代表截图，校验规则见第 6 节 |

`profile` 字段：

| 字段 | 类型 | 必填 | 规则 |
| --- | --- | --- | --- |
| `person_id` | string | 是 | 见 4.3 |
| `feature` | number[] | 是 | 长度等于 `dimensions`。每个值转成 float32 后必须有限（超出 float32 范围按无穷处理，拒绝）。不得全为零 |
| `dimensions` | integer | 是 | 必须在白名单内，默认 `[512]`，否则 422 `unsupported_dimensions` |
| `model_name` | string | 是 | 1–100 字符 |
| `model_version` | string | 是 | 1–100 字符 |
| `first_seen_at` | string | 是 | 见 4.3 |
| `source_camera_id` | string 或 null | 否 | 只做 ID 格式校验，不要求已登记 |

处理顺序：

1. 校验 JSON 与向量，计算 `feature_sha256`。失败返回 422。
2. 有 `cover` 时做真实解码校验。坏图整单失败，不建档。
3. 按 `person_id` 查。已存在时比较 `model_name`、`model_version`、`feature_sha256`、截图摘要（无截图视为空）。全部一致返回 200，`replayed=true`。任一不同返回 409 `person_conflict`。
4. `person_id` 不存在时，按 `(model_name, model_version, feature_sha256)` 查。命中返回 200，`duplicate_detected=true`，`person_id` 为已有档案的 ID，不写库，也不保存这次上传的截图。
5. 都不命中则保存截图、插入档案，返回 201。

并发建档靠 `person_id` 主键和特征摘要唯一约束裁决。插入违反约束时回到第 3 步重新判断。插入失败要删除已写入的截图。

`first_seen_at` 和 `source_camera_id` 不参与重放比较，重放时保留首次写入的值。

响应（201 与 200 同结构）：

```json
{
  "person_id": "person-a-001",
  "requested_person_id": "person-a-001",
  "replayed": false,
  "duplicate_detected": false,
  "profile": {
    "person_id": "person-a-001", "dimensions": 512,
    "model_name": "reid-x", "model_version": "1",
    "feature_sha256": "9f2c…", "cover_media_status": "available",
    "first_seen_at": "2026-12-18T08:00:00.000Z", "source_camera_id": "door-cam-1",
    "created_at": "2026-12-18T08:00:01.250Z"
  }
}
```

响应不回显特征，需要时用 5.2 读取。`duplicate_detected=true` 时 `person_id` 与 `requested_person_id` 不同，边缘此后应使用 `person_id`。
### 5.2 `GET /person-profiles/{person_id}` 单查

返回元数据、特征和模型空间。不存在返回 404 `person_not_found`。

```json
{
  "person_id": "person-a-001",
  "feature": [0.0123, -0.0456, "…共 dimensions 个数"],
  "dimensions": 512,
  "model_name": "reid-x",
  "model_version": "1",
  "feature_sha256": "9f2c…",
  "cover_media_status": "available",
  "first_seen_at": "2026-12-18T08:00:00.000Z",
  "source_camera_id": "door-cam-1",
  "created_at": "2026-12-18T08:00:01.250Z"
}
```

特征以 float32 精度输出。日志与错误响应不得包含 `feature`。

### 5.3 `GET /person-profiles` 增量列表

| 查询参数 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `model_name` | string | 不过滤 | 与 `model_version` 一起用来限定模型空间。只传其中一个返回 422 |
| `model_version` | string | 不过滤 | |
| `since_created_at` | 时间 | 不过滤 | 只返回 `created_at` 严格晚于该时间的档案 |
| `cursor` | string | 无 | 上一页的 `next_cursor`，优先于 `since_created_at` |
| `limit` | integer | 100 | 1–500，越界 422（A-05） |

排序固定为 `(created_at, person_id)` 升序。边缘拉取流程：首次不带条件拉取，之后每页取响应里的 `next_cursor` 继续，直到 `next_cursor` 为 `null`，并保存最后一条的 `created_at` 作为下次的 `since_created_at`。

```json
{
  "items": [{"person_id": "person-a-001", "feature": ["…"], "dimensions": 512, "model_name": "reid-x", "model_version": "1", "feature_sha256": "9f2c…", "cover_media_status": "available", "first_seen_at": "…", "source_camera_id": "door-cam-1", "created_at": "…"}],
  "limit": 100,
  "next_cursor": "opaque-string-or-null"
}
```

`next_cursor` 为不透明字符串，边缘不得解析。游标内部编码 `(created_at, person_id)`，同一毫秒多条档案也不会漏读。

### 5.4 `GET /person-profiles/{person_id}/cover/media`

返回截图的真实字节，`Content-Type` 为 `image/png` 或 `image/jpeg`，并带 `ETag`（截图摘要）。

| 情形 | 响应 |
| --- | --- |
| 档案不存在 | 404 `person_not_found` |
| 建档时没有截图，或存储里找不到文件 | 404 `media_missing` |

## 6. 媒体校验规则

先校验，后落盘。校验失败不留任何文件。

| 对象 | 校验 | 失败响应 |
| --- | --- | --- |
| 代表截图、关键帧 | 字节以真实图片库解码成功；格式只允许 PNG、JPEG，格式以解码结果为准，不信客户端 `Content-Type` 和扩展名；宽高均大于 0 | 解码失败 422 `invalid_media`；格式不在白名单 415 `unsupported_media_type` |
| 视频 | 用 `ffprobe` 探测，必须能读出时长；容器和编码白名单待 T-04；`abs(探测时长 - duration_ms) <= 容差`，默认 1000 ms | 无法探测 422 `invalid_media`；格式不在白名单 415；时长不符 422 `duration_mismatch` |
| 文件名 | 安全 basename：不含 `/`、`\`、`..`、控制字符，长度 ≤ 255。同一请求内不得重名 | 422 `invalid_filename` |
| 体积 | 见 4.5 | 413 `payload_too_large` |

截图的尺寸限制和是否必传待 T-05，目前不限制尺寸，且非必传。
## 7. 边缘上报（M2）

### 7.1 `POST /edge/recordings`

`multipart/form-data`。一次请求只含一段录像和一个事件。

| 部分 | 类型 | 说明 |
| --- | --- | --- |
| `manifest` | `application/json` | 清单，字段见下表，不超过 2 MiB |
| `files` | 文件，可重复 | 每个部分的 filename 与清单里的 `file_name` 对应。`interaction` 为 1 个视频加 5 张帧，`in/out` 只有 1 个视频 |

清单字段：

| 字段 | 类型 | 必填 | 规则 |
| --- | --- | --- | --- |
| `schema_version` | string | 是 | 目前只接受 `edge-0.1` |
| `recording.recording_id` | string | 是 | 见 4.3 |
| `recording.camera_id` | string | 是 | 须已登记 |
| `recording.config_version` | string | 是 | 与 `camera_id` 一起须已登记 |
| `recording.started_at` | 时间 | 是 | 见 A-10 |
| `recording.ended_at` | 时间 | 是 | 晚于 `started_at`。不落库，只用于派生 `duration_ms` |
| `recording.file_name` | string | 是 | 视频文件名 |
| `event.event_id` | string | 是 | |
| `event.action` | string | 是 | `in` / `out` / `interaction` |
| `event.person_id` | string 或 null | 是 | 键必须出现。未识别到人物传 `null`，不得编造 |
| `event.start_at` / `event.end_at` | 时间 | 是 | `start_at <= end_at`，都在录像窗口内（含两端） |
| `event.shelf_id` | string | `interaction` 必填 | `in/out` 必须缺省或为 `null` |
| `event.shelf_level` | integer | `interaction` 必填 | 同上 |
| `event.frames` | array | `interaction` 必填，恰好 5 项 | `in/out` 必须缺省或为 `[]` |
| `event.frames[].evidence_id` | string | 是 | |
| `event.frames[].file_name` | string | 是 | 以时间戳命名，格式待 T-01，本接口不解析文件名 |
| `event.frames[].captured_at` | 时间 | 是 | 以它为准换算偏移 |

示例见需求文档第 8 节。动作到事件类型的映射：`in` → `enter_zone`，`out` → `leave_zone`，`interaction` → `shelf_interaction`。

### 7.2 校验规则

所有规则在写入任何数据之前检查。

| 规则 | 失败响应 |
| --- | --- |
| 清单不是合法 JSON、缺必填字段、出现未声明字段、类型不符 | 422 `validation_error` |
| `schema_version` 不是 `edge-0.1` | 422 `unsupported_schema_version` |
| 文件集合与清单不一致：缺文件、多文件、文件名重复 | 422 `file_set_mismatch`，`details` 列出缺失和多余的文件名 |
| `interaction` 帧数不是 5 | 422 `frame_count_invalid` |
| `in/out` 带了 `shelf_id`、`shelf_level` 或帧 | 422 `unexpected_field_for_action` |
| `(camera_id, config_version)` 未登记 | 422 `camera_config_not_found` |
| `shelf_id` 不在该配置的货架清单内 | 422 `shelf_not_in_config` |
| `shelf_level` 大于该货架的 `level_count` | 422 `invalid_shelf_level` |
| `ended_at <= started_at`；事件起止倒置或超出录像窗口；帧时间超出录像窗口 | 422 `invalid_time_range` |
| 5 帧的 `captured_at` 不严格递增 | 422 `frame_order_invalid` |
| `person_id` 非空但未建档 | 422 `person_not_enrolled` |
| 视频或帧媒体不合格 | 见第 6 节 |
### 7.3 时间换算与幂等

时间换算（FR-E-03）：

| 结果 | 公式 |
| --- | --- |
| `duration_ms` | `ended_at - started_at`，毫秒整数 |
| 事件 `start_offset_ms` / `end_offset_ms` | `event.start_at - started_at` / `event.end_at - started_at` |
| 帧 `offset_ms` | `captured_at - started_at` |
| 帧 `frame_index` | 按 `captured_at` 升序编号 1–5 |

幂等（FR-E-05）：

- 清单摘要 `manifest_sha256`：对清单 JSON 做规范化后取 SHA-256。规范化规则：键按字典序排序、去掉空白、时间统一成毫秒精度的 UTC 字符串、`event.frames` 按 `captured_at` 排序。这样边缘重试时字段顺序或 `.000` 写法不同也算同一份清单。
- 判定重放需要同时满足：`recording_id` 已存在、`manifest_sha256` 相同、视频字节摘要相同、每张帧字节摘要相同（按 `evidence_id` 对应）。
- 全部一致返回 200 和首次发布的结果。`recording_id` 已存在但任一项不同返回 409 `recording_conflict`。
- `event_id` 或 `evidence_id` 已被另一个 `recording_id` 占用，返回 409 `id_conflict`。

### 7.4 发布事务

1. 先做校验和媒体探测（7.2、第 6 节），再把文件写入暂存区。
2. 单个数据库事务内写入：`recordings`、`events`、`evidence`，`interaction` 再写一条 `pending` 的 `edge_interaction_reviews`。任何一步失败整体回滚。
3. 提交后把暂存文件移到正式存储键。移动失败时回滚事务（提交前移动）或在提交前先写正式键、失败时清理，具体顺序在实现设计里定，约束是：失败后库里没有半包行，存储里没有孤儿文件。
4. 并发上报同一 `recording_id`：靠主键约束裁决，输的一方回到“已存在”分支重新比较，一致则 200，不一致则 409。

### 7.5 响应

201 与 200 同结构：

```json
{
  "recording_id": "rec-1",
  "event_id": "evt-1",
  "replayed": false,
  "event_type": "shelf_interaction",
  "started_at": "2026-12-18T09:05:00.000Z",
  "duration_ms": 600000,
  "start_offset_ms": 300000,
  "end_offset_ms": 420000,
  "frames": [
    {"evidence_id": "ev-1", "frame_index": 1, "offset_ms": 300000}
  ],
  "review": {"status": "pending"}
}
```

`frames` 实际有 5 项，这里节略。`in/out` 的 `frames` 为空数组，`review` 为 `null`。
## 8. 事件与媒体读取（M2、M3）

### 8.1 `GET /events/{event_id}`

返回事件事实、所属录像摘要、关键帧列表和复核摘要。事件不存在返回 404 `event_not_found`。

```json
{
  "event_id": "evt-1",
  "event_type": "shelf_interaction",
  "observation_status": "candidate",
  "detection_source": "automatic",
  "person_id": "person-a-001",
  "shelf_id": "E3",
  "shelf_level": 3,
  "start_offset_ms": 300000,
  "end_offset_ms": 420000,
  "start_at": "2026-12-18T09:10:00.000Z",
  "end_at": "2026-12-18T09:12:00.000Z",
  "summary": null,
  "recording": {
    "recording_id": "rec-1", "camera_id": "door-cam-1", "config_version": "v1",
    "started_at": "2026-12-18T09:05:00.000Z", "duration_ms": 600000, "media_status": "available"
  },
  "frames": [
    {"evidence_id": "ev-1", "frame_index": 1, "offset_ms": 300000, "captured_at": "2026-12-18T09:10:00.000Z", "media_status": "available"}
  ],
  "interaction_review": {"status": "completed", "verdict": "consistent"}
}
```

- 对外字段 `shelf_id` 对应库列 `events.zone_id`。
- `recording.started_at` 为 `null` 时，`start_at`、`end_at`、`captured_at` 也为 `null`，偏移仍然返回。
- `interaction_review` 对 `in/out` 事件为 `null`。`pending` / `running` 时只有 `status`。`failed` 时附 `error_code`。
- 响应里不放媒体 URL。媒体用 `GET /evidence/{evidence_id}/media` 和 `GET /recordings/{recording_id}/media` 读取。

### 8.2 `GET /events/{event_id}/interaction-review`

返回完整复核行，字段见 9.4。事件不存在 404 `event_not_found`；事件存在但没有复核行（`in/out`）404 `review_not_found`。

### 8.3 `GET /evidence/{evidence_id}/media`

关键帧真实字节，带 `ETag`。`evidence_id` 不存在 404 `evidence_not_found`，字节缺失 404 `media_missing`。

### 8.4 `GET /recordings/{recording_id}/media`

录像视频字节，支持 `Range`，返回 200 或 206。`recording_id` 不存在 404 `recording_not_found`，字节缺失 404 `media_missing`，Range 无法满足 416。

这两个媒体读取接口需求文档没有列出，是为了让管理端“查看候选与关键帧”（需求第 4 节）而补充，见 A-11。

## 9. 多模态复核（M3）

### 9.1 状态机

```text
            领取（租约）              模型返回且校验通过
 pending ───────────────▶ running ───────────────────▶ completed
    ▲                        │
    │   重置（人工或自动）     │ 调用失败 / 输出校验失败
    └──────────── failed ◀───┘
    ▲
    └── 租约过期的 running 由重置命令改回 pending
```

`completed` 是终态，不再重试（需要重新分析就用新的录像 ID 重新上报，FR-C-02）。

### 9.2 worker 行为

复核没有对外的写接口，由后端内的 worker 执行。

| 步骤 | 行为 |
| --- | --- |
| 领取 | 短事务内取一条 `pending` 行，加行锁并跳过已锁行，置 `running`、写 `worker_id` 与 `lease_expires_at`、`attempts + 1`、`started_at`。并发领取同一行只有一个成功（FR-R-02） |
| 调用 | 事务外执行。输入为按 `offset_ms` 排序的 5 张关键帧加边缘声明（货架、层数、动作起止偏移）。调用超时可配置 |
| 校验 | 严格校验输出（9.3） |
| 落库 | 短事务内写终态，同时清空租约。只在 `status='running'` 且 `worker_id` 仍是自己时才写，防止过期租约被别的 worker 接手后又被覆盖 |
| 租约过期 | 重置命令把 `lease_expires_at` 已过的 `running` 行改回 `pending`，不增加 `attempts`（`attempts` 在领取时已加） |

### 9.3 调用契约

不绑定厂商（D-08）。端点、模型名、密钥、超时、并发度都由配置注入：

| 配置项 | 说明 |
| --- | --- |
| `MULTIMODAL_ENDPOINT` | 服务端点 |
| `MULTIMODAL_MODEL` | 模型名，落库为 `model_key` |
| `MULTIMODAL_MODEL_VERSION` | 可选 |
| `MULTIMODAL_API_KEY` | 只走环境变量或密钥管理，不入库不入日志 |
| `MULTIMODAL_TIMEOUT_SECONDS` | 单次调用超时 |
| `MULTIMODAL_WORKER_CONCURRENCY` | worker 并发 |
| `MULTIMODAL_LEASE_SECONDS` | 租约时长，须大于调用超时 |
| `MULTIMODAL_MAX_ATTEMPTS` | 自动重试上限，默认 3 |

适配器接口输入输出：

| 方向 | 内容 |
| --- | --- |
| 输入 | `frames`：5 张图片字节，按偏移升序。`claim`：`{shelf_id, shelf_level, start_offset_ms, end_offset_ms}`。提示要求“与画面不一致或看不清时如实给 `inconclusive`，不得猜测”，且不得把声明当作结论预置给模型（FR-R-03） |
| 输出 | `{verdict, observed_shelf_id, observed_shelf_level, description}` |

输出校验，任一项不满足按失败处理（FR-R-04）：

| 字段 | 规则 |
| --- | --- |
| `verdict` | 必须是 `consistent` / `inconsistent` / `inconclusive` 之一 |
| `observed_shelf_id` | 字符串或 `null`，非空时 1–100 字符、无控制字符 |
| `observed_shelf_level` | 整数 1–20 或 `null`（布尔值、小数、字符串不接受） |
| `description` | 字符串，长度上限 2000，`null` 不接受（看不清也要写明） |
| 其他 | 未声明字段忽略，不落库。输出不是合法 JSON 或缺字段按失败 |

受控错误码（`error_code`）：

| 码 | 含义 |
| --- | --- |
| `provider_timeout` | 调用超时 |
| `provider_unavailable` | 端点不可达或返回 5xx |
| `provider_rejected` | 端点返回 4xx（鉴权、额度、请求格式） |
| `invalid_model_output` | 输出不是合法 JSON，或字段缺失、枚举、范围不合法 |
| `media_unavailable` | 关键帧字节读取失败 |
| `not_configured` | 未配置端点或模型 |
| `internal_error` | 其他未预期错误 |

自动重试：`failed` 且 `attempts < MULTIMODAL_MAX_ATTEMPTS` 的行由后台重置回 `pending`，延迟逻辑实现时再定。达到上限后停在 `failed`，只能人工重置。`not_configured` 不自动重试。

### 9.4 `GET /events/{event_id}/interaction-review` 响应

```json
{
  "edge_review_id": "edge-review:rec-1",
  "event_id": "evt-1",
  "status": "completed",
  "verdict": "consistent",
  "observed_shelf_id": "E3",
  "observed_shelf_level": 3,
  "description": "画面中一人在第三层货架取放物品。",
  "model_key": "model-x",
  "model_version": "1",
  "embedding_id": null,
  "error_code": null,
  "attempts": 1,
  "created_at": "2026-12-18T09:15:01.000Z",
  "started_at": "2026-12-18T09:15:03.000Z",
  "finished_at": "2026-12-18T09:15:09.000Z",
  "updated_at": "2026-12-18T09:15:09.000Z"
}
```

响应不含 `worker_id` 和租约时间。

### 9.5 运维命令（非 HTTP）

| 命令 | 作用 |
| --- | --- |
| `reset-reviews --status failed [--error-code X] [--event-id Y]` | 把 `failed` 行重置为 `pending` |
| `reset-reviews --expired-leases` | 把租约过期的 `running` 行重置为 `pending` |
| `migrate` | 执行迁移 |

重置不修改 `events`、`evidence` 的任何字段（FR-R-06）。
## 10. 包裹与流水（M4）

需求文档只列了入库接口，这里补上建档与读取，原因见 A-11。

### 10.1 `POST /parcels` 包裹建档

scope：`admin`。

| 字段 | 类型 | 必填 | 规则 |
| --- | --- | --- | --- |
| `parcel_id` | string | 是 | 见 4.3 |
| `parcel_no` | string | 是 | 快递单号，1–100 字符，原样保存，不 trim、不转数值、不去前导零，大小写敏感 |

| 情形 | 响应 |
| --- | --- |
| 新建 | 201 |
| 同 `parcel_id` 同 `parcel_no` 重放 | 200，返回原记录 |
| 同 `parcel_id` 不同 `parcel_no` | 409 `parcel_conflict` |
| `parcel_no` 已属于另一个 `parcel_id` | 409 `parcel_no_conflict` |

响应：`{"parcel_id": "p-1", "parcel_no": "000123456789", "replayed": false, "created_at": "…"}`。

### 10.2 `GET /parcels/{parcel_id}` 包裹状态

scope：`readonly`。状态与位置从流水派生（数据库设计第 5 节）。`parcel_id` 不存在返回 404 `parcel_not_found`。

```json
{
  "parcel_id": "p-1",
  "parcel_no": "000123456789",
  "status": "in_stock",
  "current_location": {"shelf_id": "E3", "shelf_level": 3},
  "last_inbound": {"record_id": "r-in-1", "shelf_id": "E3", "shelf_level": 3, "occurred_at": "2026-12-18T09:00:00.000Z", "operator_id": "admin-1"},
  "created_at": "2026-12-18T08:30:00.000Z"
}
```

- `pending`：`current_location` 与 `last_inbound` 都是 `null`。
- `in_stock`：`current_location` 等于最近一次入库的位置。
- `outbound`：`current_location` 是 `null`，`last_inbound` 保留最近入库位置供历史回看。
- 历史无层数流水读回 `shelf_level: null`，不回填。

### 10.3 `GET /parcels/{parcel_id}/records` 流水列表

scope：`readonly`。

| 查询参数 | 默认 | 说明 |
| --- | --- | --- |
| `after_sequence_no` | 0 | 只返回 `sequence_no` 大于它的流水 |
| `limit` | 100 | 1–500，越界 422 |

按 `sequence_no` 升序。响应：`{"items": [Record…], "limit": 100, "next_after_sequence_no": 12 或 null}`。

`Record` 字段：`record_id`、`sequence_no`、`parcel_id`、`record_type`、`shelf_id`、`shelf_level`、`operator_id`、`occurred_at`。
### 10.4 `POST /parcels/{parcel_id}/records` 入库与出库

scope：`admin`。

| 字段 | 类型 | 必填 | 规则 |
| --- | --- | --- | --- |
| `record_id` | string | 是 | 幂等键，见 4.3 |
| `record_type` | string | 是 | `inbound` / `outbound` |
| `shelf_id` | string | 入库必填 | 须在 `shelves` 中。出库传了返回 422 `unexpected_field_for_record_type`（A-07） |
| `shelf_level` | integer | 入库必填 | 1 到该货架 `level_count`。出库传了返回 422 `unexpected_field_for_record_type`，包括传 `null` 以外的任何值（FR-L-01） |
| `operator_id` | string | 是 | 操作人编号，MVP 取自请求体，不校验身份（A-04）。启用鉴权后改为取自凭据，请求体字段忽略 |

入库时间由服务端写入，请求体不接受时间字段（A-06）。

判定顺序：

1. 校验字段格式。失败 422。
2. `parcel_id` 不存在 404 `parcel_not_found`。
3. 入库时货架不存在 422 `shelf_not_found`，层数超过货架层数 422 `invalid_shelf_level`。
4. 锁定该包裹行，按 `record_id` 查流水。已存在时比较 `parcel_id`、`record_type`、`shelf_id`、`shelf_level`、`operator_id`：全部一致返回 200 `replayed=true`，任一不同 409 `record_conflict`（FR-L-02，层数参与比较）。`record_id` 属于另一个包裹同样 409 `record_conflict`。
5. 状态流转检查（数据库设计 4.12）。不允许的返回 409 `invalid_state_transition`。
6. 写入流水，返回 201。

响应：

```json
{
  "record": {"record_id": "r-in-1", "sequence_no": 7, "parcel_id": "p-1", "record_type": "inbound", "shelf_id": "E3", "shelf_level": 3, "operator_id": "admin-1", "occurred_at": "2026-12-18T09:00:00.000Z"},
  "replayed": false,
  "parcel": {"status": "in_stock", "current_location": {"shelf_id": "E3", "shelf_level": 3}}
}
```

## 11. 丢失查询（M5）

### 11.1 `POST /parcels/lost-search`

scope：`readonly`。纯只读：整个请求在只读事务内执行，不写任何业务表，不建追踪单，不生成报告（D-04）。用 POST 只是因为参数放请求体更清楚，它没有副作用，客户端可以安全重试。

请求体：

| 字段 | 类型 | 必填 | 默认 | 规则 |
| --- | --- | --- | --- | --- |
| `parcel_no` | string | 是 | | 按文本精确匹配，保留前导零和大小写 |
| `as_of` | 时间 | 否 | 服务端当前 UTC（毫秒精度） | 查询基准时刻 |
| `window_start` | 时间或 null | 否 | `null` | 人工窗起点 |
| `window_end` | 时间或 null | 否 | `null` | 人工窗终点 |
| `include_unknown_events` | boolean | 否 | `true` | 为 `false` 时不返回 `unknown_events` 明细，计数仍返回 |

人工窗规则：`window_start` 与 `window_end` 要么都给，要么都不给，只给一个返回 422 `invalid_window`（A-12）。

### 11.2 处理流程

| 步骤 | 规则 | 失败响应 |
| --- | --- | --- |
| 1 | 按 `parcel_no` 精确查包裹 | 404 `parcel_not_registered` |
| 2 | 确定 `as_of`，取锚点：`occurred_at < as_of` 的入库流水中 `sequence_no` 最大的一条 | 没有入库流水 422 `parcel_never_inbound` |
| 3 | 锚点 `shelf_level` 为 `null`（历史数据）| 200 `location_incomplete`，`candidates` 为空，不做层级收敛 |
| 4 | 确定窗口（11.3） | 422 `invalid_window` |
| 5 | 统计覆盖（11.4） | |
| 6 | 检索命中事件（11.5） | |
| 7 | 分组分层输出（11.6） | |

步骤 3 之后仍返回已确定的锚点、窗口和覆盖信息，便于排查。`location_incomplete` 时窗口按步骤 4 的默认规则计算，不做事件检索，`coverage` 的三个计数返回 `null`。

### 11.3 时间窗

| 来源 | `window_source` | 规则 |
| --- | --- | --- |
| 默认推导 | `derived` | `[锚点.occurred_at, as_of)`。如果锚点之后、`as_of` 之前有出库流水，右界截断为最早那条出库的 `occurred_at`，并回显 `anchor_outbound_at` |
| 人工指定 | `manual` | 使用请求里的 `[window_start, window_end)`，优先于默认推导，不受出库截断影响（A-13） |

人工窗校验：`window_start < window_end` 且 `window_end <= as_of`，否则 422 `invalid_window`。人工窗可以早于锚点入库时间，不做限制（A-13）。

锚点之后的入库流水（即 `as_of` 前存在更晚的入库）不会出现，因为锚点取的是最后一次入库。

### 11.4 覆盖统计

范围：窗口内与录像时间区间 `[started_at, started_at + duration_ms)` 相交，且所属 `(camera_id, config_version)` 的货架清单含锚点货架的已发布录像。

| 计数 | 含义 |
| --- | --- |
| `published_recording_count` | 起点 `started_at` 非空、能换算绝对时间的相交录像数（已纳入） |
| `uncovered_recording_count` | 货架清单含目标货架但 `started_at` 为空、无法判断是否在窗内的录像数（未纳入） |
| `matched_event_count` | 命中事件数，包含已知人物事件和未知人物事件 |

`uncovered_recording_count` 针对的是无法换算时间的录像，所以对这类录像不能按时间过滤：所有 `started_at` 为空且货架清单含目标货架的录像都计入，不论它们实际在什么时候录制（A-14）。未纳入不得被当作“无事件”，`note` 须提示。

验收样例核对：窗 `[09:00, 12:00)` 内，rec-1（09:05–09:15）与 rec-2（09:20–09:40）已纳入，数量 2。rec-0（08:50–09:00）与窗口半开区间不相交，不计入。rec-null 计入未纳入，数量 1。命中事件 `evt-1`、`evt-2`、`evt-3`，数量 3。与需求 12.2 一致。
### 11.5 命中事件

同时满足以下条件的事件才命中：

| 条件 | 说明 |
| --- | --- |
| 事件类型 | `shelf_interaction` |
| 位置 | `zone_id` 等于锚点货架，`shelf_level` 等于锚点层数 |
| 录像 | 已发布，`started_at` 非空 |
| 时间 | 事件绝对区间 `[started_at + start_offset_ms, started_at + end_offset_ms]` 与窗口 `[window_start, window_end)` 相交：事件起点早于 `window_end`，且事件终点不早于 `window_start`（A-09） |

不要求事件所在摄像头是某台指定摄像头。目标态按“授权摄像头”过滤录像时，只改录像范围，不改本节规则（MVP 不过滤）。

### 11.6 分组与分层

先把命中事件按 `person_id` 分组，`person_id` 为 `null` 的事件归入未知人物。

| 层 | 条件 | 说明 |
| --- | --- | --- |
| Tier A | 已知人物，且该人至少一个命中事件的复核 `status='completed'` 且 `verdict='consistent'` | 复核证据支持其在目标位置有交互 |
| Tier B | 已知人物，不满足 A | 复核为 `inconsistent`、`inconclusive`、`pending`、`running`、`failed`，或没有复核行 |
| Tier C | `person_id` 为 `null` | 单列在 `unknown_events`，不进入 `candidates` |

排序：A 在 B 前；层内按该人最后一次命中事件的结束时间倒序，相同时 `person_id` 升序。`unknown_events` 按事件结束时间倒序，相同时 `event_id` 升序。

D-03 约定：`inconsistent` 的事件不会让该人被剔除，也不会让其降到 Tier B 以下以外的位置。接口不输出任何概率分数、可疑度或责任判断。

每位候选人的字段：

| 字段 | 说明 |
| --- | --- |
| `person_id` | |
| `tier` | `A` 或 `B` |
| `event_ids` | 命中事件，按事件起点升序 |
| `first_interaction_at` / `last_interaction_at` | 命中事件起点的最小值，终点的最大值 |
| `verdicts` | 与 `event_ids` 顺序一一对应。无复核行或未完成时给 `null`，已完成给 `verdict` 值（要区分进度时用 `review_statuses`） |
| `review_statuses` | 与 `event_ids` 顺序一一对应，`pending/running/completed/failed`，无复核行为 `null` |
| `cover_available` | 档案存在且 `cover_media_status='available'` |

验收样例核对：`person-a-001` 有 `evt-1`（consistent）与 `evt-2`（inconsistent），属 Tier A，`event_ids=[evt-1, evt-2]`，`verdicts=[consistent, inconsistent]`。`evt-3` 没有人物，进入 `unknown_events`。`evt-4`（层不符）、`evt-5`（锚点前）、`evt-7`（货架不符）、`evt-8`（类型不符）、`evt-6`（起点空）都不命中。

### 11.7 响应

```json
{
  "conclusion": "candidates_found",
  "parcel": {"parcel_id": "p-1", "parcel_no": "000123456789"},
  "as_of": "2026-12-18T12:00:00.000Z",
  "anchor": {"record_id": "r-in-1", "shelf_id": "E3", "shelf_level": 3, "occurred_at": "2026-12-18T09:00:00.000Z", "operator_id": "admin-1"},
  "window": {"start": "2026-12-18T09:00:00.000Z", "end": "2026-12-18T12:00:00.000Z", "window_source": "derived", "anchor_outbound_at": null},
  "coverage": {"published_recording_count": 2, "uncovered_recording_count": 1, "matched_event_count": 3},
  "candidates": [
    {"person_id": "person-a-001", "tier": "A", "event_ids": ["evt-1", "evt-2"], "first_interaction_at": "2026-12-18T09:10:00.000Z", "last_interaction_at": "2026-12-18T09:30:00.000Z", "verdicts": ["consistent", "inconsistent"], "review_statuses": ["completed", "completed"], "cover_available": true}
  ],
  "unknown_events": {"count": 1, "items": [{"event_id": "evt-3", "recording_id": "rec-2", "start_at": "…", "end_at": "…", "review_status": "pending", "verdict": null}]},
  "note": "候选人仅表示其在该货架该层、该时间窗内有过已识别的交互，不证明其取走了目标包裹。有 1 段录像因起点时间缺失未纳入统计。"
}
```

`note` 规则：始终包含“不证明…取走目标包裹”的语义；`uncovered_recording_count > 0` 时追加未纳入说明；`no_candidates_in_coverage` 且覆盖不完整时必须提示“无命中不等于无事件”。

### 11.8 结论与 HTTP 状态

| `conclusion` | HTTP | 条件 |
| --- | --- | --- |
| `candidates_found` | 200 | `candidates` 非空 |
| `only_unknown_events` | 200 | `candidates` 为空，`unknown_events.count > 0` |
| `no_candidates_in_coverage` | 200 | 命中事件数为 0 |
| `location_incomplete` | 200 | 锚点缺层数 |
| `parcel_not_registered` | 404 | 单号未建档。错误体 `code` 取同名值 |
| `parcel_never_inbound` | 422 | 无入库流水。同上 |
| `invalid_window` | 422 | 人工窗不合法。同上 |
| `forbidden` | 403 | 目标态无权限，MVP 不产生 |

200 响应用 `conclusion` 字段，非 200 响应用统一错误结构，`code` 与上表 `conclusion` 同名。

`include_unknown_events=false` 且仅有未知事件时，结论仍为 `only_unknown_events`，`unknown_events.items` 为空数组、`count` 为真实计数。

依赖故障（数据库不可用等）返回 503，不得伪装成 `no_candidates_in_coverage`。

### 11.9 只读保证

- 整个请求使用只读事务，数据库账号对业务表也可以只授予 SELECT（目标态部署建议）。
- 不写事件、不建核查记录、不写审计业务表。请求日志只记 `request_id`、结论、覆盖计数与耗时，不记 `parcel_no` 明文和请求体内容（A-16）。
- 测试断言：执行前后所有业务表行数不变。

## 12. 错误码汇总

| `code` | HTTP | 出现位置 |
| --- | --- | --- |
| `validation_error` | 422 | 通用：字段缺失、类型、格式、未声明字段、`limit` 越界 |
| `unsupported_dimensions` | 422 | 建档 |
| `invalid_vector` | 422 | 建档：含 NaN/Inf、全零，或长度与 `dimensions` 不符 |
| `invalid_media` | 422 | 截图、帧、视频无法解码或探测 |
| `unsupported_media_type` | 415 | 媒体格式不在白名单 |
| `invalid_filename` | 422 | 文件名不安全或重名 |
| `payload_too_large` | 413 | 超过限额 |
| `person_conflict` | 409 | 建档：同 ID 内容不同 |
| `person_not_found` | 404 | 档案不存在 |
| `media_missing` | 404 | 媒体字节缺失 |
| `unsupported_schema_version` | 422 | 上报 |
| `file_set_mismatch` | 422 | 上报 |
| `frame_count_invalid` | 422 | 上报 |
| `unexpected_field_for_action` | 422 | 上报 |
| `camera_config_not_found` | 422 | 上报 |
| `shelf_not_in_config` | 422 | 上报 |
| `invalid_shelf_level` | 422 | 上报、入库 |
| `invalid_time_range` | 422 | 上报 |
| `frame_order_invalid` | 422 | 上报 |
| `person_not_enrolled` | 422 | 上报 |
| `duration_mismatch` | 422 | 上报 |
| `recording_conflict` | 409 | 上报：同 ID 内容不同 |
| `id_conflict` | 409 | 上报：事件或帧 ID 被占用 |
| `event_not_found` / `review_not_found` / `evidence_not_found` / `recording_not_found` | 404 | 读取 |
| `parcel_not_found` | 404 | 包裹读取、入库 |
| `parcel_conflict` / `parcel_no_conflict` | 409 | 包裹建档 |
| `shelf_not_found` | 422 | 入库 |
| `unexpected_field_for_record_type` | 422 | 出库传了货架或层数 |
| `record_conflict` | 409 | 入库流水同 ID 内容不同 |
| `invalid_state_transition` | 409 | 入库出库顺序不合法 |
| `parcel_not_registered` / `parcel_never_inbound` / `invalid_window` | 404 / 422 / 422 | 丢失查询 |
| `unauthenticated` / `forbidden` | 401 / 403 | 目标态鉴权 |
| `internal_error` | 500 | 未预期错误 |
| `dependency_unavailable` | 503 | 数据库、存储故障 |
## 13. 假设与待确认项（A-xx）

以下条目是需求文档没有写死、本文先行定下的口径。其中 A-01、A-04 已由你确认，其余需要你确认后才冻结。确认前实现时注意隔离这些分支。

| 编号 | 假设 | 影响范围 |
| --- | --- | --- |
| A-01 | 全部表从零设计，包括需求文档标为“既有”的 `recordings`、`events`、`evidence`、`parcels`、`parcel_records` 及摄像头配置表 | 数据库设计第 2、4 节（已确认） |
| A-02 | 配置类表（`cameras`、`camera_configs`、`shelves`、`camera_config_shelves`）没有 HTTP 写接口，由初始化脚本或运维命令维护；配置版本被引用后不可改，要改货架清单就新建版本 | 数据库设计 4.1–4.4 |
| A-03 | 准入校验分三个 scope：`service`（共享服务账号）、`admin`（管理端）、`readonly`（只读）。目标态三者凭据是否可复用同一个服务账号、如何区分，待确认；MVP 统一直通 | 第 2 节 |
| A-04 | `operator_id` 必填，取自请求体，不校验身份。启用鉴权后改取凭据主体，请求体字段忽略 | 10.4（已确认） |
| A-05 | `limit` 越界（小于 1 或大于 500）返回 422，不静默钳制；响应回显实际 `limit` | 5.3、10.3 |
| A-06 | 流水 `occurred_at` 由服务端写入，不接受客户端传入，也不支持补录历史时间。与需求 3.2“离线补录不在范围内”一致 | 10.4、数据库设计 4.12 |
| A-07 | 出库时 `shelf_id` 与 `shelf_level` 必须缺省或为 `null`，传任何值都 422 | 10.4、数据库设计 4.12 |
| A-08 | 包裹状态只允许 `pending`→入库、`in_stock`→出库、`outbound`→再次入库；`in_stock` 时再次入库返回 409，不支持移库 | 10.4、数据库设计 4.12 |
| A-09 | 事件与时间窗的相交定义：事件绝对区间 `[started_at+start_offset_ms, started_at+end_offset_ms]` 与半开窗 `[window_start, window_end)` 相交，当且仅当事件起点 `< window_end` 且事件终点 `>= window_start` | 11.5、数据库设计第 6 节 |
| A-10 | 上报清单的 `recording.started_at` 必填且非空。数据库允许为 `null` 只是为了兼容无法换算的历史或导入录像，此类录像不能通过本接口创建。未校准设备如何上报需要另定，见第 14 节 T-01 关联项 | 7.1、数据库设计 4.6 |
| A-11 | 在需求文档第 8 节接口之外补充 5 个接口：`GET /evidence/{evidence_id}/media`、`GET /recordings/{recording_id}/media`、`POST /parcels`、`GET /parcels/{parcel_id}`、`GET /parcels/{parcel_id}/records`。理由：管理端要看关键帧和视频；没有包裹建档入口就无法产生 404 之外的正常路径 | 第 8 节、第 10 节 |
| A-12 | 人工窗 `window_start` 与 `window_end` 要么都给，要么都不给，只给一个返回 422 `invalid_window` | 11.1 |
| A-13 | 人工窗优先于默认推导，不受锚点后出库的截断影响，且可以早于锚点入库时间，只校验起止本身合法且不晚于 `as_of` | 11.3 |
| A-14 | `uncovered_recording_count` 计入全部 `started_at` 为空、且配置货架清单含锚点货架的录像，不按时间过滤，因为无时间就无法判断是否落在窗内。缺点是历史未校准录像会一直计数，量大时需要额外清理或按录像创建时间近似过滤，待确认 | 11.4 |
| A-15 | 帧 `captured_at` 只校验在录像窗口内且严格递增，不校验是否落在事件 `[start_at, end_at]` 内（依 FR-E-03 原文） | 7.2、数据库设计 4.8 |
| A-16 | 丢失查询的结构化日志只记 `request_id`、结论、覆盖计数与耗时，不记 `parcel_no` 明文和请求体 | 11.9 |

### 待联调参数的当前落点（需求第 13 节）

| 编号 | 参数 | 本文当前取值 | 状态 |
| --- | --- | --- | --- |
| T-01 | 帧文件名时间戳格式 | 不解析文件名，只用清单里的 `captured_at` | 待边缘给真实样例 |
| T-02 | 向量模型名、版本、512 维 | 白名单 `[512]`，模型名与版本由请求传入并落库 | 待边缘给模型标识 |
| T-03 | 机位、配置版本、货架清单 | 配置类表从零设计，靠初始化数据录入 | 待逐机位给清单 |
| T-04 | 视频容器、编码、时长容差 | 容器与编码白名单未定，时长容差默认 1000 ms，`openapi.yaml` 暂写 `video/mp4` | 待真实片段联调 |
| T-05 | 代表截图尺寸与必传规则 | 不限制尺寸，非必传，只允许 PNG 与 JPEG | 待真实样本 |
| T-06 | 多模态端点、模型、超时 | 全部走环境变量配置，未配置时复核落 `failed` / `not_configured` | 待选型 |
| T-07 | 限额与 `limit` 口径 | 第 4.5 节为建议值 | 待压测冻结 |
| T-08 | 无鉴权部署边界与启用条件 | 只允许受信网络，禁止公网暴露特征导出 | 待部署评审 |

## 14. 追溯与下一步

| 里程碑 | 接口 | 验收锚点 |
| --- | --- | --- |
| M1 人物档案 | 第 5 节 | 需求 12.3 建档用例 |
| M2 边缘上报 | 第 6、7、8 节 | 需求 12.3 上报用例 |
| M3 多模态复核 | 第 9 节 | 需求 12.3 复核用例 |
| M4 包裹层数 | 第 10 节 | 存量流水不变、历史 `null` 读回 |
| M5 丢失收敛 | 第 11 节 | 需求 12.2 固定样例逐项断言 |

交付文件共三份，均为草案，确认 A-01 至 A-16 后再冻结：本文 `API_DESIGN.md`、`DATABASE_DESIGN.md`（表格形式，无 SQL）、`openapi.yaml`。

确认后下一步按序是：按数据库设计产出建表 DDL 与迁移脚本（001–004）、按 `openapi.yaml` 生成服务端与客户端代码骨架、实现 M1 到 M5 并逐项跑需求第 12 节验收用例。未确认前不进入实现。

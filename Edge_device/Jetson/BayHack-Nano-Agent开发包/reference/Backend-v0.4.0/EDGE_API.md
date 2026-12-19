# 边缘设备接口文档

适用于 BayHack Security 后端 v0.4.0。设备可先提交人物特征进行比对，命中后沿用返回的 `human_id`。未命中时由设备决定是否建档。未识别到人物时，设备可跳过比对和建档，用 `human_id: null` 直接上报事件。

| 用途 | 方法 | 完整路径 | 请求格式 | 成功状态码 |
| --- | --- | --- | --- | --- |
| 人物比对 | POST | `/api/v1/person-profiles/exists` | `application/json` | 200 |
| 人物建档 | POST | `/api/v1/person-profiles` | `multipart/form-data` | 201 |
| 录像与事件上报 | POST | `/api/v1/edge/recordings` | `multipart/form-data` | 201 |

## 通用约定

- **服务地址**　Docker Compose 默认使用 `http://<后端主机>:18000`。下文的路径已包含 `/api/v1`。设备端请将示例中的主机替换为可访问的后端地址。
- **鉴权**　当前无需凭据，仅限受信网络使用。
- **请求与响应**　三个接口均无路径参数和查询参数。业务参数放在请求体中，响应为 JSON。请求体中出现未声明的字段会返回 HTTP 422。
- **请求标识**　可选请求头 `X-Request-ID` 接受 1–100 个不含空格的可打印 ASCII 字符。未传或无效时后端自动生成。响应头会回传该值，便于排查问题。
- **时间**　使用 ISO 8601 UTC 时间，必须以 `Z` 结尾，小数秒最多 3 位，例如 `2026-12-18T09:10:00.000Z`。
- **编号**　`human_id`、`camera_id`、`shelf_id` 为 1–100 个字符的字符串，不能含控制字符。事件中允许 `human_id` 为 `null`。
- **特征向量**　`feature` 必须恰好包含 512 个数，逐项转换为 float32 后必须有限且不能全为零。下文的测试向量仅用于验证请求格式，实际接入时请替换为设备提取的特征。

以下 cURL 示例共用同一个服务地址变量。端口和大小限制可由部署配置调整。

```bash
export BASE_URL="http://127.0.0.1:18000"
```

## 1. 人物比对

**`POST /api/v1/person-profiles/exists`** · `application/json`

后端计算请求特征与已有档案的余弦相似度，取最高分。同分时选取内部 `id` 最小的档案。

### 请求参数

请求体默认上限为 64 KiB。

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `feature` | number[] | 是 | 设备提取的 512 维人物特征向量 |
| `similarity_threshold` | number | 是 | 余弦相似度阈值，范围为 [-1, 1]，含两端。示例值 0.85，实际由设备指定 |

<details>
<summary>展开完整请求体，可保存为 <code>exists.json</code>（含 512 维测试向量）</summary>

```json
{
  "feature": [
    1,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0
  ],
  "similarity_threshold": 0.85
}
```

</details>

```bash
curl "$BASE_URL/api/v1/person-profiles/exists" \
  -H 'Content-Type: application/json' \
  --data-binary @exists.json
```

### 响应数据 · HTTP 200

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `exists` | boolean | 最高相似度大于或等于阈值时为 `true` |
| `human_id` | string 或 null | 命中的人物编号，未命中时为 `null` |
| `similarity` | number 或 null | 最高余弦相似度。低于阈值时仍返回最高分，档案库为空时返回 `null` |
| `similarity_threshold` | number | 回显请求中的阈值 |
| `metric` | string | 固定为 `cosine` |

**命中档案**

```json
{
  "exists": true,
  "human_id": "person-a-001",
  "similarity": 0.9234,
  "similarity_threshold": 0.85,
  "metric": "cosine"
}
```

**未达到阈值**

```json
{
  "exists": false,
  "human_id": null,
  "similarity": 0.62,
  "similarity_threshold": 0.85,
  "metric": "cosine"
}
```

**档案库为空**

```json
{
  "exists": false,
  "human_id": null,
  "similarity": null,
  "similarity_threshold": 0.85,
  "metric": "cosine"
}
```

## 2. 人物建档

**`POST /api/v1/person-profiles`** · `multipart/form-data`

设备生成唯一的 `human_id` 并提交人物档案。相同特征可以对应不同编号，后端仅按 `human_id` 检查建档冲突。

### 请求参数

| 表单字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `profile` | application/json | 是 | 人物档案 JSON 对象，默认上限 64 KiB |
| `cover` | 文件 | 否 | 代表截图，须为可解码的 PNG 或 JPEG，默认上限 5 MiB |

**`profile` 对象**

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `human_id` | string | 是 | 设备生成的唯一人物编号 |
| `feature` | number[] | 是 | 512 维人物特征向量 |
| `first_seen_at` | string | 是 | 首次看到该人物的 UTC 时间 |

<details>
<summary>展开完整的 <code>profile.json</code>（含 512 维测试向量）</summary>

```json
{
  "human_id": "person-a-001",
  "feature": [
    1,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
    0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0
  ],
  "first_seen_at": "2026-12-18T09:10:00.000Z"
}
```

</details>

```bash
curl "$BASE_URL/api/v1/person-profiles" \
  -F 'profile=@profile.json;type=application/json' \
  -F 'cover=@cover.jpg;type=image/jpeg'
```

无截图时省略 `cover` 部分。

### 响应数据 · HTTP 201

```json
{
  "id": 1,
  "human_id": "person-a-001",
  "first_seen_at": "2026-12-18T09:10:00.000Z",
  "cover_available": true
}
```

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | integer | 后端生成的档案主键 |
| `human_id` | string | 人物编号，后续事件上报使用此字段 |
| `first_seen_at` | string | 首次出现时间，返回毫秒精度 |
| `cover_available` | boolean | 已保存截图时为 `true`，未上传时为 `false` |

重复提交已有的 `human_id` 返回 HTTP 409，错误码为 `person_conflict`。响应中不返回特征向量。

## 3. 录像与事件上报

**`POST /api/v1/edge/recordings`** · `multipart/form-data`

每次请求上传一段视频和一个事件。**当前上报接口不支持幂等去重**，超时后直接重传可能生成重复记录。复用 `X-Request-ID` 也不会去重。

### 请求参数

| 表单字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `manifest` | application/json | 是 | 清单，含 `recording`、`event` 和按动作要求提供的 `action_detail`，默认上限 2 MiB |
| `files` | 文件，可重复 | 是 | 每个文件都使用同一字段名 `files`，合计默认上限 64 MiB |

| `event.action` | 含义 | `manifest.action_detail` | 上传文件 |
| --- | --- | --- | --- |
| `in` | 进入 | 省略或传 `null` | 1 个视频 |
| `out` | 离开 | 省略或传 `null` | 1 个视频 |
| `interaction` | 货架交互 | 必填对象 | 1 个视频和恰好 5 张 PNG/JPEG 关键帧 |

**`manifest` 中的录像和事件**

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `recording.started_at` | string | 是 | 录像开始时间 |
| `recording.ended_at` | string | 是 | 录像结束时间，必须晚于录像开始时间 |
| `recording.file_name` | string | 是 | 视频文件名，须与实际上传的文件名一致 |
| `event.human_id` | string 或 null | 是 | 键必须存在。非空时人物必须已建档，未识别到人物传 `null` |
| `event.action` | string | 是 | `in`、`out` 或 `interaction` |
| `event.camera_id` | string | 是 | 摄像头编号 |
| `event.started_at` | string | 是 | 事件开始时间，不早于录像开始时间 |
| `event.ended_at` | string | 是 | 不早于事件开始时间，不晚于录像结束时间 |

**`manifest.action_detail` 中的字段**（仅 `interaction` 时必填）

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `shelf_id` | string | 是 | 货架编号，例如 `E3` |
| `levels` | integer | 是 | 自下而上的层号，取 1–20 的整数 |
| `images` | object[] | 是 | 恰好 5 项，按拍摄时间排列 |
| `images[].file_name` | string | 是 | 关键帧图片文件名 |
| `images[].captured_at` | string | 是 | 帧拍摄时间，须在录像时间范围内，且按数组顺序严格递增 |

视频须能通过 `ffprobe` 读出正时长。文件名与清单一一对应，每个文件名最长 255 个字符，不能重复、含目录分隔符、连续两个点或控制字符，也不能是单独的点。

### 请求示例 A · 进入或离开

将以下清单保存为 `manifest.json`。示例为未识别人物进入，离开时将 `action` 改为 `out`。

```json
{
  "recording": {
    "started_at": "2026-12-18T09:10:00.000Z",
    "ended_at": "2026-12-18T09:10:10.000Z",
    "file_name": "source.mp4"
  },
  "event": {
    "human_id": null,
    "action": "in",
    "camera_id": "cam-01",
    "started_at": "2026-12-18T09:10:01.000Z",
    "ended_at": "2026-12-18T09:10:09.000Z"
  }
}
```

```bash
curl "$BASE_URL/api/v1/edge/recordings" \
  -F 'manifest=@manifest.json;type=application/json' \
  -F 'files=@source.mp4;type=video/mp4'
```

### 请求示例 B · 货架交互

假设 `person-a-001` 已建档。将以下清单保存为 `interaction.json`，并在同一请求中上传视频和 5 张图片。`action_detail` 与 `event` 位于同一层级。

```json
{
  "recording": {
    "started_at": "2026-12-18T09:10:00.000Z",
    "ended_at": "2026-12-18T09:10:10.000Z",
    "file_name": "source.mp4"
  },
  "event": {
    "human_id": "person-a-001",
    "action": "interaction",
    "camera_id": "cam-01",
    "started_at": "2026-12-18T09:10:01.000Z",
    "ended_at": "2026-12-18T09:10:09.000Z"
  },
  "action_detail": {
    "shelf_id": "E3",
    "levels": 3,
    "images": [
      {"file_name": "f1.jpg", "captured_at": "2026-12-18T09:10:01.000Z"},
      {"file_name": "f2.jpg", "captured_at": "2026-12-18T09:10:03.000Z"},
      {"file_name": "f3.jpg", "captured_at": "2026-12-18T09:10:05.000Z"},
      {"file_name": "f4.jpg", "captured_at": "2026-12-18T09:10:07.000Z"},
      {"file_name": "f5.jpg", "captured_at": "2026-12-18T09:10:09.000Z"}
    ]
  }
}
```

```bash
curl "$BASE_URL/api/v1/edge/recordings" \
  -F 'manifest=@interaction.json;type=application/json' \
  -F 'files=@source.mp4;type=video/mp4' \
  -F 'files=@f1.jpg;type=image/jpeg' \
  -F 'files=@f2.jpg;type=image/jpeg' \
  -F 'files=@f3.jpg;type=image/jpeg' \
  -F 'files=@f4.jpg;type=image/jpeg' \
  -F 'files=@f5.jpg;type=image/jpeg'
```

### 响应数据 · HTTP 201

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `recording_id` | integer | 后端生成的录像 ID |
| `event_id` | integer | 后端生成的事件 ID |
| `action` | string | 本次上报的动作 |
| `action_detail_ids` | integer[] | `in` 和 `out` 返回空数组，`interaction` 返回按帧序排列的 5 个动作详情 ID |

**进入**

```json
{
  "recording_id": 11,
  "event_id": 21,
  "action": "in",
  "action_detail_ids": []
}
```

**货架交互**

```json
{
  "recording_id": 13,
  "event_id": 23,
  "action": "interaction",
  "action_detail_ids": [31, 32, 33, 34, 35]
}
```

## 4. 通用错误响应

设备按 `code` 判断错误类型，用 `request_id` 关联请求。`message` 为可读说明，`details` 为可选数组，列出具体字段及原因。

**示例 · HTTP 422**

```json
{
  "code": "person_not_enrolled",
  "message": "human_id is not enrolled: person-a-001",
  "request_id": "edge-001",
  "details": [
    {"field": "event.human_id", "reason": "not_enrolled"}
  ]
}
```

| HTTP | code | 含义 |
| --- | --- | --- |
| 409 | `person_conflict` | 建档时人物编号已存在 |
| 413 | `payload_too_large` | 请求体、JSON 部分或文件超过限制 |
| 415 | `unsupported_media_type` | 图片格式不受支持 |
| 422 | `validation_error` | 字段缺失、存在未知字段、类型或取值不合法 |
| 422 | `invalid_vector` | 向量维度错误、包含非有限值或全为零 |
| 422 | `person_not_enrolled` | 上报的人物编号尚未建档 |
| 422 | `invalid_time_range` | 时间倒置，或事件、帧时间超出录像范围 |
| 422 | `frame_order_invalid` | 帧拍摄时间未严格递增 |
| 422 | `action_detail_image_count_invalid` | 货架交互缺少动作详情，或关键帧数不为 5 |
| 422 | `unexpected_field_for_action` | 进入或离开时携带了非空的动作详情 |
| 422 | `invalid_filename` | 文件名不合法或上传文件重名 |
| 422 | `file_set_mismatch` | 上传文件与清单不一致 |
| 422 | `invalid_media` | 图片无法解码，或视频无法探测出有效时长 |
| 500 | `internal_error` | 后端内部错误 |
| 503 | `dependency_unavailable` | 数据库、存储或其他依赖不可用。人物比对失败时不能据此判断为未命中 |

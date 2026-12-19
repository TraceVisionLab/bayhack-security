# 接口文档 v0.3（草案）

> 状态：草案，待确认。依据：`bayhack_table.xlsx` 与 `DATABASE_DESIGN.md`。
> 配套文档：`DATABASE_DESIGN.md`（表设计）、`openapi.yaml`（机器可读契约）。三者冲突时先修正文档再实现。
> 本版仅提供 3 个接口：人物建档、人物存在性判断、事件上报。

## 1. 接口清单

| 接口 | 调用方 | 用途 |
| --- | --- | --- |
| `POST /person-profiles` | 边缘设备 | 人物建档，保存 512 维特征与可选代表截图 |
| `POST /person-profiles/exists` | 边缘设备 | 提交探针特征向量与相似度阈值，后端判断是否存在相似人物档案 |
| `POST /edge/recordings` | 边缘设备 | 上报一段录像、一个事件；仅 `interaction` 同时上报动作详情（货架、层数、5 张关键帧图片） |

## 2. 通用约定

| 项 | 约定 |
| --- | --- |
| 前缀 | `/api/v1` |
| 数据格式 | JSON 接口用 `application/json; charset=utf-8`；上传接口用 `multipart/form-data` |
| 时间 | ISO 8601 UTC，必须以 `Z` 结尾，小数秒最多 3 位。响应固定输出毫秒，如 `2026-12-18T09:10:00.000Z`。其他写法返回 422 |
| `human_id` | 边缘生成的唯一字符串，1–100 字符、无控制字符 |
| `camera_id`、`shelf_id` | 文本编号，1–100 字符、无控制字符；无主表，仅校验格式 |
| 层数 | 整数 1–20，自下而上；`levels` 只出现在动作详情中 |
| 未知 | 用 `null`，不用默认值 |
| 请求关联 | 请求头 `X-Request-ID` 可选，缺省由服务端生成；响应头与错误体回传同一值 |
| 鉴权 | MVP 不鉴权，全部接口经统一准入校验点直通。存在性判断会返回命中的 `human_id`，未启用鉴权时只允许部署在受信网络，禁止暴露到公网 |

通用校验：请求体出现未声明字段返回 422；字符串不 trim、不改大小写；布尔值不算整数，浮点数不算整数。

限额（可配置，联调后冻结）：

| 配置 | 默认 | 超限 |
| --- | --- | --- |
| JSON 请求体（建档 `profile`、存在性判断请求） | 64 KiB | 413 `payload_too_large` |
| 代表截图 | 5 MiB | 413 `payload_too_large` |
| 上报清单 `manifest` | 2 MiB | 413 `payload_too_large` |
| 上报媒体合计 | 64 MiB | 413 `payload_too_large` |

媒体校验（先校验后落盘，失败不留文件）：

| 对象 | 校验 | 失败 |
| --- | --- | --- |
| 代表截图、关键帧图片 | 真实解码成功；只允许 PNG、JPEG（以解码结果为准，不信客户端类型与扩展名）；宽高大于 0 | 解码失败 422 `invalid_media`；格式不在白名单 415 `unsupported_media_type` |
| 视频 | `ffprobe` 可读出时长；容器/编码白名单待联调确认 | 不可探测 422 `invalid_media`；不在白名单 415 |
| 文件名 | 安全 basename：无 `/`、`\`、`..`、控制字符，≤255 字符；同请求不重名 | 422 `invalid_filename` |

错误响应：

```json
{
  "code": "validation_error",
  "message": "similarity_threshold 必须在 -1 到 1 之间",
  "request_id": "7f9c2b1e-0a54-4c1e-9d2e-3f1b6a1c0001",
  "details": [{"field": "similarity_threshold", "reason": "out_of_range"}]
}
```

`code` 为稳定机器码，调用方只依赖它；`message` 给人看；`details` 可选。错误响应与日志不得包含特征向量值、密钥；日志只记 `code`、`request_id` 与耗时。

| 状态码 | 用法 |
| --- | --- |
| 200 | 存在性判断成功 |
| 201 | 建档、上报新建成功 |
| 401 / 403 | 目标态鉴权失败（MVP 不产生） |
| 409 | 建档时 `human_id` 已存在 |
| 413 | 超过限额 |
| 415 | 媒体格式不在允许列表 |
| 422 | 校验失败 |
| 500 / 503 | `internal_error` / `dependency_unavailable`，故障不得伪装为判断结果 |

## 3. 人物建档

### 3.1 `POST /person-profiles`

`multipart/form-data`：

| 部分 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `profile` | `application/json` | 是 | 字段见下表 |
| `cover` | 文件，PNG 或 JPEG | 否 | 代表截图，存为 `person_profiles.cover_path` |

`profile` 字段：

| 字段 | 类型 | 必填 | 规则 |
| --- | --- | --- | --- |
| `human_id` | string | 是 | 唯一字符串，1–100 字符、无控制字符 |
| `feature` | number[] | 是 | 恰好 512 个数；逐值转 float32 后必须有限（非 NaN、非 Inf），且不得全为零 |
| `first_seen_at` | 时间 | 是 | 首次看到该人的时间 |

处理顺序：校验字段与向量 → 解码截图 → `human_id` 已存在返回 409 `person_conflict` → 存截图、插入人物档案，返回 201。不同 `human_id`、相同特征允许各自建档；本接口不做特征重复兜底。

响应 201：

```json
{
  "id": 1,
  "human_id": "person-a-001",
  "first_seen_at": "2026-12-18T08:00:00.000Z",
  "cover_available": true
}
```

响应不回显特征向量。

## 4. 人物存在性判断

### 4.1 `POST /person-profiles/exists`

用探针特征向量与相似度阈值判断是否存在人物档案。本版按**余弦相似度**计算（待确认，见第 7 节）：

```text
similarity(a, b) = dot(a, b) / (||a|| * ||b||)
```

请求体：

| 字段 | 类型 | 必填 | 规则 |
| --- | --- | --- | --- |
| `feature` | number[] | 是 | 恰好 512 个数；逐值转 float32 后必须有限（非 NaN、非 Inf），且不得全为零 |
| `similarity_threshold` | number | 是 | 余弦相似度阈值，范围 -1 到 1（含两端） |

```json
{
  "feature": [0.0123, "…共 512 个数"],
  "similarity_threshold": 0.85
}
```

判定规则：

1. 对请求特征与人物档案表中每条 `feature` 计算余弦相似度，取最大值；同分时取自增 `id` 最小的一条。
2. 最大值 `>= similarity_threshold` 时 `exists=true`，`human_id` 为该条档案的 `human_id`。
3. 最大值 `< similarity_threshold` 时 `exists=false`，`human_id=null`，但 `similarity` 仍返回已算出的最大值。
4. 人物档案表为空时 `exists=false`，`human_id=null`，`similarity=null`。

响应 200：

```json
{
  "exists": true,
  "human_id": "person-a-001",
  "similarity": 0.9234,
  "similarity_threshold": 0.85,
  "metric": "cosine"
}
```

校验失败：字段缺失、类型不符、出现未声明字段返回 422 `validation_error`；向量长度不是 512、含 NaN/Inf 或全为零返回 422 `invalid_vector`；阈值不在 -1 到 1 返回 422 `validation_error`。

说明：当前表无向量索引，本接口按全部档案逐一计算，不分页、不设返回条数参数。阈值未达标只表示现有档案中无足够相似者，不能据此认定是新人，是否建档由边缘策略决定。

## 5. 事件上报

### 5.1 `POST /edge/recordings`

一次上报一段录像与一个事件；仅 `interaction` 同时上报动作详情。`multipart/form-data`：

| 部分 | 类型 | 说明 |
| --- | --- | --- |
| `manifest` | `application/json` | 清单，见下表，≤2 MiB |
| `files` | 文件，可重复 | 按文件名与清单对应：1 个视频；`interaction` 另有动作详情的 5 张图片 |

清单结构：

| 字段 | 类型 | 必填 | 规则 |
| --- | --- | --- | --- |
| `recording.started_at` | 时间 | 是 | 录像片段第一帧时间 |
| `recording.ended_at` | 时间 | 是 | 录像片段最后一帧时间；必须晚于 `recording.started_at` |
| `recording.file_name` | string | 是 | 视频文件名，安全 basename |
| `event.human_id` | string 或 null | 是（键必须出现） | 非空时必须已建档；未识别到人物传 `null` |
| `event.action` | string | 是 | `in` / `out` / `interaction` |
| `event.camera_id` | string | 是 | 看守摄像头编号 |
| `event.started_at` | 时间 | 是 | 动作开始时间；不得早于 `recording.started_at` |
| `event.ended_at` | 时间 | 是 | 动作结束时间；不得晚于 `event.started_at`，不得晚于 `recording.ended_at` |
| `action_detail` | object 或 null | 仅 `interaction` 必填对象 | `in` / `out` 必须缺省或为 `null` |
| `action_detail.shelf_id` | string | `interaction` 必填 | 货架编号 |
| `action_detail.levels` | integer | `interaction` 必填 | 1–20，自下而上 |
| `action_detail.images` | array | `interaction` 必填，恰好 5 项 | 每项 `{"file_name": "...", "captured_at": "..."}`；`captured_at` 为帧绝对时间，须在录像窗口内且严格递增，数组顺序即帧序 1–5 |

`interaction` 示例（`action_detail` 节略为 2 张，实际必须 5 张）：

```json
{
  "recording": {"started_at": "2026-12-18T09:05:00.000Z", "ended_at": "2026-12-18T09:15:00.000Z", "file_name": "source.mp4"},
  "event": {"human_id": "person-a-001", "action": "interaction", "camera_id": "door-cam-1", "started_at": "2026-12-18T09:10:00.000Z", "ended_at": "2026-12-18T09:12:00.000Z"},
  "action_detail": {
    "shelf_id": "E3",
    "levels": 3,
    "images": [
      {"file_name": "f1.jpg", "captured_at": "2026-12-18T09:10:00.000Z"},
      {"file_name": "f2.jpg", "captured_at": "2026-12-18T09:10:03.000Z"}
    ]
  }
}
```

校验（写库前全查）：

| 规则 | 失败码 |
| --- | --- |
| JSON 非法、缺必填、未声明字段、类型不符 | 422 `validation_error` |
| 文件集合与清单不一致（缺、多、重名） | 422 `file_set_mismatch` |
| `interaction` 缺 `action_detail`，或其 `images` 不是恰好 5 项 | 422 `action_detail_image_count_invalid` |
| `in` / `out` 带 `action_detail` | 422 `unexpected_field_for_action` |
| 时间倒置，或事件、帧时间超出录像窗口 | 422 `invalid_time_range` |
| 帧 `captured_at` 未严格递增 | 422 `frame_order_invalid` |
| `human_id` 非空但未建档 | 422 `person_not_enrolled` |
| 媒体不合格 | 见第 2 节媒体校验 |

落库：单事务写 1 行 `recordings`、1 行 `events`（`recording_id` 非空唯一，指向刚写入的录像行）；`interaction` 再写 5 行 `action_details`（同一 `shelf_id`、`levels`，`image_path` 按各帧 `captured_at` 生成时间戳存储键 `action-details/{event_id}/{YYYYMMDDTHHmmssfffZ}.{ext}`）。录像与事件成对写入、不能为空；任一步失败整包回滚并清理暂存文件。

已知边界：本版无业务 ID 入库与幂等比较，同一段录像重复上报会产生重复行，边缘重试前应避免重复发送。

响应 201：

```json
{
  "recording_id": 11,
  "event_id": 21,
  "action": "interaction",
  "action_detail_ids": [31, 32, 33, 34, 35]
}
```

`in` / `out` 时 `action_detail_ids` 为 `[]`。

## 6. 错误码汇总

| `code` | HTTP | 位置 |
| --- | --- | --- |
| `validation_error` | 422 | 通用字段、格式、阈值范围 |
| `invalid_vector` | 422 | 建档、存在性判断：长度非 512、NaN/Inf、全零 |
| `invalid_media` | 422 | 图片不可解码、视频不可探测 |
| `unsupported_media_type` | 415 | 媒体不在白名单 |
| `invalid_filename` | 422 | 文件名不安全或重名 |
| `payload_too_large` | 413 | 超过限额 |
| `person_conflict` | 409 | 建档：`human_id` 已存在 |
| `person_not_enrolled` | 422 | 上报人物未建档 |
| `file_set_mismatch` | 422 | 上报文件集合不一致 |
| `action_detail_image_count_invalid` | 422 | `interaction` 动作详情图片数不是 5，或缺动作详情 |
| `unexpected_field_for_action` | 422 | `in` / `out` 带动作详情 |
| `invalid_time_range` | 422 | 时间倒置或越界 |
| `frame_order_invalid` | 422 | 帧 `captured_at` 未严格递增 |
| `unauthenticated` / `forbidden` | 401 / 403 | 目标态鉴权（MVP 不产生） |
| `internal_error` / `dependency_unavailable` | 500 / 503 | 服务故障；不得伪装为 `exists=false` |

## 7. 待确认项

| 编号 | 事项 |
| --- | --- |
| C-01 | 相似度度量采用余弦相似度，阈值范围 -1 到 1，达到阈值含等号；若实际特征应使用欧氏距离或其他度量，需改请求字段与判定公式 |
| C-02 | 同分多条档案时返回自增 `id` 最小者；未达阈值仍返回最高相似度，是否接受 |
| C-03 | 存在性判断按全部档案逐一计算，无向量索引；档案量增长后的性能目标待定 |
| C-04 | 视频容器/编码白名单与时长容差待联调，本版只要求可探测 |
| C-05 | 代表截图尺寸限制与是否必传待样本确认，本版不限制尺寸、非必传 |
| C-06 | 上报无幂等、重复上报产生重复行，是否接受（沿用 B-03） |

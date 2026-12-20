# 前端接口文档（Agent 对话 + 视频 + 3D 孪生）
> 事件原始字段仍来自四张核心表。迁移 005 的视频分析结果仅在事件详情单独展示，见 3.2。数据定义见 [数据库设计](../Backend/docs/DATABASE_DESIGN.md)。

## 1. 总览
### 1.1 Base URL 与通用约定
| 项 | 约定 |
| --- | --- |
| Base URL | `/api/v1`（下文路径省略此前缀；开发环境由前端代理或服务设置指向后端） |
| 鉴权 | MVP 不鉴权，只允许部署在受信网络，禁止暴露到公网；前端可不带任何凭据 |
| 时间 | ISO 8601 UTC、毫秒、`Z` 结尾，如 `2026-12-18T09:10:00.000Z`；未知用 `null`，不用默认值 |
| 标识 | 主键 `id` 为自增整数、JSON 中是 number；`human_id` 为边缘生成的唯一字符串（1–100 字符） |
| 层数与动作 | `levels` 为整数 1–20、自下而上；`action` 枚举只有 `in` / `out` / `interaction` |
| 请求关联 | 请求头 `X-Request-ID` 可选，缺省由服务端生成；响应头与错误体 `request_id` 回传同一值 |
| 错误体 | 沿用 `API_DESIGN.md` 第 2、6 节：`{"code","message","request_id","details"?}`，`code` 为稳定机器码 |
| 状态码 | 200 成功、404 不存在、413 超限、415 类型不支持、416 Range 不合法、422 校验失败、500 `internal_error`、503 `dependency_unavailable` |

本版仅新增三个错误码：`not_found`（404，行级资源不存在，与媒体缺失区分）、`media_missing`（404，行存在但私有存储中无对应字节）、`range_not_satisfiable`（416，Range 不合法）。请求出现未声明字段返回 422 `validation_error`；字符串不 trim、不改大小写。

### 1.2 分页（全文唯一口径：游标分页）
参数 `cursor`（原样回传上页 `next_cursor`，不传为第一页）、`limit`（默认 20、上限 100）；按主键 `id` 倒序（`id` 随写入单调递增，倒序即近似时间倒序），筛选在排序前生效。响应 `{"items":[...],"next_cursor":"<最后一条 id>"}`，无下一页时 `next_cursor=null`；`cursor` 非整数或为负返回 422，前端不得自行拼 cursor。

### 1.3 接口清单
已有边缘接口（前端不用）：`POST /person-profiles`（人物建档）、`POST /person-profiles/exists`（存在性判断）、`POST /edge/recordings`（录像+事件+关键帧上报）。
本次新增前端接口（`human_id` 入路径时按 URL 规则百分号编码）：

| 方法 + 路径 | 用途 | 调用页面 |
| --- | --- | --- |
| `GET /events` | 事件列表（筛选 + 游标分页） | 首页、事件列表、实时预览降级 |
| `GET /events/{event_id}` | 事件、录像、关键帧、人物封面可用性与可空的视频分析 | 事件详情、孪生深链、AI 追溯证据卡 |
| `GET /person-profiles` | 人物列表（不含特征向量） | 首页人物区、我的 |
| `GET /person-profiles/{human_id}` | 人物详情：档案 + 最近事件派生信息 | 事件详情人物入口、AI 追溯 |
| `GET /home/summary` | 首页汇总：计数聚合 + 最近事件 | 首页 |
| `GET /recordings/{recording_id}/media` | 录像播放（支持 Range） | 事件详情、实时预览降级、证据卡跳转 |
| `GET /events/{event_id}/action-details/{action_detail_id}/media` | 关键帧图片 | 事件详情、AI 追溯证据卡 |
| `GET /person-profiles/{human_id}/cover/media` | 人物封面图片 | 事件详情、孪生、人物列表 |
| `POST /agent/chat` | Agent 对话（SSE 流式） | AI 追溯 |
| `GET /twin/snapshot` | 孪生快照：派生在场、近期交互、摄像头清单 | 3D 孪生、首页 |
| `GET /twin/events` | 孪生增量事件（轮询用） | 3D 孪生 |
| `POST /parcels/scan-records` | 快递员扫码上报：入库登记单号/取件码/货架号/层号（自动建档），出库只报单号；`client_record_id` 幂等 | 快递员扫码端/管理端 |
| `GET /parcels/{parcel_no}` | 单号查询：派生状态、当前位置（货架+层号）、取件码与升序流水 | 包裹查询 |
| `POST /parcels/lost-search` | 丢失收敛（纯只读）：锚点窗口内已知人物候选 + 未知事件单列 + 覆盖计数 | 丢失追踪（候选不作责任结论） |

## 2. 字段字典
### 2.1 持久化字段映射（API 字段名与列名一致；「可空」指可为 null）

`person_profiles` 人物档案表：

| API 字段 | 类型 | 可空 | 来源列 | 说明 |
| --- | --- | --- | --- | --- |
| `id` | number（整数） | 否 | `person_profiles.id` | 自增主键 |
| `human_id` | string | 否 | `person_profiles.human_id` | 唯一字符串，业务标识 |
| `feature` | — | — | `person_profiles.feature` | **永不返回**（见 2.3） |
| `cover_path` | — | — | `person_profiles.cover_path` | **永不原样返回**，只返回可用性与媒体 URL |
| `first_seen_at` | string（时间） | 是 | `person_profiles.first_seen_at` | 建档时间 |

`events` 事件表：

| API 字段 | 类型 | 可空 | 来源列 | 说明 |
| --- | --- | --- | --- | --- |
| `id` | number（整数） | 否 | `events.id` | 自增主键 |
| `human_id` | string \| null | 是 | `events.human_id` | 外键；为 null 表示未识别到人物 |
| `action` | string 枚举 | 否 | `events.action` | 仅 `in` / `out` / `interaction` |
| `camera_id` | string \| null | 是 | `events.camera_id` | 纯文本编号，无主表 |
| `started_at` | string（时间）\| null | 是 | `events.started_at` | 动作开始的绝对时间 |
| `ended_at` | string（时间）\| null | 是 | `events.ended_at` | 动作结束的绝对时间 |
| `recording_id` | number（整数） | 否 | `events.recording_id` | 所属录像，事件必有录像 |

`action_details` 动作详情表（仅 `interaction` 有行，每事件恰好 5 行，5 行内 `shelf_id`/`levels` 取值相同）：

| API 字段 | 类型 | 可空 | 来源列 | 说明 |
| --- | --- | --- | --- | --- |
| `id` | number（整数） | 否 | `action_details.id` | 自增主键 |
| `event_id` | number（整数） | 否 | `action_details.event_id` | 所属事件 |
| `shelf_id` | integer \| null | 是 | `action_details.shelf_id` | 货架编号，正整数 1–2147483647 |
| `levels` | number（整数）\| null | 是 | `action_details.levels` | 1–20，自下而上 |
| `image_path` | — | — | `action_details.image_path` | **永不原样返回**，只返回帧图片 URL |

`recordings` 录像表：

| API 字段 | 类型 | 可空 | 来源列 | 说明 |
| --- | --- | --- | --- | --- |
| `id` | number（整数） | 否 | `recordings.id` | 自增主键 |
| `started_at` | string（时间）\| null | 是 | `recordings.started_at` | 片段第一帧时间 |
| `ended_at` | string（时间）\| null | 是 | `recordings.ended_at` | 片段最后一帧时间 |
| `human_id` | string \| null | 是 | `recordings.human_id` | 与所属事件同值 |
| `action` | string 枚举 \| null | 是 | `recordings.action` | 与所属事件同值，可空 |
| `file_path` | — | — | `recordings.file_path` | **永不原样返回**，只返回播放 URL |

关联字段（非计算，注明来源表）：事件列表项与详情的 `shelf_id`、`levels` 来自事件级列，缺失时回退到同事件的首条 `action_details` 行；`in`/`out` 无动作详情行，二者为 `null`。

### 2.2 计算字段（逐个给公式）
| 计算字段 | 公式或来源 | 为空条件 |
| --- | --- | --- |
| `duration_ms`（事件/录像） | `ended_at − started_at` 的毫秒整数 | 任一时间为 null 时为 null |
| `offset_seconds` | `(events.started_at − recordings.started_at) / 1000`（秒），事件详情中挂在 `recording` 对象上 | 任一 `started_at` 为 null 时为 null |
| `frame_index` | 同事件内按 `action_details.id` 升序的序号 1–5 | 恒非空 |
| `captured_at`（帧时间，派生） | 从帧 `image_path` 文件名时间戳段解析：键模板 `action-details/{event_id}/{YYYYMMDDTHHmmssfffZ}.{ext}`，按 UTC 紧凑格式转回 ISO 8601（毫秒恒 3 位） | 路径为空或时间戳段无法解析时为 null，不猜测 |
| `frame_offset_seconds` | `(captured_at − recordings.started_at) / 1000` | `captured_at` 或录像 `started_at` 为 null 时为 null |
| `cover_available` / `cover_url` | `cover_path` 非空为 true 并给出封面媒体路径，否则 false / null | 恒有布尔值 |
| `image_available` / `image_url` | `image_path` 非空为 true 并给出关键帧媒体路径，否则 false / null | 恒有布尔值 |
| `media_available` / `media_url` | `file_path` 非空为 true 并给出录像媒体路径，否则 false / null | 恒有布尔值 |
| `latest_event_id`、`latest_action`、`latest_started_at`（人物） | 该 `human_id` 在 `events` 中 `id` 最大一行的派生值 | 无事件时均为 null |
| `event_count`（人物） | `events` 中该 `human_id` 的行数 | 无事件时为 0 |
| `presence`（在场派生，见第 6 节） | 最近一条 `in`/`out` 决定：`in`→`present`、`out`→`absent`、无 `in`/`out`→`unknown` | 见第 6 节口径 |
| `in_count`、`out_count`、`interaction_count`、`total_count` | 窗口内按 `events.action` 分组计数（见 3.4） | 恒为整数，可为 0 |
| `data_updated_at`、`latest_event_at`、`latest_event_id`（孪生/汇总） | `events.started_at` 最大值（忽略 null）/ `events.id` 最大值 | 表空或全 null 时为 null |
| `next_after_id` | 本次增量返回事件 id 的最大值；无返回时原样回显入参 `after_id` | 恒为整数 |
| `generated_at` | 服务端生成本次响应的 UTC 时间（汇总、快照） | 恒非空 |

### 2.3 媒体 URL 口径与永不返回的字段
三个 `*_path` 均为私有存储键，永远不出现在任何响应中；前端只拿到带 `/api/v1` 前缀的媒体接口路径（清单见 1.3、第 4 节），使用时只拼域名、不要再拼 Base URL。路径为 `null` 时前端不发请求、显示占位；路径非空但请求 404 `media_missing` 时按媒体缺失占位。`person_profiles.feature`（512 维向量）永不出现在任何前端响应、错误体与日志中。

## 3. 事件与人物查询接口（只读）
### 3.1 事件列表 `GET /events`
筛选参数只用表内字段（未声明参数 422）：`human_id`（`events.human_id` 精确匹配）、`action`（枚举，非法值 422）、`camera_id`（精确匹配）、`shelf_id`（ASCII 十进制正整数，仅命中 interaction）、`levels`（-1 或 1–20，关联筛选，可与 `shelf_id` 独立使用）、`time_from`（含，`started_at >=`）、`time_to`（不含，`<`，且须大于 `time_from` 否则 422）、`recording_id`（精确匹配），另加 1.2 的 `cursor`/`limit`。响应 `{"items":[...],"next_cursor":...}`，列表项为 `id`、`human_id`、`action`、`camera_id`、`started_at`、`ended_at`、`recording_id`、`shelf_id`、`levels`、`duration_ms`：
```json
{
  "items": [
    {
      "id": 21,
      "human_id": "person-a-001",
      "action": "interaction",
      "camera_id": "shelf-cam-1",
      "started_at": "2026-12-18T09:10:00.000Z",
      "ended_at": "2026-12-18T09:12:00.000Z",
      "recording_id": 11,
      "shelf_id": 3,
      "levels": 3,
      "duration_ms": 120000
    }
  ],
  "next_cursor": "21"
}
```
### 3.2 事件详情 `GET /events/{event_id}`
一次返回事件 + 所属录像 + interaction 时按 `action_details.id` 升序的 5 张关键帧 + 人物封面可用性；不存在 404 `not_found`。`in`/`out` 时 `frames` 为 `[]`；`human_id` 为 null 时 `person` 为 null；帧或封面不可用时对应 `*_available=false`、`*.url=null`。
```json
{
  "event": {
    "id": 21, "human_id": "person-a-001", "action": "interaction",
    "camera_id": "shelf-cam-1",
    "started_at": "2026-12-18T09:10:00.000Z", "ended_at": "2026-12-18T09:12:00.000Z",
    "recording_id": 11, "shelf_id": 3, "levels": 3, "duration_ms": 120000
  },
  "recording": {
    "id": 11,
    "started_at": "2026-12-18T09:05:00.000Z", "ended_at": "2026-12-18T09:15:00.000Z",
    "human_id": "person-a-001", "action": "interaction",
    "duration_ms": 600000, "media_available": true,
    "media_url": "/api/v1/recordings/11/media", "offset_seconds": 300
  },
  "frames": [
    {
      "id": 31, "event_id": 21, "frame_index": 1, "shelf_id": 3, "levels": 3,
      "captured_at": "2026-12-18T09:10:00.000Z", "frame_offset_seconds": 300,
      "image_available": true,
      "image_url": "/api/v1/events/21/action-details/31/media"
    }
  ],
  "video_analysis": null,
  "person": {
    "human_id": "person-a-001", "cover_available": true,
    "cover_url": "/api/v1/person-profiles/person-a-001/cover/media"
  }
}
```
（示例帧只列第 1 帧，实际 interaction 恒为 5 帧。`recording.offset_seconds` 为计算字段，定位公式见 4.1。）
#### 3.2.1 视频分析

`video_analysis` 是与 `event` 同级的只读字段。无任务时为 null。处理中可间隔数秒重读详情，进入终态即停。查询不会启动推理。H5 页面本次没有改动，包裹候选和排序仍使用原事件。

| status | description | interaction_review | error_code | finished_at |
| --- | --- | --- | --- | --- |
| pending / running | null | null | null | null |
| completed | 中文描述 | 仅交互有值 | null | UTC 完成时间 |
| failed | null | null | 例如 model_timeout | UTC 完成时间 |

以下为成功的交互分析对象示例。原事件上报第 3 层，模型观察到第 2 层。四项和总体 verdict 取 consistent（一致）、inconsistent（明确矛盾）或 inconclusive（证据不足）。未知观察值为 null。回放定位用 `evidence[].start_ms / 1000` 秒，时间以录像开头为零点。frame_indices 关联现有 frames 的 frame_index。内容按纯文本呈现。

```json
{
  "status": "completed",
  "description": "画面中一人伸手接触第二层纸箱后收回。",
  "interaction_review": {
    "verdict": "inconsistent",
    "checks": {
      "action": {"verdict":"consistent","reason":"可见手接触货架或架上物品。"},
      "time_window": {"verdict":"consistent","reason":"接触与上报时间窗重合。"},
      "shelf_id": {"verdict":"inconclusive","reason":"货架编号缺少可核对的声明或清晰画面。"},
      "levels": {"verdict":"inconsistent","reason":"层号上报为 3，画面观察为 2。"}
    },
    "observed": {"contact":"yes","shelf_id":null,"levels":2,"start_ms":3250,"end_ms":5250},
    "evidence": [{"start_ms":3250,"end_ms":5250,"note":"手接触纸箱。","frame_indices":[3]}]
  },
  "error_code": null,
  "finished_at": "2026-12-18T09:10:24.000Z"
}
```

### 3.3 人物列表与详情
`GET /person-profiles`：1.2 游标分页（按 `person_profiles.id` 倒序），可按 `human_id` 精确筛选；列表项为 `id`、`human_id`、`first_seen_at`、`cover_available`、`cover_url` 及三个 `latest_*` 与 `event_count`（计算字段，见 2.2），**不含 feature**。`GET /person-profiles/{human_id}`：不存在 404；响应为列表项全字段另加 `recent_events`（该人按 `events.id` 倒序前 10 条，字段同 3.1，无则 `[]`）。
### 3.4 首页汇总 `GET /home/summary`
参数 `time_from`、`time_to`（ISO 8601 UTC，均可选）。口径：按 `events.started_at ∈ [time_from, time_to)` 以 `action` 分组计数，`started_at` 为 null 的事件不计入；库内一律 UTC，前端按本地时区算出本地日界线后换算成 UTC 传参，如本地日 `[2026-12-18T00:00+08:00, 次日)` 传 `time_from=2026-12-17T16:00:00.000Z&time_to=2026-12-18T16:00:00.000Z`；不传时服务端默认当前 UTC 日并在响应回显窗口。全部计数字段与最近事件均为聚合计算字段：
```json
{
  "window": {
    "time_from": "2026-12-17T16:00:00.000Z",
    "time_to": "2026-12-18T16:00:00.000Z"
  },
  "in_count": 4, "out_count": 3, "interaction_count": 6, "total_count": 13,
  "latest_event_at": "2026-12-18T09:12:00.000Z",
  "recent_events": [
    {
      "id": 21, "human_id": "person-a-001", "action": "interaction",
      "camera_id": "shelf-cam-1",
      "started_at": "2026-12-18T09:10:00.000Z", "ended_at": "2026-12-18T09:12:00.000Z",
      "recording_id": 11, "shelf_id": 3, "levels": 3, "duration_ms": 120000
    }
  ],
  "generated_at": "2026-12-18T09:20:00.000Z"
}
```
`latest_event_at` 为全部事件中 `started_at` 的最大值（无则 null，供新鲜度显示）；`recent_events` 为按 `id` 倒序前 10 条，与计数窗口口径不同。

## 4. 视频与图片显示
### 4.1 录像播放 `GET /recordings/{recording_id}/media`
普通 GET，`<video src>` 直连即可，拖动由浏览器自动发 Range。单段 Range（`Range: bytes=<start>-<end>`，end 可省）返回 206 与 `Content-Range`、`Accept-Ranges: bytes`；不带 Range 返回 200 全量；Range 不合法（负数、起点大于终点、起点超界）返回 416 `range_not_satisfiable`。`Content-Type` 为以存储时探测的真实容器类型为准；`Cache-Control: private, max-age=0`。id 不存在 404 `not_found`；无可用文件 404 `media_missing`，前端显示「录像缺失」占位并禁用播放器。
定位公式：`offset_seconds = (events.started_at − recordings.started_at) / 1000`——详情已返回该计算值，前端在 `loadedmetadata` 后 `video.currentTime = offset_seconds` 并播放。边界：任一时间为 null 时 `offset_seconds=null`，不 seek、从头播放并标注「事件时间未知」；结果为负钳制为 0，超过视频时长钳制为 `duration − 1` 秒。
### 4.2 关键帧与封面图片
`GET /events/{event_id}/action-details/{action_detail_id}/media` 与 `GET /person-profiles/{human_id}/cover/media`：成功 200 返回图片字节，`Content-Type` 为解码结果类型（PNG/JPEG），`Cache-Control: private, max-age=300`。`action_detail_id` 不属于该事件、人物不存在返回 404 `not_found`；行存在但图片不可用返回 404 `media_missing`。占位规则：`*_available=false` 时不发请求，显示灰底占位加「暂无关键帧」/「暂无封面」；收到 404 同样占位置灰、不重试不弹窗；`captured_at` 为 null 时帧上只显示「第 N 帧」。
### 4.3 没有实时直播：实时预览页面的降级方案
四张表没有任何直播流字段，后端不提供实时预览流接口。降级实现：① 页面主体改为最新录像回放——调 `GET /events?camera_id=` 取该机位最近一条事件，用其 `recording_id` 播放并 seek 到 `offset_seconds`，无事件时显示「暂无录像」；② 下方展示该事件 5 张关键帧或最近事件列表，点进事件详情；③ 每 15 秒轮询 `GET /events?camera_id=...&limit=1`，最新 `id` 变化时提示「有新录像」但不自动切换、不打断正在播放的视频；④ 新鲜度只显示最近事件时间（`started_at`），距今超过 30 分钟加注「暂无近期事件」并置灰边框，不显示任何在线/信号/连接状态。真正直播需另行评审新增流与状态存储，本期不设计、不预留字段。

## 5. Agent 对话接口
### 5.1 无状态流式对话 `POST /agent/chat`
本无状态入口不读写任何会话表：**前端持有全部历史、每次全量传入**，刷新后由前端自行恢复或丢弃。需要服务端持久化的会话见 5.1.1（双入口并存，历史真源以所选入口为准）。请求体（JSON、上限 256 KiB、历史最多 50 条，超限 413）：`messages`（必填，`[{"role":"user"|"assistant","content":"string"}]` 按时间升序、最后一项须为 user）、`scope`（可选对象｜null，字段只能来自四张表：`human_id`、`action`、`camera_id`、`shelf_id`、`levels`、`recording_id`、`time_from`、`time_to`，其中货架和层号须用 JSON 整数，层号仅 1–20，其余同 3.1；出现其他字段 422）。响应 `text/event-stream`，五类 SSE 事件（每条 `data` 为一行 JSON）：
| 事件名 | `data` 结构 | 说明 |
| --- | --- | --- |
| `delta` | `{"text":"增量文本"}` | 逐段追加到当前回答气泡 |
| `citation` | `{"citation":{…}}` | 一条结构化引用（结构见 5.3），可与文本交错到达，据此渲染证据卡 |
| `trace` | `{"trace":{…}}` | 快递丢失追溯附件（结构见 5.3.1，`add-parcel-lost-trace`），据此在回答下方渲染人物 icon 行；同一单号每轮至多一条 |
| `done` | `{"finish_reason":"stop","citation_count":2,"attachment_count":1}` | 正常结束，收尾并显示引用数与附件数 |
| `error` | `{"code","message","request_id"}` | 生成失败，结构同第 1 节错误体（如 503 `dependency_unavailable`） |
停止：前端直接中断连接（`AbortController.abort()` 或取消读取流），服务端检测断开即停；无状态入口本轮不持久化，已收文本标注「已停止」；有状态入口保存已收部分文本（见 5.1.1），不另设停止接口。超时：请求发出 30 秒无任何事件提示「助手响应超时，请重试」并中断；已出文本后 30 秒无增量提示「生成中断」并保留已收内容。收到 `error` 显示 `message` 并提供用同一份 `messages` 重试，不把错误文本当结论。
### 5.1.1 有状态会话接口（服务端持久化，`add-agent-conversation`）
与 5.1 并存；会话与消息存 `agent_sessions`/`agent_messages`（迁移 004），MVP 单用户、无鉴权。列表按 `id` 倒序游标分页（口径同 1.2）；历史按 `id` 升序、用 `after_id` 续拉（本端点例外）。

| 方法+路径 | 说明 |
| --- | --- |
| `POST /agent/sessions` | 建会话，请求 `{"title":string?}`（缺省 `null`；首轮后缺省标题取首条用户消息前 50 字），201 返回 `{"id","title","created_at","updated_at"}` |
| `GET /agent/sessions?cursor&limit` | 会话列表（默认 20、上限 100）：`{"items":[...],"next_cursor"}` |
| `GET /agent/sessions/{id}` | 会话详情；不存在 404 `not_found` |
| `GET /agent/sessions/{id}/messages?after_id&limit` | 历史（默认 100、上限 100）：`items` 为 `{"id","role","content","citations","attachments","created_at"}`，助手消息的 `attachments` 为本轮已下发的 `trace` 集合快照（旧消息为 `[]`） |
| `POST /agent/sessions/{id}/chat` | 提交一轮：`{"message":必填非空字符串,"scope"?}`（口径同 5.1）；SSE 同五类事件，`done` 额外含 `session_id` 与助手消息 `message_id` |

注意：同一会话同时只允许一轮进行中，冲突 409 `session_busy`（不入队）；断开即停，已收部分文本落库为助手消息（`citations` 与 `attachments` 均为 `[]`）；运行时不可用时建流前返回 503 `dependency_unavailable`，会话读写不受影响。

### 5.2 Agent 内部只读工具清单（服务端内部实现，非对外接口）
| 工具 | 入参 | 出参（对应表字段） |
| --- | --- | --- |
| 查事件列表 | `scope` 筛选字段 + 分页上限 100 | `events` 行：`id`、`human_id`、`action`、`camera_id`、`started_at`、`ended_at`、`recording_id` 及关联 `shelf_id`、`levels` |
| 查事件详情 | `event_id` | 事件行 + 所属 `recordings` 行 + 5 行 `action_details`（`id`、`shelf_id`、`levels`、派生帧时间）+ 人物封面可用性 |
| 查人物 | `human_id` | `person_profiles` 行（不含特征向量）：`id`、`human_id`、`first_seen_at`、封面可用性、最近事件派生三元组 |
| 查快递丢失追溯 | `parcel_no`（精确匹配，不受 `scope` 限制） | 入库锚点（货架/层/时刻）、窗口 `[入库, 现在)` 被出库截断、按 `human_id` 分组的人物及其事件时刻、合并的未识别事件；单号未登记 / 从未入库返回 `error` |
工具均只读，不返回任何存储路径；查不到以空结果返回模型，模型须按 5.3 如实说明。
### 5.3 引用纪律与表述口径
每个事实陈述必须带引用，且只能引用**本轮工具实际查到的行**：
```json
{"event_id":21,"recording_id":11,"action_detail_id":31,"human_id":"person-a-001","action":"interaction","started_at":"2026-12-18T09:10:00.000Z","shelf_id":3,"levels":3,"frame_index":1,"captured_at":"2026-12-18T09:10:00.000Z"}
```
`action_detail_id`、`frame_index`、`captured_at` 仅关键帧级引用有值，事件级引用三者为 null。查不到就直说「未查到符合条件的事件」并报明实际筛选条件，不编造、不拿近似行冒充命中行。表中没有取件/包裹/归属字段：只能陈述「某人于某时在某货架第几层有一次交互事件」，不许下「拿走了某件物品」「责任人」之类结论；快递丢失场景必须先调用单号工具，只陈述工具返回的入库位置、时间窗与交互人物，不得认定某人取走了包裹。`human_id` 为 null 表述为「未识别人物（事件 id 为 N）」，不得与任何已建档人物关联，也不得把多次未识别事件断定为同一人。

快递丢失追溯使用第二类引用标记 `[[cite:parcel=快递单号]]`（单号原样填写，每个单号一轮只引用一次，紧跟在描述该包裹追溯结果的句子后）。服务端只放行本轮工具已登记的单号，放行后下发一条 `trace` 事件并把附件随助手消息持久化；未登记单号的标记被丢弃且不进入可见文本。
#### 5.3.1 `trace` 附件结构
```json
{
  "type": "parcel_lost_trace",
  "parcel_no": "SF000123",
  "conclusion": "candidates_found",
  "anchor": {"shelf_id": 3, "levels": 3, "pickup_code": "8-3-1024", "inbound_at": "2026-12-18T09:00:00.000Z"},
  "window": {"window_start": "2026-12-18T09:00:00.000Z", "window_end": "2026-12-19T08:00:00.000Z", "window_source": "derived", "anchor_outbound_at": null},
  "persons": [
    {
      "human_id": "person-a-001",
      "event_count": 2,
      "first_interacted_at": "2026-12-18T09:10:00.000Z",
      "last_interacted_at": "2026-12-18T15:05:00.000Z",
      "icon_url": "/api/v1/events/21/action-details/31/media",
      "icon_source": "frame",
      "timeline": [
        {"event_id": 21, "action": "interaction", "started_at": "2026-12-18T09:10:00.000Z", "recording_id": 11, "camera_id": "shelf-cam-1", "shelf_id": 3, "levels": 3, "media_url": "/api/v1/recordings/11/media", "offset_seconds": 60, "thumbnail_url": "/api/v1/events/21/action-details/31/media"}
      ]
    }
  ],
  "unknown": null,
  "note": "候选人仅表示在锚点货架/层数与时间窗内有过交互的已知人物，不证明其取走目标包裹。"
}
```
`conclusion` 取值：`candidates_found`、`only_unknown_events`、`no_candidates_in_coverage`、`location_incomplete`（锚点缺货架/层，此时 `persons` 为空且 `unknown` 为 null）。`persons` 按 `human_id` 去重、按最近交互时刻倒序；`unknown` 为合并后的「未识别」条目（`human_id` 为 null），无未识别事件时为 null。`icon_source` 为 `frame`（该人物窗口内关键帧按 `(human_id, parcel_no)` 确定性随机选一张）、`cover`（回退人物封面）或 `none`（`icon_url` 为 null，前端显示占位）。`timeline` 按 `started_at` 升序；`media_url` / `thumbnail_url` 在文件缺失时为 null；`offset_seconds` 为事件起点在录像内的偏移秒数，播放器 `loadedmetadata` 后 seek 到该值。
### 5.4 完整示例（问：今天 3 号货架第三层有哪些交互）
```text
POST /api/v1/agent/chat
{"messages":[{"role":"user","content":"今天 3 号货架第三层有哪些交互"}],"scope":{"action":"interaction","shelf_id":3,"levels":3,"time_from":"2026-12-17T16:00:00.000Z","time_to":"2026-12-18T16:00:00.000Z"}}
event: delta
data: {"text":"窗口内共查到 1 次交互事件。"}
event: citation
data: {"citation":{"event_id":21,"recording_id":11,"action_detail_id":31,"human_id":"person-a-001","action":"interaction","started_at":"2026-12-18T09:10:00.000Z","shelf_id":3,"levels":3,"frame_index":1,"captured_at":"2026-12-18T09:10:00.000Z"}}
event: delta
data: {"text":"，人物 person-a-001 于 09:10 在 3 号货架第 3 层交互。"}
event: done
data: {"finish_reason":"stop","citation_count":1,"attachment_count":0}
```
证据卡渲染：`human_id`（或「未识别人物」）、`action` 中文名、`shelf_id`+`levels`、`started_at` 本地时刻、`frame_index` 与 `captured_at`（null 时不显示时间）、以 `event_id+action_detail_id` 拼出的关键帧图片 URL。点「看录像」跳事件详情并 seek（用详情的 `offset_seconds` 或 `captured_at − recordings.started_at` 自算，公式见 4.1）；点「看 3D」跳孪生页并带 `event_id+shelf_id+levels`，由前端静态映射（第 6 节）高亮对应货架层。

## 6. 3D 孪生显示接口
### 6.1 快照 `GET /twin/snapshot`
```json
{
  "generated_at": "2026-12-18T09:20:00.000Z",
  "data_updated_at": "2026-12-18T09:12:00.000Z",
  "latest_event_id": 21,
  "persons": [
    {
      "human_id": "person-a-001", "presence": "present",
      "last_in_out_event_id": 18, "last_in_out_action": "in",
      "last_in_out_at": "2026-12-18T08:58:00.000Z",
      "cover_available": true,
      "cover_url": "/api/v1/person-profiles/person-a-001/cover/media"
    }
  ],
  "recent_interactions": [
    {
      "event_id": 21, "human_id": "person-a-001", "camera_id": "shelf-cam-1",
      "started_at": "2026-12-18T09:10:00.000Z", "recording_id": 11,
      "shelf_id": 3, "levels": 3
    }
  ],
  "cameras": [
    {
      "camera_id": "shelf-cam-1", "last_event_id": 21,
      "last_event_at": "2026-12-18T09:12:00.000Z"
    }
  ]
}
```
派生规则（均为计算字段）：`persons` 含全部建档人物（含 `absent`，前端自行决定是否渲染人偶）；在场按每人 `action=in/out` 最近一条（`events.id` 最大）派生——最近为 `in` 是 `present`、为 `out` 是 `absent`、只有 interaction 或无 `in`/`out` 时 `unknown`（`last_in_out_*` 无则 null）。**无 out 不等于仍在场**：漏报 `out` 或时间为空都会让派生失真，前端标签只写「最近一次为进入/离开」之类事实表述，`unknown` 显示「在场未知」。`recent_interactions` 为按 `id` 倒序最近 20 条 interaction（`shelf_id`/`levels` 为关联字段），默认高亮最新一条。`cameras` 为 `events.camera_id` 非空去重、按编号升序，`last_event_*` 为该编号下 `id` 最大事件的派生值，不含信号、在线或固件信息。
### 6.2 增量更新：轮询（给死一种）
用轮询不用 SSE：增量本质是「比上次多出的事件行」，以 `events.id` 游标拉取即可；黑客松规模量低，5 秒延迟对动画无感，失败可预期、页面隐藏可暂停。接口 `GET /twin/events?after_id=<n>&limit=100` 返回 `id > after_id` 按 `id` 升序（字段同 3.1）加计算字段 `next_after_id`，`after_id` 缺省 0、非整数 422。节奏：可见时每 5 秒一轮并回写游标，隐藏时暂停、回前台立即补拉。动画驱动：`in` 让该 `human_id` 人偶从入口走入（入场点由前端配置）、`out` 走出隐藏、`interaction` 点亮 `shelf_id+levels` 静态区域闪烁约 3 秒并设为当前高亮；`human_id` 为 null 只高亮不高亮人偶、也不生成人偶。`presence` 以快照为准，增量只驱动动画、不在前端重算在场结论。
### 6.3 前端静态映射配置（坐标是前端配置，不是后端字段）
后端只给数字货架号、层号和相机文本编号，不返回任何三维坐标；前端本地配置映射到场景（数值仅示意，以现场量测为准），配置里没有的编号只在列表显示、不画高亮层与视锥：
```ts
export const SHELF_LAYOUT: Record<string, { position: [number, number, number]; levelY: Record<number, number> }> = {
  3: { position: [1.95, 0, -0.75], levelY: { 1: 0.16, 2: 0.66, 3: 1.16, 4: 1.66 } },
  4: { position: [0.05, 0, -2.45], levelY: { 1: 0.18, 2: 0.78, 3: 1.38 } },
};
export const CAMERA_LAYOUT: Record<string, { position: [number, number, number]; target: [number, number, number] }> = {
  "shelf-cam-1": { position: [2.85, 2.6, -1.15], target: [1.95, 1.0, -0.75] },
  "door-cam-1": { position: [-2.75, 2.35, 2.85], target: [-1.3, 0.7, 1.7] },
};
```
深链：孪生页带 `?event=<event_id>` 时先调事件详情，再用其 `shelf_id`、`levels`、`human_id` 定位高亮层与人偶；404 时按默认场景并提示「事件不存在」。
### 6.4 数据新鲜度
头部显示「数据更新于」+ `data_updated_at` 本地时刻（null 时「暂无事件数据」）。置灰只看轮询本身：连续两次请求失败或距上次成功超过 15 秒，加灰遮罩并注明「数据拉取中断，显示可能不是最新」，恢复后自动去掉；最近事件久远只影响文案「暂无近期事件」，绝不写成任何设备或连接状态。

## 7. 页面对照表
### 7.1 九个页面与接口对应
| 页面 | 使用接口 | 说明 |
| --- | --- | --- |
| 首页 | `GET /home/summary`、`GET /events`、`GET /twin/snapshot` | 计数用汇总；不展示任何设备状态 |
| 事件列表 | `GET /events` | 筛选按 3.1；货架层来自关联字段 |
| 事件详情 | `GET /events/{event_id}` + 录像/关键帧/封面 media | seek 用 `offset_seconds`；无核查保存（见 7.2） |
| AI 追溯 | `POST /agent/chat`、`GET /events/{event_id}` | 无状态全量历史；引用渲染见 5.4 |
| 3D 孪生 | `GET /twin/snapshot`、`GET /twin/events`、事件详情（深链） | 轮询驱动；坐标全为前端配置 |
| 实时预览 | `GET /events` + 最新录像/关键帧 media（降级） | 无直播流；15 秒轮询最近事件（4.3） |
| 设备详情 | `GET /events?camera_id=`、`twin/snapshot` 的 `cameras` | 只展示该编号事件与最近时间，无设备字段 |
| 消息 | `GET /events` | 以事件列表充当消息流（7.2） |
| 我的 | `GET /person-profiles`、`GET /person-profiles/{human_id}` | 人物与档案；服务设置走前端本地存储 |
### 7.2 不支持功能与降级显示（mock 有、本设计不支持）
| 不支持功能 | 降级显示 |
| --- | --- |
| 告警推送、等级、未读标记、离线汇总 | 「消息」页改用最近事件列表（动作+时间+货架层），标题「最近事件」，不显示等级与未读数 |
| 人工核查保存、确认/排除结论、审核记录列表与搜索 | 事件详情只读展示事件与关键帧；核查区隐藏，或置灰并注明「本期不支持保存」，备注不发请求 |
| 计划确认步骤 | 会话持久化与历史会话列表已由 5.1.1 提供（服务端为真源）；计划卡仍不支持，提问后直接流式作答 |
| 设备在线/离线、信号、固件、存储容量、分组 | 只列编号（事件去重）与最近事件时间，不显示任何状态徽标 |
| 云台、语音对讲、抓拍指令、直播预览 | 只保留录像回放与事件列表，预览用最新录像代替，控制按钮不渲染 |
| 丢失追踪责任结论、连续轨迹定位 | 视频分析仅供回放核查，不参与候选排序，不证明取走包裹，不认定责任 |

## 8. TypeScript 类型与调用示例
类型与第 2、3 节字典一一对应（`id` 为 number、`levels` 为整数），前端可直接抄：
```ts
export type Action = "in" | "out" | "interaction";
export type Presence = "present" | "absent" | "unknown";
export interface PersonProfile {
  id: number; human_id: string; first_seen_at: string | null;
  cover_available: boolean; cover_url: string | null;
  latest_event_id: number | null; latest_action: Action | null;
  latest_started_at: string | null; event_count: number;
}
export interface EventItem {
  id: number; human_id: string | null; action: Action; camera_id: string | null;
  started_at: string | null; ended_at: string | null; recording_id: number;
  shelf_id: number | null; levels: number | null; duration_ms: number | null;
}
export interface RecordingInfo {
  id: number; started_at: string | null; ended_at: string | null;
  human_id: string | null; action: Action | null; duration_ms: number | null;
  media_available: boolean; media_url: string | null; offset_seconds: number | null;
}
export interface FrameInfo {
  id: number; event_id: number; frame_index: number;
  shelf_id: number | null; levels: number | null;
  captured_at: string | null; frame_offset_seconds: number | null;
  image_available: boolean; image_url: string | null;
}
export type Verdict = "consistent" | "inconsistent" | "inconclusive";
export interface InteractionReview {
  verdict: Verdict;
  checks: Record<"action" | "time_window" | "shelf_id" | "levels", { verdict: Verdict; reason: string }>;
  observed: {
    contact: "yes" | "no" | "unknown"; shelf_id: number | null; levels: number | null;
    start_ms: number | null; end_ms: number | null;
  };
  evidence: { start_ms: number; end_ms: number; note: string; frame_indices: number[] }[];
}
export type VideoAnalysis =
  | { status: "pending" | "running"; description: null; interaction_review: null; error_code: null; finished_at: null }
  | { status: "failed"; description: null; interaction_review: null; error_code: string; finished_at: string }
  | { status: "completed"; description: string; interaction_review: InteractionReview | null; error_code: null; finished_at: string };
export interface EventDetail {
  event: EventItem; recording: RecordingInfo; frames: FrameInfo[];
  person: { human_id: string; cover_available: boolean; cover_url: string | null } | null;
  video_analysis: VideoAnalysis | null;
}
export interface Page<T> { items: T[]; next_cursor: string | null; }
export interface Citation {
  event_id: number; recording_id: number; action_detail_id: number | null;
  human_id: string | null; action: Action; started_at: string | null;
  shelf_id: number | null; levels: number | null;
  frame_index: number | null; captured_at: string | null;
}
export interface TraceEvent {
  event_id: number; action: Action; started_at: string | null; recording_id: number;
  camera_id: string | null; shelf_id: number | null; levels: number | null;
  media_url: string | null; offset_seconds: number | null; thumbnail_url: string | null;
}
export interface TracePerson {
  human_id: string | null; event_count: number;
  first_interacted_at: string | null; last_interacted_at: string | null;
  icon_url: string | null; icon_source: "frame" | "cover" | "none"; timeline: TraceEvent[];
}
export interface ParcelLostTrace {
  type: "parcel_lost_trace"; parcel_no: string;
  conclusion: "candidates_found" | "only_unknown_events" | "no_candidates_in_coverage" | "location_incomplete";
  anchor: { shelf_id: number | null; levels: number | null; pickup_code: string | null; inbound_at: string | null };
  window: { window_start: string | null; window_end: string | null; window_source: string; anchor_outbound_at: string | null };
  persons: TracePerson[]; unknown: TracePerson | null; note: string;
}
export interface ChatMessage { role: "user" | "assistant"; content: string; }
export interface TwinPerson {
  human_id: string; presence: Presence;
  last_in_out_event_id: number | null; last_in_out_action: Action | null;
  last_in_out_at: string | null; cover_available: boolean; cover_url: string | null;
}
export interface TwinSnapshot {
  generated_at: string; data_updated_at: string | null; latest_event_id: number | null;
  persons: TwinPerson[];
  recent_interactions: { event_id: number; human_id: string | null; camera_id: string | null;
    started_at: string | null; recording_id: number; shelf_id: number | null; levels: number | null }[];
  cameras: { camera_id: string; last_event_id: number; last_event_at: string | null }[];
}
```
调用示例（停止即中断 SSE 连接）：
```ts
const BASE = "/api/v1";
const list = await (await fetch(`${BASE}/events?action=interaction&shelf_id=3&levels=3&limit=20`)).json() as Page<EventItem>;
const ctrl = new AbortController();
const resp = await fetch(`${BASE}/agent/chat`, { method: "POST", signal: ctrl.signal,
  headers: { "Content-Type": "application/json", "Accept": "text/event-stream" },
  body: JSON.stringify({ messages: history, scope: { shelf_id: 3, levels: 3 } }) });
const reader = resp.body!.getReader(); const dec = new TextDecoder(); let buf = "";
for (;;) {
  const { done, value } = await reader.read(); if (done) break;
  buf += dec.decode(value, { stream: true });
  const parts = buf.split("\n\n"); buf = parts.pop() ?? "";
  for (const block of parts) {
    const ev = /event: (.+)/.exec(block)?.[1]; const data = JSON.parse(/data: (.+)/.exec(block)![1]);
    if (ev === "delta") appendText(data.text);
    else if (ev === "citation") renderCard(data.citation as Citation);
    else if (ev === "error") showError(data.message);
  }
}
// 用户点停止：ctrl.abort();
```

## 9. 待确认问题（不回复按默认假设联调）
| 编号 | 问题 | 影响接口 | 默认假设 |
| --- | --- | --- | --- |
| Q-01 | 录像容器/编码白名单，浏览器能否直连播放 | 录像 media | 按 MP4(H.264) 联调；其他容器另行约定转码或播放方案 |
| Q-02 | 关键帧扩展名与时间戳格式是否恒为 `YYYYMMDDTHHmmssfffZ` | `captured_at` 派生、证据卡时间 | 按模板恒定；不符返回 null，前端只显示帧序 |
| Q-03 | `shelf_id`/`camera_id` 完整清单及场景坐标由谁提供 | 孪生静态配置、筛选下拉 | 后端只给去重编号；坐标由前端按量测填 6.3，本期先放示意值 |
| Q-04 | 首页「今日」口径是否确为前端换算本地日界线 | `GET /home/summary` | 前端传 UTC 窗口，服务端不做时区换算；不传用 UTC 当日 |
| Q-05 | Agent 单轮超时与工具调用轮数上限 | `POST /agent/chat` | 前端 30 秒无首包提示超时；工具轮数上限由后端自定，前端不依赖具体值 |

## 10. H5 接线（wire-h5-real-data）

H5 业务页面已按本文件契约接真实只读接口，默认不再使用内置 mock 数据（仅 `VITE_TRACE_MODE=mock` 时追溯页走离线演示）。机位按动作归类而非编号：`in`/`out` → 门口，`interaction` → 货架；同源 `/api/v1` 代理与媒体 Range 转发沿用现有部署方式。

| 页面 | 接口 | 说明 |
| --- | --- | --- |
| 首页 `/` | `GET /home/summary` | 本地今日窗口计数（门口=`in_count+out_count`，货架=`interaction_count`）+ `recent_events`；双路预览由构建脚本生成 |
| 机位 `/devices/door|shelf` | `GET /events`（门口双路游标合并 / 货架 `action=interaction`） | 嵌入孪生固定 `source=api`，`?event=<id>` 深链定位 |
| 事件 `/events` | `GET /events` | 全部/门口/货架筛选，游标分页加载更多 |
| 事件详情 `/events/{id}` | `GET /events/{id}` | 录像按 `offset_seconds` 定位、关键帧按 `frame_offset_seconds` 定位；`video_analysis` 只读展示（处理中自动刷新） |
| 消息 `/messages` | `GET /events?limit=20` | 最新事件动态 |
| 我的 `/profile` | `GET /person-profiles`、`GET /person-profiles/{human_id}` | 人物档案展开看最近事件；本地登录会话与其分区展示 |

双机位预览片段由 `npm run prepare:previews`（含 `predev`/`prebuild` 钩子）从 `Backend/data/in.mp4`、`interaction.mp4` 转码为无音轨 H.264（`public/previews/door.mp4`、`shelf.mp4`，不入 Git）：优先本机 FFmpeg，缺失时用后端容器（`PREVIEW_FFMPEG_CONTAINER`，默认 `bayhack-backend`）的 FFmpeg。预览仅用于环境展示，不是事件证据；转码失败时页面显示占位且不阻断业务数据。

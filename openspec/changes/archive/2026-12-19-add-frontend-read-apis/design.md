# Design

## Context

动机见 `proposal.md`。现状约束：

- 核心四表（`001`）与读索引（`002`）已落地，`frontend-database-design` 的 `database-schema` 增量规格给出字段映射、派生公式与查询骨架（`DATABASE_DESIGN.md` 第 6 节）；本 change 只写应用层，不动表与索引。
- 现有路由（`routes_profiles.py`、`routes_events.py`、`routes_parcels.py`）的风格是：`Request` 手工取参 + 统一 `ApiError` + 连接池 + `admit` 准入点。FastAPI 的自动参数校验会返回自己的 `{"detail": ...}`，与统一错误体不一致，因此路径与查询参数一律手工解析。
- `validation.py` 已有 `parse_timestamp`（严格 `Z` 结尾）、`validate_id_text`、`format_timestamp`；`media.py` 的 `probe_video`/`validate_image` 把探测结果写进存储键的扩展名（`mp4`/`mkv`/`webm`/`ts`、`jpg`/`png`）。
- Starlette 对 GET 路由自动追加 HEAD；`FileResponse` 自带的 Range 处理会忽略不合法 Range（返回 200），与文档要求的 416 不符。

## Goals / Non-Goals

**Goals:**

- 8 个接口的响应字段与 `FRONTEND_API.md` 第 2–4 节逐字段一致，派生值只有一套实现（`derive.py`），列表、详情、汇总、后续孪生与 Agent 工具共用。
- 错误体、准入点、连接池、时间与标识校验与既有路由完全同构。
- 媒体读取内存恒定（分块流式），存储键只在媒体根目录内解析。

**Non-Goals:**

- 孪生快照/增量、Agent 对话（deepseek）及其工具层。
- 转码、直播、设备状态、鉴权、缓存层；`openapi.yaml`/`API_DESIGN.md` 同步。
- 任何迁移、索引或核心表字段调整。

## Decisions

### D1. 模块划分

新增 `routes_frontend.py`（5 个查询接口）与 `routes_media.py`（3 个媒体接口），在 `main.py` 注册；新增 `derive.py` 放派生字段（`duration_ms`、秒级偏移、`captured_at` 解析、可用性与媒体 URL 拼装）；`validation.py` 增查询/路径参数助手。媒体接口涉及文件 IO、Range 与缓存头，单独成文件；查询接口共享同一套筛选与列表项组装。

备选「全部塞进一个文件」被否：查询与媒体的失败模式不同（数据库 vs 文件系统），且后续孪生/Agent 会复用查询侧助手。

### D2. 参数校验统一在应用层

- 未声明的查询参数、同一参数重复出现 → 422 `validation_error`，`details.field` 为参数名。
- 整数类（`cursor`、`limit`、`levels`、`recording_id`、路径 id）用 ASCII 数字正则解析，`cursor` 允许 0，其余要求 ≥ 1 且不超过 int64（超出按 422，避免把客户端错误变成数据库 503）；`limit` 取值 1–100、默认 20，**超出范围返回 422，不静默截断**。
- `human_id`/`camera_id`/`shelf_id` 复用 `validate_id_text`；`action` 校验枚举；时间复用 `parse_timestamp`。
- `/events`：`time_to` 必须大于 `time_from`（两者各自可选）。`/home/summary`：两端必须同时给或都不给，只给一端 → 422。

备选「用 FastAPI 的 `Query`/`Path` 声明」被否：它产生独立错误体与英文 `detail`，破坏 `{code,message,request_id,details}` 约定。

### D3. 游标分页多取一行判定下一页

`cursor` 是上页最后一条 id，条件为 `id < cursor`，按 `id DESC` 排序。查询取 `limit + 1` 行：多于 `limit` 时返回前 `limit` 条并把 `next_cursor` 设为最后一条 id 的字符串，否则 `next_cursor=null`。

备选「返回满页就给游标」被否：最后一页恰好满页时会给出指向空页的游标，与「无下一页时为 null」不符。

### D4. 事件列表与详情

列表按 `DATABASE_DESIGN.md` 6.3 的骨架：`LEFT JOIN LATERAL` 取同事件 `id` 最小的一行 `action_details` 作为 `shelf_id`/`levels`；筛选出现哪个拼哪个，`shelf_id`/`levels` 用同一行 `EXISTS`（两者同时给出时须由同一行满足）。`duration_ms` 等派生值在 Python 侧用整数运算得出（`timedelta` 的天/秒/微秒换算，不用浮点 `total_seconds()`），便于脱离数据库做单元测试。

详情按固定 `event_id` 依次取事件 + 录像、关键帧（`ROW_NUMBER() OVER (ORDER BY id)` 作 `frame_index`）、人物封面。事件与其从属行在单事务内写入且只追加不更新，按 id 的多次查询不会出现半包视图，因此不额外开事务。

### D5. 人物列表与详情

列表以 `person_profiles` 为主表，`LEFT JOIN LATERAL` 取该人 `id` 最大的一条事件作 `latest_*`，计数用按 `human_id` 的相关子查询。查询不 SELECT `feature` 列，响应组装也不读它。

### D6. 首页汇总

窗口计数（`GROUP BY action`）、`latest_event_at`（全表 `MAX(started_at)`）、`recent_events`（全表 `id DESC` 前 10）三条查询各按自己的口径执行；默认窗口是当前 UTC 日 `[00:00:00Z, 次日 00:00:00Z)`，不做任何时区换算。`generated_at` 取响应生成时刻。

### D7. 媒体分发

- 先按行取存储键（行不存在 → `not_found`），再解析文件：`media_root / key` 经 `resolve()` 后必须仍在媒体根目录内且是普通文件，否则 `media_missing`（空键同样）。这同时挡住绝对路径、`..` 与符号链接逃逸。
- Range 只接受单段 `bytes=<start>-<end>`（end 可省）；负数、起点大于终点、起点 ≥ 文件大小、多段、后缀式（`bytes=-N`）与无法解析的 Range 一律 416 并带 `Content-Range: bytes */<size>`。合法时 end 钳制到 `size-1`，返回 206。
- 用 `StreamingResponse` + 64 KiB 分块读取文件，200 与 206 共用一条路径；`Content-Type` 由存储键扩展名映射（`mp4`→`video/mp4`、`mkv`→`video/x-matroska`、`webm`→`video/webm`、`ts`→`video/mp2t`、`jpg`→`image/jpeg`、`png`→`image/png`，其余 `application/octet-stream`）；缓存头按文档（录像 `private, max-age=0`，图片 `private, max-age=300`）。
- 416 需要带响应头：给 `ApiError` 增加可选 `headers` 并在统一处理器里透传，其余错误路径不变。
- HEAD 请求只回响应头、不读文件。

备选「直接用 `FileResponse`」被否：它对不合法 Range 返回 200，且越界与多段行为与文档不符。

### D8. `human_id` 路径参数用 path 转换器

`human_id` 允许 1–100 个非控制字符，可能含 `/`、`%`、空格。ASGI 服务器在路由前对路径做一次百分号解码，普通 `{human_id}`（`[^/]+`）无法匹配含 `/` 的编号。因此封面与详情路由都用 `{human_id:path}`，并保证封面路由先于详情路由注册。

已知边界：`human_id` 本身以 `/cover/media` 结尾时，详情请求会被封面路由解释；`/person-profiles/`（尾斜杠）等同于空 `human_id`，返回 422。

### D9. 测试分层

- 单元（无数据库）：参数助手、`derive.py` 的 null 传播与 `captured_at` 解析、Range 解析（0、`size-1`、`size`、起点大于终点、多段、后缀式）。
- 集成（pgvector 容器，应用 `001+002+003`）：按 `test_parcels_integration.py` 的方式直接写库播种人物/录像/事件/关键帧，并把媒体文件写进临时 `MEDIA_ROOT`；逐接口断言字段、分页、筛选、错误分支，以及查询前后各表行数不变。

## Risks / Trade-offs

- [手写 Range 与流式读取的边界出错] → 单段语法用严格正则，单元测试覆盖每个边界；分块读取使内存与文件大小无关。
- [媒体文件在读取中途消失或被截断] → 连接中断、不重试；客户端按媒体缺失占位处理。
- [`human_id` 路径歧义（以 `/cover/media` 结尾、尾斜杠）] → 记录为已知边界；边缘侧生成 `human_id` 时避免以 `/cover/media` 结尾。
- [非 MP4 容器在 `media_available=true` 时浏览器播不了（Q-01）] → 本 change 只按存储扩展名给 `Content-Type`，不转码；前端以关键帧与占位降级。
- [`levels` 单独筛选无前导索引、人物计数随事件增长变慢] → 沿用 `database-schema` 的结论，先观察慢查询再议补索引。
- [列表、汇总、详情之间不共享快照] → 事件只追加不更新；跨请求的计数与列表允许相差一次新上报。
- [严格校验（`limit` 越界 422、汇总窗口只给一端 422、多段/后缀 Range 416）可能与前端预期不同] → 三处都是文档未写死的细节，集中在参数助手与 Range 解析两处，改动面小。

## Migration Plan

1. 无数据库迁移；部署只需随代码上线两个新路由文件。
2. 回滚：摘除 `main.py` 中的两行路由注册即可；核心表、既有接口与媒体文件不受影响。
3. 后续：孪生两个接口与 Agent 对话（deepseek）另开 change，复用本 change 的 `derive.py` 与查询助手；`openapi.yaml` 是否扩展到只读面另议。

## Open Questions

- `FRONTEND_API.md` 第 9 节 Q-01–Q-05 按文档默认假设执行（MP4 假定、帧时间戳模板恒定、编号清单由前端配置、汇总窗口由前端换算、Agent 超时与轮数由后端自定）；这些不改变本 change 的规格与任务拆分。

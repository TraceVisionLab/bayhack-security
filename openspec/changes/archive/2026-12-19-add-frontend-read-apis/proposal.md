# Proposal

## Why

`Frontend_web/FRONTEND_API.md` 已定义一整面前端只读接口，数据库侧落点（字段映射、计算公式、查询骨架、读索引）也已由 `frontend-database-design` 收编，但路由实现一个都没有：首页、事件列表、事件详情、人物页拿不到任何数据，`POST /parcels/lost-search` 返回的 `cover_url` 指向一个不存在的封面媒体接口。本 change 落地其中契约已确定、无外部依赖的 8 个接口：事件列表与详情、人物列表与详情、首页汇总、录像/关键帧/封面三个媒体接口。孪生两个接口与 Agent 对话（模型已定 deepseek）留待后续 change。

## What Changes

- 新增 `GET /api/v1/events`：按 `human_id`、`action`、`camera_id`、`shelf_id`、`levels`、`time_from`、`time_to`、`recording_id` 筛选，主键游标分页，返回派生 `duration_ms` 与关联的 `shelf_id`/`levels`。
- 新增 `GET /api/v1/events/{event_id}`：一次返回事件、所属录像、关键帧列表（`frame_index`、派生 `captured_at` 与偏移）与人物封面可用性。
- 新增 `GET /api/v1/person-profiles`：人物列表，游标分页，可按 `human_id` 精确筛选；附带派生的最近事件三元组与事件计数，不含特征向量。
- 新增 `GET /api/v1/person-profiles/{human_id}`：人物详情，另有最近 10 条事件。
- 新增 `GET /api/v1/home/summary`：窗口内按动作分组计数、最近事件与数据新鲜度。
- 新增三个媒体接口：`GET /api/v1/recordings/{recording_id}/media`（单段 Range 播放，200/206/416）、`GET /api/v1/events/{event_id}/action-details/{action_detail_id}/media`、`GET /api/v1/person-profiles/{human_id}/cover/media`。
- 新增三个错误码：`not_found`（404，行不存在）、`media_missing`（404，行存在但私有存储无字节）、`range_not_satisfiable`（416，Range 不合法）。
- 明确不在本范围：孪生快照/增量与 Agent 对话；核心四表、迁移 `001`–`003`、边缘三接口与包裹三接口的契约；H5 前端代码；`openapi.yaml`/`API_DESIGN.md` 的同步扩展。

## Capabilities

### New Capabilities

- `event-read-api`: 事件只读查询——列表筛选与游标分页、事件详情（事件 + 录像 + 关键帧 + 人物封面可用性）、首页窗口汇总计数与最近事件，以及时长/偏移/帧时间的派生口径。
- `person-read-api`: 人物只读查询——人物列表与详情、由事件表派生的最近事件三元组与计数，以及特征向量与封面存储键永不返回的保密边界。
- `media-delivery`: 私有媒体分发——录像单段 Range 播放、关键帧与封面图片字节、行不存在与存储缺失的严格区分、存储键不外泄与只在媒体根目录内解析。

### Modified Capabilities

- （无。）`openspec list --specs` 为空；进行中 change 的 `person-profile-registry`、`edge-event-ingest`、`parcel-tracking`、`database-schema` 需求均不变，本 change 只新增只读能力。**BREAKING**：无。

## Impact

- 代码：新增 `Backend/app/routes_frontend.py`（5 个查询接口）、`Backend/app/routes_media.py`（3 个媒体接口）、`Backend/app/derive.py`（派生字段），在 `Backend/app/validation.py` 增加查询/路径参数校验助手，在 `Backend/app/main.py` 注册两个路由；复用既有准入点、错误结构、连接池与时间/标识校验。
- 数据库：无迁移；全部为只读查询，依赖 `001` 四表与 `002` 五个读索引（`003` 包裹表不被本 change 读写）。
- 依赖：无新增运行时依赖；媒体接口用标准库读文件，不引入 Web 服务器或转码组件。
- 接口：新增 8 个只读路由；既有 7 个路由的路径、字段、语义不变。
- 验收：单元测试覆盖参数校验与派生字段；集成测试在 pgvector 容器上应用 `001+002+003`、播种人物/录像/事件/关键帧与媒体文件后逐接口断言，并确认查询前后各表行数不变。

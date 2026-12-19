# Proposal

## Why

边缘两块板（Nano 门口、RK3568 货架）拟按联调变更单改用多模板外观比对和双份证据上传：每人 1–5 个独立 512 维向量同批查人、门口与货架共用服务端档案；每段录像同时上传原始版与标注版及同名配对关键帧，交互帧数按实际采样为 0–5 时刻，并允许货架未知、层未知（`-1`）用 `review_reasons` 声明待核原因。现行 v0.4.0 后端只接受单个向量、单组文件和恰好 5 帧，设备按新契约发送会被整体拒绝，联调无法进行。

## What Changes

- **BREAKING** `POST /api/v1/person-profiles/exists` 直接替换载荷：删除设备传入的单个 `feature` 与 `similarity_threshold`，改为 `camera_id`、`action`、`started_at`、`ended_at`、`captured_at`（1–5 个严格递增采样时刻）与 `features`（1–5 行 512 维，与时刻等长对应）；`interaction` 另必填 `peers`（0–7 名竞争者、行数与目标对齐、缺测为 `null`）。响应新增 `decision`（`matched/no_match/ambiguous/insufficient_support`），`similarity_threshold` 不再回显。**BREAKING** 阈值改由请求可选 `thresholds` 对象动态覆盖，未指定字段使用服务端配置默认值。
- **BREAKING** `POST /api/v1/person-profiles` 改为服务端发号：请求不再包含 `human_id` 与单 `feature`，改为门口 `in` 查人同批的 `features/captured_at` 加 `first_seen_at`，可附单张 `cover`；后端生成并返回 `human_id`。`camera_id` 不做配置台账校验（角色由 `action` 决定），建档时机由调用方决定，`action` 必须为 `in`。**BREAKING** 服务端不做「上次查人结论」复查门槛，不再以 409 作为建档前置条件；调用方误建重复档案由调用方按查人结论负责避免。
- **BREAKING** `POST /api/v1/edge/recordings` 改为双组媒体：表单字段 `files` 替换为必填的 `original_files` 与 `annotated_files`，每组恰好包含清单声明的 1 段视频与交互时 0–5 张同名关键帧；同组内重名或任一组缺件/多件整包拒绝，跨组同名是配对要求。视频仅允许 MP4 且文件名时间与录像起止一致，图片文件名时间与 `captured_at` 一致，同名双版图片分辨率必须一致，双视频时长须与声明时长的容差内一致（默认 1 秒）。
- **BREAKING** `action_detail` 放宽为按实际帧数接收：`images` 为 0–5 项（0 帧仍要求对象存在），`shelf_id` 可为 `null`（则 `levels` 必须为 `-1`），`levels` 只接受 `-1` 或 1–20，新增必填枚举数组 `review_reasons`（`level_unknown/shelf_unknown/interaction_uncertain/insufficient_frames`），且与 `levels/shelf_id/images` 的交叉一致性由后端强校验。关键帧时间只须落在录像窗口内且严格递增，允许在事件窗口外保留动作前后帧。
- 数据库新增人物模板子表与双媒体路径：`person_templates`（每人 1–5 行模板、槽位唯一、`model_version` 隔离模型空间）替代主表单列 `feature`；`recordings.annotated_file_path`、`events` 事件级 `shelf_id/levels/review_reasons` 权威列、`action_details.annotated_image_path/captured_at`。存量模拟数据不回填，部署前清空目标库模拟人物/事件/录像数据（或重建空库）后应用迁移。
- 读取面同步双媒体与未知态：媒体端点支持 `variant=original|annotated`（默认 original，旧记录无标注文件返回 404 `media_missing`）；事件详情返回标注媒体可用性与 URL、事件级货架层与 `review_reasons`；事件列表与智能体工具改读事件级货架层且 `levels=-1` 可筛选未知层；`lost-search` 精确层命中改读事件列，同货架未知层事件单列 `unknown_level_events`（新结论 `only_unknown_level_events`），货架未知事件本期只计数。
- 建档与上报本期不支持 `Idempotency-Key`（保留 `X-Request-ID` 追踪）；文档标注响应丢失时先对账再补传、禁止盲重传。H5 页面本期不变，仅提供后端新字段。

## Capabilities

### New Capabilities

- `person-reid-matching`: 门口与货架两套单请求多模板比对规则（逐行模板聚合、门口中位分与支持帧判定、货架 peers 一对一分配与会话连续绑定、同机位窗口占用互斥、可动态覆盖阈值与服务端默认配置）。

### Modified Capabilities

- `database-schema`: 四表结构变更为模板子表、双媒体路径与事件级货架层权威列，存量模拟数据清空不回填，`captured_at` 落库替代文件名派生（历史行兜底派生）。
- `person-profile-registry`: 建档改为服务端发号与多模板整批写入（含 `model_version`、逐行归一化），查人改为多向量整段判定并返回 `decision`，删除单向量与设备阈值口径。
- `edge-event-ingest`: 上报改为双组同名配对文件、文件名与时间一致性强校验、双视频时长容差、0–5 帧与未知货架/层及 `review_reasons` 交叉校验，`camera_id` 不按配置台账拒收。
- `media-delivery`: 媒体读取增加 `variant` 双版本选择，保持 GET/HEAD/Range 与 404 区分口径。
- `event-read-api`: 事件详情与列表改用事件级货架层，新增标注媒体字段、`review_reasons` 与 `levels=-1` 筛选。
- `parcel-tracking`: 丢失收敛改读事件级货架层，新增同货架未知层待核单列与 `only_unknown_level_events` 结论。

## Impact

- 后端代码：`Backend/app/routes/profiles.py`、`Backend/app/routes/events.py`、`Backend/app/routes/media.py`、`Backend/app/routes/frontend.py`、`Backend/app/routes/parcels.py`、`Backend/app/agent/tools.py`、`Backend/app/domain/manifest.py`、`Backend/app/domain/validation.py`、`Backend/app/domain/derive.py`、`Backend/app/domain/media.py`、`Backend/app/core/config.py`，新增 ReID 评分模块（`app/domain/reid.py`）。不新增第三方依赖（复用 pgvector 精确距离、Pillow、ffprobe）。
- 数据库迁移避开进行中变更 `add-qwen-video-review` 已占用的 `005_video_analyses.sql`，本变更新增 `006_person_templates.sql` 与 `007_edge_dual_media.sql`，并附回滚脚本；qwen 变更新设计关于「恰好 5 帧、仅叫 `file_path`/明细货架层」的假设须在本变更合入后同步修改（由 qwen 变更的后续 apply 或单独修订承接，不在本变更改其代码）。
- 接口文档：`Backend/docs/EDGE_API.md` 重写三接口章节，`Backend/docs/openapi.yaml` 按拟改版提案修订（`features` 下限改为 1、`thresholds` 可选覆盖），`API_DESIGN.md` 与 `DATABASE_DESIGN.md` 同步版本口径；先在隔离联调地址切换，旧载荷按新契约返回 422。
- 验收限制：板端暂无真实双视频/关键帧样片，视频命名编码白名单、时长容差（默认 1 秒）与双版分辨率一致性先按参数实现并以构造媒体测试覆盖，真实样片到位后校准并在验收中标注未验证项。

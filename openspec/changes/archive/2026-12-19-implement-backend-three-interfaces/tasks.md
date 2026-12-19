# Tasks

## 1. 工程骨架与单容器

- [x] 1.1 在 `Backend/` 建立 Python 应用骨架（FastAPI + Uvicorn + psycopg3 + Pillow），依赖版本锁定（如 `requirements.txt`）
- [x] 1.2 编写单容器镜像：以 `pgvector/pgvector:pg16` 为基础镜像，装 Python、ffmpeg（ffprobe）、supervisor 与运行依赖；镜像内含应用代码、迁移脚本与入口脚本
- [x] 1.3 编写容器入口流程：空卷初始化 PGDATA → 启动 PostgreSQL → 等待就绪 → 执行迁移（建 `vector` 扩展与四表）→ 启动应用；用 supervisord 托管 postgres 与 app 两进程
- [x] 1.4 提供单服务构建/启动方式（`docker build` + `docker run`，或单服务 compose），数据卷同时承载 PGDATA 与媒体目录；验证冷启动可达应用健康检查

## 2. 数据库迁移

- [x] 2.1 编写迁移 `001_init.sql`：启用 `vector` 扩展，建 `person_profiles`、`recordings`、`events`、`action_details` 四表及主键、唯一（`human_id`、`events.recording_id` 非空唯一）、检查（动作枚举、层数 1–20）、外键 RESTRICT 与设计文档中的索引
- [x] 2.2 迁移脚本按序执行并记录版本，重复启动不重跑已执行迁移

## 3. 通用基础（准入、错误、配置、媒体）

- [x] 3.1 统一准入校验点（MVP 直通）挂到全部路由；统一错误响应结构 `{code, message, request_id, details?}`，日志不含向量值
- [x] 3.2 配置经环境变量注入：数据库连接（容器内 localhost）、`MEDIA_ROOT`、各限额（JSON/截图/清单/媒体合计）
- [x] 3.3 媒体校验工具：图片真实解码（仅 PNG/JPEG、宽高 > 0）、视频 ffprobe 探测、文件名安全 basename 与同请求不重名校验；失败映射 422 `invalid_media` / 415 `unsupported_media_type` / 422 `invalid_filename`

## 4. 接口一：人物建档 `POST /person-profiles`

- [x] 4.1 实现 `multipart` 接收 `profile` JSON 与可选 `cover`：校验 `human_id` 规则、512 维特征（有限、非全零）、`first_seen_at` 格式
- [x] 4.2 `human_id` 已存在返回 409 `person_conflict`；无截图允许建档；截图存私有媒体卷并以存储键落 `cover_path`
- [x] 4.3 返回 201 `{id, human_id, first_seen_at, cover_available}`，不回显向量

## 5. 接口二：存在性判断 `POST /person-profiles/exists`

- [x] 5.1 实现 JSON 请求校验：`feature` 恰好 512 维且有限非零（422 `invalid_vector`）、`similarity_threshold` 在 -1 到 1（422 `validation_error`）、未知字段 422
- [x] 5.2 数据库侧按余弦相似度取最高分（同分取自增 `id` 最小），达到阈值（含等号）命中返回 `human_id`，未达返回最高分，空表返回 `similarity=null`
- [x] 5.3 返回 200 `{exists, human_id, similarity, similarity_threshold, metric}`；数据库故障返回 503，不得伪装为 `exists=false`

## 6. 接口三：事件上报 `POST /edge/recordings`

- [x] 6.1 实现 `manifest` + `files` 解析：`recording`/`event` 清单校验与文件集合一一对应（422 `file_set_mismatch`）
- [x] 6.2 动作分支与时间校验：`in`/`out` 禁带 `action_detail`（422 `unexpected_field_for_action`）；`interaction` 必填 `action_detail` 且恰好 5 图（422 `action_detail_image_count_invalid`）；录像/事件/帧时间窗与帧递增校验（422 `invalid_time_range` / `frame_order_invalid`）
- [x] 6.3 `human_id` 非空须已建档（422 `person_not_enrolled`），为空允许且落 `null`
- [x] 6.4 单事务写入录像、事件（`recording_id` 指向新录像行）；`interaction` 写 5 行动作详情，`image_path` 按帧 `captured_at` 生成时间戳存储键；文件先暂存校验、提交后落正式路径，任一失败全回滚并清理暂存
- [x] 6.5 返回 201 `{recording_id, event_id, action, action_detail_ids}`

## 7. 验证

- [x] 7.1 行为测试覆盖三个接口的成功与主要失败分支（重复建档、无效向量、阈值越界、未达阈值/空表、文件不匹配、坏媒体、非 interaction 带详情、未建档人物、时间越界/帧不递增），并断言失败时无残留行/文件
- [x] 7.2 以单个 Docker 容器冷启动整套服务，实际调用三个接口各至少一次成功，核对返回与落库（含向量列可查、相似度达阈值命中）
- [x] 7.3 OpenSpec 工件校验通过（`openspec validate`），接口行为与 `API_DESIGN.md`/`openapi.yaml` 一致；如有偏差先修文档再改代码

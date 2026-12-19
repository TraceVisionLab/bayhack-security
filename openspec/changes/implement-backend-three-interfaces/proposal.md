# Proposal

## Why

边缘设备需要把人物档案、相似度存在性判断与录像事件事实可靠地送到后端，但目前只有设计文档（`Backend/docs/API_DESIGN.md`、`DATABASE_DESIGN.md`、`openapi.yaml` 与 `bayhack_table.xlsx`），没有可运行的后端与数据库。先落地这三个接口，才能开展边缘联调与后续扩展。

## What Changes

- 新增人物建档接口 `POST /person-profiles`：保存唯一的 `human_id`、512 维特征（pgvector）、可选代表截图与 `first_seen_at`；`human_id` 重复返回 409。
- 新增人物存在性判断接口 `POST /person-profiles/exists`：接收 512 维探针特征与相似度阈值，按余弦相似度与全部档案比较，达到阈值（含等号）返回命中的 `human_id`；度量方法当前暂定余弦（见设计中的待确认项）。
- 新增事件上报接口 `POST /edge/recordings`：以 `manifest` JSON + `files` 上传一段录像与一个事件；仅 `interaction` 同时上报 `action_detail`（货架、层数与恰好 5 张图片），单事务写入录像、事件与动作详情。
- 新增 PostgreSQL + pgvector 数据库：按四表设计建库（`person_profiles`、`recordings`、`events`、`action_details`），特征用 `vector(512)` 存同一数据库。
- 新增单容器部署：后端应用与 PostgreSQL 中间件打包进**同一个 Docker 容器**，一条命令启动整套服务（含数据卷持久化）。
- 明确不在本范围：档案单查/列表、媒体与详情读取、多模态复核、包裹与丢失收敛、鉴权（MVP 直通，但所有路由经统一准入校验点）。

## Capabilities

### New Capabilities

- `person-profile-registry`: 人物档案的建档与基于特征向量及阈值判断档案存在（含重复 `human_id` 冲突、向量校验）。
- `edge-event-ingest`: 边缘事件上报，含录像/事件/动作详情/media 的校验、事务落库与 `interaction` 分支规则。

### Modified Capabilities

- （无既有 capability；`openspec/specs/` 当前为空，本次均为新建。）

## Impact

- 新增代码：`Backend/` 下的应用代码、数据库迁移、配置与 Dockerfile/compose。
- 新增依赖：Python 运行时与 Web 框架、PostgreSQL 驱动、图片解码、视频探测（ffprobe）等，全部随单容器镜像交付。
- 契约以 `Backend/docs/API_DESIGN.md` v0.3 与 `openapi.yaml` 为准；如实现中发现冲突，先修文档再改代码。
- 验收以三个接口的行为测试及单容器冷启动验证为准。

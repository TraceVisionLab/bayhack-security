# Proposal

## Why

`Frontend_web/FRONTEND_API.md` 新增了一整面前端只读接口（事件、人物、首页汇总、媒体、AI 追溯内部工具与 3D 孪生），但它只定义对外契约，没有在数据库侧证明：全部字段能否只用现有四表（`person_profiles`、`events`、`action_details`、`recordings`）支撑、派生口径如何计算、读路径要不要新索引。此前已按确认口径把结论写进 `Backend/docs/DATABASE_DESIGN.md` v0.3 并新增迁移 `002`，但那次工作发生在 OpenSpec 之外。本 change 把它正式收编为可评审、可验证、可归档的规格变更，避免设计结论只存在于文档与口头确认中。

## What Changes

- 更新 `Backend/docs/DATABASE_DESIGN.md` 至 v0.3：在四表字段不变的前提下，补齐前端字段映射（三类：持久化、关联、计算）、全部计算字段公式、主要查询骨架、媒体可用性口径与前端读路径索引章节。
- 新增迁移 `002_frontend_read_indexes.sql`：只新增 5 个 `CREATE INDEX` 支撑前端筛选、最新派生、窗口计数与孪生增量查询；`001_init.sql` 零改动。
- 明确延期设计（本 change 不建表）：可选辅助表 `cameras`、`shelves`、`agent_sessions`、`agent_messages` 只在设计文档中给出字段与启用条件，后续从迁移 `003` 起逐项评审；其中会话表启用前必须先改 `POST /agent/chat` 契约。
- 明确视频口径：录像按 MP4(H.264) 联调，数据库不存容器/编码字段；非该容器时的转码或播放方案不在本 change。
- 明确不在本范围：前端只读接口的路由实现（事件/人物/汇总/孪生/媒体/Agent）留待后续 change；给核心表新增列或业务 ID 幂等、设备状态与直播字段均为非目标。

## Capabilities

### New Capabilities
- `database-schema`: 数据库持久化结构与不变量（四表字段/约束/关系与迁移顺序）、前端派生字段不落库的计算口径、媒体路径与特征向量永不返回、前端读路径索引，以及辅助表延期启用条件。

### Modified Capabilities
- （无。）主规格 `openspec/specs/` 当前为空；既有进行中 change 的 `person-profile-registry`、`edge-event-ingest` 需求不变，本 change 只新增底层的 `database-schema` 能力，不修改其行为要求。**BREAKING**：无，核心四表字段、边缘接口契约均不变。

## Impact

- 文档：`Backend/docs/DATABASE_DESIGN.md` v0.2 → v0.3（第 4.2、6、8 节为主要新增内容）。
- 迁移：新增 `002`，执行器按文件名顺序在已有 `001` 之后应用（见 `app/db.py`）；已有部署只需补跑 `002`，无数据迁移。
- 数据库：`events` 新增 `(human_id, id DESC)`、`(action, id DESC)`、`(camera_id, id DESC)`、`(started_at, action)` 四个索引，`action_details` 新增 `(shelf_id, levels, event_id)` 一个索引；四表均为只追加写入、数据量小，写放大可接受。
- 接口与依赖：无新增代码依赖；前端查询接口的实现 change 将直接依赖本 change 的规格与索引。
- 验收：以真实 PostgreSQL(pgvector) 上应用 `001+002` 并对派生公式、关联筛选、在场派生、唯一约束的断言通过，及 `EXPLAIN` 命中新索引为准（见 tasks 验证项）。

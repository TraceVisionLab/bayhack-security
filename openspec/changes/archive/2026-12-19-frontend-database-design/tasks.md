# Tasks

## 1. 数据库设计文档与索引迁移

- [x] 1.1 更新 `Backend/docs/DATABASE_DESIGN.md` 至 v0.3：§3 四表字段与 `001_init.sql` 逐列一致，§4.2 写明 `002` 五个索引的名称与用途，§6 给出前端字段三分类映射、计算公式与查询骨架，§8 给出辅助表字段与启用条件，§9 固定迁移顺序，§10 记录 B/F 待确认项状态；验证：字段核对脚本输出「文档 §3 字段（名与序）与 `001` 完全一致」。
- [x] 1.2 新增 `Backend/migrations/002_frontend_read_indexes.sql`：恰好 5 条 `CREATE INDEX IF NOT EXISTS`，不含 ALTER/DROP/CREATE TABLE，`001_init.sql` 零改动；验证：按 `app/db.py` 切分逻辑拆分后 5 条语句均为 CREATE INDEX、索引名与文档 §4.2 一致，且 `git diff -- Backend/migrations/001_init.sql` 为空。

## 2. 规格一致性

- [x] 2.1 核对 `specs/database-schema/spec.md` 的 8 条 ADDED 需求与 `DATABASE_DESIGN.md` v0.3、`Frontend_web/FRONTEND_API.md` 第 2–6 节一致（派生公式、在场口径、`not_found`/`media_missing`、MP4 假定、辅助表延期）；验证：逐条需求对照表无差异，且 `openspec validate frontend-database-design` 通过。
- [x] 2.2 核对 Modified Capabilities 为空的依据：`openspec list --specs` 为空、前序 change 的 `person-profile-registry`/`edge-event-ingest` 需求未变；验证：两命令输出与 proposal 表述一致。

## 3. 数据库实跑验证

- [x] 3.1 在一次性 pgvector PostgreSQL 容器上应用 `001`+`002`，播种人物/录像/事件/关键帧后断言派生公式（时长、偏移、帧偏移、帧序）、货架关联与 `EXISTS` 筛选、人物最近事件与计数、在场三态、窗口计数、孪生增量、每摄像头最近事件与 `recording_id` 唯一约束；验证：断言脚本输出 `ALL ASSERTIONS PASSED`。
- [x] 3.2 以 `enable_seqscan=off` 对五类查询做 `EXPLAIN`（按人/动作/摄像头取最新、窗口分组计数、货架筛选），孪生增量走主键；验证：五条计划分别出现对应的 `002` 索引名。
- [x] 3.3 校验延期结构缺席：查询 `information_schema` 确认用户表恰为四张核心表，且 `events.camera_id`、`action_details.shelf_id` 无外键；验证：查询结果与之相符。

## 4. 回归与收尾

- [x] 4.1 运行后端单元测试回归（`test_validation`、`test_manifest`、`test_media`，在依赖齐全的环境中执行）；验证：全部通过（此前基线为 21 passed），集成测试所需完整容器栈（ffmpeg 等）不可用时如实记录未跑原因，不以单元结果冒充集成通过。
- [x] 4.2 审查最终 diff 并清理验证残留；验证：`git status` 仅含预期修改（设计文档、`002` 迁移、本 change 制品），`001` 无改动，一次性容器与临时脚本已删除。

## Workflow follow-up

- 评审通过后归档本 change（含前序 `implement-backend-three-interfaces` 的归档顺序），确认 `openspec/specs/database-schema/spec.md` 生成。
- 前端只读接口（事件/人物/汇总/媒体/孪生/Agent）另开后续 change 实现，直接引用本 change 的规格、查询骨架与 `002` 索引。

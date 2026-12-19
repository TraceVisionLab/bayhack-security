# Tasks

## 1. 数据迁移与接口实现

- [x] 1.1 新增迁移 `Backend/migrations/003_parcels.sql`：只建 `parcels`、`parcel_records` 与 `(parcel_id, occurred_at DESC, id DESC)` 索引，含单号/幂等键唯一与入/出库字段 CHECK；验证：`001`/`002` 的 `git diff` 为空，新库应用后用户表恰为六张且核心列集合不变。
- [x] 1.2 新增 `Backend/app/routes_parcels.py` 并在 `Backend/app/main.py` 注册：`POST /parcels/scan-records`（自动建档、出库须已登记且不带位置、幂等重放 200 / 异载荷 409）与 `GET /parcels/{parcel_no}`（派生状态/位置/取件码+流水），复用准入点、错误结构与校验助手；验证：单元导入无误，三接口成功与主要失败分支（422/404/409）均按 spec 响应。
- [x] 1.3 在同文件实现 `POST /parcels/lost-search`：锚点、默认/人工窗口与出库截断、跨录像收敛、覆盖计数与八种结论口径，纯只读；验证：固定样例（现行字段翻译）断言候选人/未知事件/覆盖计数与各错误分支一致，且查询前后各表行数不变。

## 2. 文档口径同步

- [x] 2.1 更新 `Backend/docs/DATABASE_DESIGN.md` 至 v0.4：新增两表结构与索引章节、迁移顺序改为 `001→002→003`（辅助表顺延 `004`）、「包裹暂停」改为已实现边界；验证：全文检索无「包裹暂停/003 预留辅助表」残留表述，四表字段与 `001` 逐列一致。
- [x] 2.2 更新 `Frontend_web/FRONTEND_API.md`：接口清单新增包裹三接口，第 7.2 节移除「包裹单号查询不支持」、改为已支持单号查询与候选收敛（无 Tier A、无责任结论）；验证：文档中单号查询相关表述与本 change spec 一致。

## 3. 模拟数据实测（集成）

- [x] 3.1 在一次性 pgvector PostgreSQL 容器上应用 `001+002+003`，以模拟样本走通扫码建档→单号查询→再次入库移位→出库全链；验证：每步状态/当前货架/层号/取件码派生正确，幂等重放不新增行、异载荷 409、出库带位置 422、未登记出库 404。
- [x] 3.2 以翻译后的固定样例断言丢失收敛：默认窗口命中候选 `candidates_found`、人工窗仅未知 `only_unknown_events`、出库截断右界、无入库 422、非法窗 422、未知单号 404（前导零不误命中）；验证：逐项断言通过且收敛前后核心表与包裹表行数不变。

## 4. 回归与收尾

- [x] 4.1 运行现有后端单元测试 (`test_validation`、`test_manifest`、`test_media`) 回归，并审查最终 diff；验证：全部通过（基线 21 passed），diff 仅含本 change 文件且 `001`/`002` 零改动。
- [x] 4.2 勾选本文件已完成项并复跑 `openspec validate add-parcel-tracking`；验证：校验通过，`status` 显示四件制品 complete。

## Workflow follow-up

- 评审通过后归档本 change（建议先归档 `frontend-database-design`，再同步 `parcel-tracking` 与 `database-schema` 主规格）。
- 多模态复核落地后，将收敛分层细化为 Tier A（`consistent` 优先）/B/C，本表结构不变。

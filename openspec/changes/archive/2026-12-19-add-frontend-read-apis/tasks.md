# Tasks

## 1. 共享助手与派生字段

- [x] 1.1 在 `Backend/app/validation.py` 增加查询/路径参数助手（未声明参数与重复参数 422、ASCII 整数解析与 int64 上限、游标与 `limit` 1–100、`action` 枚举、`levels` 1–20），并在 `Backend/tests/test_validation.py` 增补用例；验证：新增用例全部通过，非法输入均为 422 `validation_error` 且 `details.field` 指向参数名，既有 8 个用例不回归。
- [x] 1.2 新增 `Backend/app/derive.py`（`duration_ms`、秒级偏移、`captured_at` 解析、可用性与媒体 URL 拼装、Range 单段解析）与 `Backend/tests/test_derive.py`；验证：null 传播、不可解析时间戳返回 null、URL 百分号编码、Range 边界（0、`size-1`、`size`、起点大于终点、多段、后缀式）用例全部通过。

## 2. 事件列表、详情与首页汇总

- [x] 2.1 新增 `Backend/app/routes_frontend.py` 并在 `Backend/app/main.py` 注册，实现 `GET /events`（筛选 + 游标分页）与 `GET /events/{event_id}`（事件 + 录像 + 关键帧 + 人物封面可用性）；验证：`python -c "from app.main import app"` 可导入，路由表中出现两个路径，既有路由不变。
- [x] 2.2 新增 `Backend/tests/test_frontend_read_integration.py`（按 `test_parcels_integration.py` 的方式直接写库播种）并覆盖事件列表与详情：筛选、同行 `EXISTS`、分页 `next_cursor`、列表项字段、详情 `frames`/`person`/`offset_seconds`、404 与 422 分支；验证：在 pgvector 容器环境内 `python -m pytest tests/test_frontend_read_integration.py -q` 通过。
- [x] 2.3 在同文件实现 `GET /home/summary` 并补集成测试：窗口分组计数、`started_at` 为 null 不计入、默认 UTC 日窗口、`recent_events` 与 `latest_event_at` 不受窗口限制、只给一端 422；验证：同一 pytest 命令通过。

## 3. 人物列表与详情

- [x] 3.1 在 `Backend/app/routes_frontend.py` 实现 `GET /person-profiles` 与 `GET /person-profiles/{human_id}`（`{human_id:path}`，不 SELECT `feature`），并在 `Backend/app/main.py` 中让媒体路由先于查询路由注册；验证：应用可导入，两个路由出现在路由表中。
- [x] 3.2 补人物集成测试：分页与 `human_id` 精确筛选、派生 `latest_*` 与 `event_count`（含无事件人物）、详情 `recent_events` 前 10 条、未建档 404、百分号编码 `human_id` 命中、响应不含 `feature`/`cover_path`；验证：同一 pytest 命令通过。

## 4. 媒体分发

- [x] 4.1 新增 `Backend/app/routes_media.py` 并注册三个媒体接口（录像单段 Range 200/206/416、关键帧图片、封面图片），给 `ApiError` 增加可选 `headers` 并在统一处理器透传，文件只在媒体根目录内解析并分块流式读取；验证：应用可导入，三个路由出现在路由表中。
- [x] 4.2 新增 `Backend/tests/test_media_delivery_integration.py`：200/206/416 与 `Content-Range`/`Accept-Ranges`/`Cache-Control`/`Content-Type`、行缺失 `not_found` 与字节缺失 `media_missing` 的区分、空存储键、越出媒体根目录的键、查询前后表行数与文件不变、响应不含存储键；验证：在 pgvector 容器环境内 `python -m pytest tests/test_media_delivery_integration.py -q` 通过。

## 5. 回归与收尾

- [x] 5.1 全量回归：在 pgvector 容器环境内执行 `python -m pytest tests -q`（既有单元、边缘集成、包裹集成与本 change 新增用例）；验证：全部通过，因环境缺失而跳过的用例（如 ffmpeg 不可用）如实记录，不以单元结果冒充集成通过。
- [x] 5.2 审查最终 diff：仅含本 change 的新增文件与 `main.py`、`validation.py`、`errors.py` 的预期修改；验证：`git status` 与 `git diff --stat` 输出相符，`Backend/migrations/` 与 `Backend/requirements.txt` 零改动，既有路由文件零改动。
- [x] 5.3 勾选本文件已完成项并运行 `openspec validate add-frontend-read-apis`；验证：校验通过，`openspec status --change add-frontend-read-apis` 显示四件制品完成。

## Workflow follow-up

- 评审通过后由用户决定归档顺序（本 change 与 `frontend-database-design`、`add-parcel-tracking` 的主规格同步）。
- 孪生快照/增量与 Agent 对话（deepseek）另开 change，复用本 change 的 `derive.py` 与查询助手。
- `Backend/docs/openapi.yaml` 与 `API_DESIGN.md` 是否扩展到只读面另议。

# Tasks

## 1. 配置与数据库迁移

- [x] 1.1 `app/core/config.py` 新增 `REID_MODEL_VERSION`（默认 `osnet_x0_5_msmt17`）、门口/货架阈值组配置（env 可覆盖，默认值取比赛口径）、`recording_duration_tolerance_ms`（默认 1000）、查人/建档独立体积上限（默认 1 MiB）与占用保留秒数（默认 600）；同步 `.env.example` 与 `docker-compose.yml`。验证：构造 env 覆盖启动 App，读取配置值一致，非法阈值线在启动期或请求期被拒。
- [x] 1.2 新增 `migrations/006_person_templates.sql`：建 `person_templates` 表（`(profile_id, slot)` 唯一、`slot` 1–5 检查、`feature vector(512)`、`captured_at`/`model_version` 必填、索引 `(model_version, profile_id)`），删除 `person_profiles.feature` 旧列；附 `migrations/006_rollback.sql`（重建可空旧列并从 slot=1 回填）。验证：空库与「已应用 005」库顺序应用 001–007 成功，插入重复槽位被唯一约束拒绝，回滚脚本可执行。
- [x] 1.3 新增 `migrations/007_edge_dual_media.sql`：`recordings.annotated_file_path` 可空；`events.shelf_id/levels/review_reasons` 与检查约束（进出事件货架列为空、交互层只许 -1/1–20、无货架时层必为 -1、原因元素子集于四枚举且进出事件为空数组）；`action_details.annotated_image_path/captured_at` 可空、层数检查放宽至 -1 或 1–20；新增 `events(shelf_id, levels, started_at)` 索引；附 `007_rollback.sql`。验证：空库应用成功，违规插入（进出事件带层、数组含非法原因）被约束拒绝。
- [x] 1.4 在 `DATABASE_DESIGN.md` 部署章节写明升级前置：备份、确认目标库仅模拟数据后清空四表与媒体卷模拟文件、应用 006/007、旧代码在回滚窗口仅可读。验证：按文档在隔离库完整演练一次升级与一次回滚，回读行数与结构一致。

## 2. 校验层与 ReID 评分

- [x] 2.1 `app/domain/validation.py`：新增多向量批次校验（1–5 行、每行复用 float32 有限/非零校验、逐行 L2 归一化）与新契约共享对象校验（`captured_at` 1–5 个严格递增且与行数等长、`started_at < ended_at`、时刻在窗口内、`peers` 0–7 人且行对齐、缺测为 `null`）；`thresholds` 按动作校验字段组与取值域。验证：`tests/test_validation.py` 扩充用例覆盖逐项拒绝分支（全零行、行列不等长、时间不递增、出窗口、货架字段组越界）。
- [x] 2.2 新建 `app/domain/reid.py` 纯评分模块：行分（每档案模板最高至多 3 个余弦均值）、档案中位分、门口判定（`no_match/insufficient_support/ambiguous/matched` 顺序）、同机位占用互斥（进程内保留、可注入时钟）、货架逐时刻一对一贪心分配与会话绑定（连续 3 次、间隔 ≤1000ms、覆盖率 0.60、3 次反证解除）。验证：`tests/test_reid*.py` 单测覆盖门口四种结论、支持行数边界、领先边距恰好达线、占用在 100ms 内外、货架冷启动第 3 次绑定、覆盖不足、冲突留空与解除绑定。
- [x] 2.3 `app/domain/media.py` 的 `validate_image` 扩展返回 `(ext, width, height)`，`probe_video` 同步返回时长（内部签名变更，各调用点一并更新）。验证：现有媒体单测回归全过，新增用例断言两版图片分辨率比较所需的宽高与两版视频时长均可得。

## 3. 查人与建档（`app/routes/profiles.py`）

- [x] 3.1 重写 `POST /person-profiles/exists`：新请求契约解析（独立 1 MiB 上限、未知字段拒绝）、从 `person_templates` 按当前 `model_version` 精确取全量模板在 SQL 内计算余弦矩阵、调用 `reid.py` 整段判定、记录占用；响应为 `{exists, human_id, similarity, metric, decision}`。验证：`tests/test_api_integration.py` 覆盖空库、门口命中/低分/领先不足/支持不足、货架命中与冲突、被拒的旧载荷（单 `feature`、`similarity_threshold`）、超限 413。
- [x] 3.2 重写 `POST /person-profiles`：`profile` 新契约（`action` 必须 `in`、不含 `human_id`、`first_seen_at` 在窗口内）、服务端发号 `H{id}`（同事务回填）、整批写主行 + 模板（槽位按数组序，`captured_at/model_version` 落行）、可选 `cover` 沿用现有暂存与补偿。验证：集成测试覆盖建档 201 回执字段、无封面建档、0 行向量整单回滚、`action!=in` 拒绝、建档后立即查人命中新建 `human_id`。
- [x] 3.3 删除旧的单向量存在性查询路径与 `similarity_threshold` 回显，确认 `app/agent/tools.py` 与 MCP 工具不读取已删列。验证：全库搜索 `person_profiles.feature` 的 SELECT 已清零，后端全量测试无回归。

## 4. 双媒体事件上报（`app/routes/events.py`、`app/domain/manifest.py`）

- [x] 4.1 `manifest.py` 按新契约重写：双组集合与文件名/时间强校验（视频与图片正则、时间逐字一致、仅 MP4 扩展）、`action_detail` 0–5 帧与 `shelf_id` 可空、`levels` 只收 -1/1–20、`review_reasons` 必填枚举并与字段交叉校验（-1→含 `level_unknown`、帧数 <5 →含 `insufficient_frames`、无货架→含 `shelf_unknown` 且层 -1）、帧时间只须在录像窗口内且严格递增。验证：`tests/test_manifest.py` 扩充覆盖每条交叉规则与旧口径拒绝（恰好 5 帧、`levels=0`、缺 `review_reasons`）。
- [x] 4.2 `events.py` 改双组附件读取：`original_files`/`annotated_files` 分组按名成表、组内重名与组集合不一致分别报 `invalid_filename`/`file_set_mismatch`、两组合计上限、双视频探测与时长容差、同名图片双解码与分辨率一致性；旧 `files` 字段按未知字段 422。验证：集成测试覆盖跨组丢件、组内重名、文件名与时间不符、时长超差、分辨率不一致四种整包拒绝且无残留行或文件。
- [x] 4.3 落库与存储布局改造：单事务写录像双路径、事件行（含事件级 `shelf_id/levels/review_reasons`）、N 条动作详情（双版图片路径 + `captured_at`，明细货架层双写且与事件级一致）；文件按 `events/{event_id}/{original|annotated}/{videos|keyframes}/<basename>` 移动，`manifest.json` 仅内部留存；移动失败沿用补偿删除并清理事件目录。验证：集成测试断言三动作落库形状、回读 DB 与磁盘路径齐全、注入移动失败时无半包行且无孤立文件。
- [x] 4.4 `person_not_enrolled` 逻辑保持（非空 `human_id` 必须已建档、`camera_id` 不查台账）；201 回执四字段不变。验证：集成测试覆盖未建档人物 422、`human_id=null` 成功、台账外 `camera_id` 成功。

## 5. 读取面、媒体与查件（media / frontend / parcels / agent）

- [x] 5.1 `app/routes/media.py` 与 `app/domain/derive.py`：录像与关键帧端点支持 `variant=original|annotated`（缺省 original，非法值 422），标注版空键/缺文件按 `media_missing` 且不回退；`derive` 增加标注版 URL 派生。验证：`tests/test_media_delivery_integration.py` 覆盖双版本 GET/HEAD/Range、旧记录标注版 404、无参数 URL 与既有链接一致。
- [x] 5.2 `app/routes/frontend.py`：事件列表/详情改读事件级权威列（空列回退首行明细），列表项新增 `review_reasons`，`levels` 筛选接受 -1；详情 `recording` 新增 `annotated_media_available/annotated_media_url`，`frames[]` 用落库 `captured_at`（历史行文件名兜底）并新增标注双字段；`parse_levels_filter` 放开 -1。验证：`tests/test_frontend_read_integration.py` 覆盖未知层筛选、零帧交互详情、双版字段、历史行兜底时间与详情只读不变。
- [x] 5.3 `app/routes/parcels.py` 的 `lost-search`：精确命中与覆盖计数改读事件级列（历史回退明细）；同货架层未知事件入 `unknown_level_events` 待核单列并计 `unknown_level_event_count`，不混入候选与精确计数；结论优先级加入 `only_unknown_level_events`；货架未知只计数。验证：`tests/test_parcels_integration.py` 扩充固定样例覆盖精确命中、仅未知人物、仅未知层、零帧召回与只读不变（该文件有未提交改动，先人工确认其内容再叠加）。
- [x] 5.4 `app/agent/tools.py` 与 MCP 只读工具同步：筛选与详情改读事件级列、帧序号与标注可用性、未知层事件可被工具召回待核。验证：`tests/test_agent_integration.py` 相关用例通过，工具输出不含媒体路径键与向量。

## 6. 接口文档与部署说明

- [x] 6.1 重写 `Backend/docs/EDGE_API.md` 三接口章节（features 1–5、`thresholds` 覆盖、双组附件、文件名规则、`review_reasons` 交叉口径、错误码增补），以拟改版提案为底稿修订 `Backend/docs/openapi.yaml`（`features` 下限改 1、新增 `thresholds` 与 `variant`）。验证：按文档新样例对隔离后端逐个接口冒烟，请求全部被接受、旧样例返回预期 422。
- [x] 6.2 同步 `Backend/docs/API_DESIGN.md` 与 `DATABASE_DESIGN.md` 版本口径（v0.5），在部署与联调章节标注直接替换、旧载荷 422、`Idempotency-Key` 本期不支持（响应丢失先对账禁止盲重传）、占用状态单进程前提。验证：文档关键口径与代码常量（默认阈值、容差、保留时长）逐项核对一致。

## 7. 全链路验收

- [x] 7.1 在隔离测试地址用构造媒体跑完整链路：门口 `in` 查人 `no_match` → 建档取 `H1` → 货架 `interaction`（5 帧双版）查人 `matched` → 双组上报 201 → 详情回读双版本媒体可播 → `out` 上报；共 3 事件 3 录像 6 视频，DB 与私有文件按同一 `event_id` 回读齐全。验证：执行记录含回执、DB 行数与磁盘清单，与新契约逐字段对齐。
- [x] 7.2 异常分支验收：未知人事件、`levels=-1`、2 帧、零帧交互、跨组丢件、非法路径、旧载荷、超限与依赖故障；断言整包拒绝无残留、未知层事件在详情与查件待核区可见。验证：逐项用例输出与 spec 场景一一对应，暂无真实样片的时长/编码项标注「未验证，默认容差运行」。
- [x] 7.3 回归：运行后端全量测试（`python -m pytest tests -q`）与 `openspec validate edge-multitemplate-dual-media --strict`；比对结论次序与阈值默认值来源说明齐全。验证：全量测试通过（记录跳过项原因），OpenSpec 校验无错误。
- [x] 7.4 协调后续变更：在本变更新增的协调记录中列明 `add-qwen-video-review` 需同步的口径（帧数 0–5 非恰好 5、货架层改读事件级列、双版本媒体取用），待其单独修订后再继续其 apply；本任务只记录不直接改其文件。验证：协调条目已写入交接说明，后续变更归档前可见。

## Workflow follow-up

- 本变更归档（sync specs）前，先完成与进行中变更 `add-qwen-video-review` 的口径协调（任务 7.4），避免归档后的主规范与在途 delta 的帧数假设冲突。
- 设备切换顺序：先在隔离联调地址跑通任务 7.1–7.2，再整机切换两块板到新契约地址；切换后旧载荷直接 422，保留回滚库与回滚脚本。

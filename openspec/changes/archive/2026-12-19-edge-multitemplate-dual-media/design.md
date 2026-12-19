# Design

## Context

见 proposal.md。本文只记录实现决策。现状约束：FastAPI 同步路由（`app/routes/events.py`、`profiles.py`）在请求内读完并校验全部附件后单事务落库、用 `finalize_files` 逐个原子移动；`validate_feature` 已做 float32 有限性/非零校验但不归一化；`probe_video` 写临时文件跑 ffprobe 只返回扩展名；媒体目录以相对存储键拼接到 `media_root` 并校验不越界；迁移器（`app/core/db.py`）按文件名顺序执行 `migrations/*.sql`、执行完向 `schema_migrations` 记版本，无回滚机制；进行中变更 `add-qwen-video-review` 已落地 `005_video_analyses.sql` 且其任务仍在推进，假设交互恰好 5 帧并从 `action_details` 读货架层。

## Goals / Non-Goals

**Goals:**

- 三个边缘接口一次切换到多模板双媒体新契约，在隔离联调地址验证；旧载荷返回 422，不做双版本兼容。
- 比对算法集中在一个纯函数评分模块（输入全量模板分数矩阵，输出判定），路由层只负责解析、取数和落库，便于用固定样例逐步对照。
- 存储布局与读取口径统一：一个事件一个私有目录、组目录（original/annotated）× 类型目录（videos/keyframes），DB 只存相对键，manifest.json 仅内部留存审计、不对外提供下载。

**Non-Goals:**

- 不实现 `Idempotency-Key`、跨请求 ReID 追踪状态、特征导出接口、设备鉴权、H5 页面改动。
- 不实现多模态复核执行；仅保证零帧/未知层事件能被查件召回并带 `review_reasons` 供 qwen 变更消费。
- 不修改进行中 `add-qwen-video-review` 的代码与规划文件；其 0–5 帧与双媒体适配列为本变更上线后的协调任务（见 Migration Plan）。

## Decisions

### D1 直接替换路径与载荷，不做兼容期

沿用 `/api/v1` 三路径新载荷，旧字段（单 `feature`、设备 `similarity_threshold`、单组 `files`）一律按未知字段 422。理由：两块板尚未真实联调，隔离地址先行切换的成本低于长期双轨；变更单明确「两版不能混发、保留真实证据」。备选（双版本兼容、新路径并行）会让 manifest 解析出现两套分支且无法保证同名文件组配对一致性，否决。

### D2 特征存储：主表删旧列 + `person_templates` 子表

`person_templates(profile_id FK, slot 1–5, feature vector(512), captured_at, model_version)`，`(profile_id, slot)` 唯一。迁移 `006` 前置条件是部署方已备份并清空模拟库（本项目现阶段数据均为模拟数据，用户已确认可直接清除），不回填旧单特征；随后删除 `person_profiles.feature` 列。模板只追加不更新；建档整批写入，任一向量不合法整单失败。备选「主表保留 `feature` 镜像第 1 模板」会在直连替换下形成双数据源，否决。`model_version` 由服务端配置注入（默认 `osnet_x0_5_msmt17`），存量行无此标签问题，因为清空重采；将来模型真正变更时只查当前配置版本模板，避免跨空间余弦混算。

### D3 阈值两层来源：请求 `thresholds` 覆盖 + 服务端配置默认

`POST /person-profiles/exists` 与建档 `profile` 均不强制阈值；请求可选 `thresholds` 对象按 `action` 分组：门口字段 `best_score/no_match_below/margin/support_score/min_support_frames`，货架字段 `match_score/margin/hold_score/min_bound_observations/min_coverage`，未知字段或越界值 422 `validation_error`。缺省用 `Settings` 配置（env 可覆盖，默认值取变更单比赛口径：门口 0.75/0.60/0.10/0.70/3，货架 0.65/0.08/0.55/3/0.60）。理由：现场标定不用发版，且请求回执不回显阈值避免板端误依赖。行为细节（判定顺序）见 `person-reid-matching` delta spec，纯算法放新模块 `app/domain/reid.py`。

### D4 角色由 `action` 决定，`camera_id` 只做格式校验

`camera_id` 是后端预生成的唯一随机字符串，但本期所有接口不查配置台账：它只做既有 1–100 字符格式校验。门口规则只认 `in/out`，货架规则只认 `interaction`；建档只认 `in`。录像上报未配置机位不拒收。理由：用户已确认全部不校验、调用方决定建档时机；代价是机位台账无法在接口层防伪冒，文档须标注 MVP 仅受信内网、正式启用写入鉴权需绑定设备身份（不在本变更）。

### D5 建档不设服务端结论复查门槛

建档事务只生成 `human_id='H'||id`（插入主行取得 `id` 后同事务回填）、写 `first_seen_at/cover_path` 与全部模板，整批提交或回滚。没有 `no_match` 复查、没有 409 分支：调用方应在查人 `decision=no_match` 后才建档，误建重复档案的代价由调用流程承担。`first_seen_at` 只校验在 `[started_at, ended_at]` 内（板端已确认可保证），不要求等于 `captured_at[0]`。`cover` 仍为可选单图（PNG/JPEG ≤5 MiB），文件命名沿用 `person-covers/{human_id}.{ext}`。

### D6 双组文件按组集合校验，文件名即时间断言

表单 `original_files`、`annotated_files` 各为可重复文件字段。按组读取到 `dict[basename, bytes]`：组内重名保持现有 `invalid_filename`（422），每组 `set(names)` 必须等于清单声明集合（清单只声明一次文件名），否则 422 `file_set_mismatch`；两组合计字节受现有 `max_media_total_bytes` 约束。视频文件名正则 `^\d{8}T\d{9}Z_\d{8}T\d{9}Z\.mp4$`，图片 `^\d{8}T\d{9}Z\.(jpg|png)$`；文件名首段必须等于 `started_at`、末段等于 `ended_at`、图片段等于其 `captured_at`（格式化后逐字比较，不一致返回相应字段 422），仅允许 MP4（`probe_video` 后缀不为 mp4 时 422 `invalid_media`）。双视频时长与声明时长差均须 ≤ `recording_duration_tolerance_ms`（配置默认 1000）。同名双版图片用 `validate_image` 扩展返回 `(ext, width, height)` 比对分辨率。`probe_video` 需同步返回时长（内部函数签名扩展，现有调用方 adapters 一并更新）。

### D7 存储布局：`event-{event_id}/{group}/{videos|keyframes}/<basename>`

录像 DB 中 `file_path` 指向 original 视频新布局，`annotated_file_path` 指向 annotated 视频；帧 `image_path`/`annotated_image_path` 分别指向两组关键帧。`manifest.json` 以原始字节写入 `events/{event_id}/manifest.json` 只作内部审计留存（不注册下载路由）。存量已落库的旧布局路径继续按 DB 相对键读取（媒体端点不拼路径），新写路径只影响新请求。若事件目录创建失败或移动失败，沿用现有「DB 补偿删除 + 清理已移动文件」路径并清理事件目录。

### D8 货架权威列落在 `events`，明细列双写过渡

迁移 `007` 给 `events` 增加 `shelf_id TEXT NULL`、`levels INT NULL`（检查：`in/out` 时两者必须为 NULL；`interaction` 时 `levels` 只许 -1 或 1–20，`shelf_id` 为 NULL 时 `levels` 必须 -1）、`review_reasons TEXT[] NOT NULL DEFAULT '{}'`（检查元素子集于四枚举，`in/out` 必须为空数组）。写入时同值双写到每行 `action_details.shelf_id/levels`，并放宽明细 `levels` 检查至 -1 或 1–20、新写行必填 `captured_at`。理由：零帧交互没有明细行，货架层必须有事件级落点；qwen 变更在途代码仍从明细读货架层，双写保证其已完成功能不回退，待 qwen 适配事件级列后再单独清理明细列（本变更不删）。存量行迁移时按「事件首行明细」回填事件列；无明细的旧交互不造数，留空等待清空重采。

### D9 媒体 `variant` 参数向后兼容缺省 original

`GET/HEAD /recordings/{id}/media` 与帧媒体端点新增可选查询参数 `variant=original|annotated`，缺省 original 且 URL 不带参数（保持前端已存链接语义）；`variant=annotated` 取标注列，空键或文件缺失统一 404 `media_missing`，行不存在 404 `not_found`，非法值 422 `validation_error`。`derive.recording_media_url/frame_media_url` 按可用性拼 `?variant=annotated`。Range/HEAD 行为对两版本一致。

### D10 查件召回改事件级，未知层单列不用概率

`lost-search` 精确匹配、覆盖计数与不可达计数改查 `events.shelf_id/levels`（历史行事件列为空时回退首行明细查，以兼容直接替换前的存量模拟库）；新增 `unknown_level_events`（同货架、层 -1、时间窗内、尊重 `include_unknown_events` 对未知人物的控制、但有人物且层未知的事件始终单列待核区）与 `unknown_level_event_count`；结论优先级：`candidates_found > only_unknown_events > only_unknown_level_events > no_candidates_in_coverage`。货架未知（`shelf_id IS NULL`）事件本期只进覆盖计数（`published_recording_count` 已含），不单列。Tier A/B 排序保持现行（qwen 复核结论接入后由 qwen 变更调整）。

## Risks / Trade-offs

- [板端暂无真实样片，文件名/时长容差/分辨率一致性按联调整数实现] → 用构造媒体（真实 ffprobe/Pillow 可处理文件）覆盖正反例；真实样片到位后只校准配置容差与编码白名单，不改契约。
- [阈值可由请求动态覆盖，板端误传阈值可能绕过比赛口径] → `thresholds` 只接受本动作字段组，越界/未知字段 422；文档标注比赛默认值的来源与现场标定责任在部署方。
- [同机位占用进程内保存，重启即丢失且多进程部署不共享] → 现部署为单 uvicorn 进程（supervisord 无 `--workers`），任务中声明该前提；保留时长做成配置（默认 600 秒），正式多机部署前需改 DB 占用表（不在本变更）。
- [货架单请求判定无法恢复比赛跨窗口持续跟踪] → 本期明确局限：短窗口/断点后前两次支持未绑定可能回 `insufficient_support`，验收用例逐项标注；完整复现需后续有状态匹配变更。
- [迁移 006 删除 `feature` 列且要求先清空模拟数据，回滚旧代码不可直接读写] → 部署前强制备份；回滚脚本只恢复结构（重建可空 `feature` 列并从 slot=1 模板回填），旧代码在回滚窗口仅可读不可写，直至恢复备份库。迁移步骤写入 `DATABASE_DESIGN.md` 部署章节。
- [qwen 变更以恰好 5 帧与明细货架层为前提，与本变更的 0–5 帧及事件级权威列冲突] → 本变更不改其文件；Migration Plan 设协调关口：本变更合入后先修订 qwen 的 design/specs 中帧数与取数口径，再继续其 apply。

## Migration Plan

1. 隔离环境备份现有测试库；如需保留历史事件基线，先导出回读快照。**清空模拟数据**：在确认目标库仅含模拟数据后，删除 `action_details/events/recordings/person_profiles`（按外键序）与媒体卷模拟文件，或直接重建空库卷。
2. 应用 `006_person_templates.sql`（建模板表、删旧 `feature` 列、加索引）与 `007_edge_dual_media.sql`（双媒体路径、事件级货架列与约束、明细列放宽与 `captured_at`、回填表达式对空表为空操作），附 `006_rollback.sql`、`007_rollback.sql`。
3. 部署新代码（默认阈值用比赛口径常量，机位占用内存态随进程启动清空）；用新契约样例在隔离地址完成建档→查人→三动作上报→回放全链路（见 tasks 验收组）。
4. 切换两块板到新地址前，更新 `EDGE_API.md/openapi.yaml` 版本与配置（`REID_MODEL_VERSION`、阈值 env、时长容差 env），明确旧载荷 422。
5. 回滚：停新代码、恢复备份库（或执行回滚脚本并接受旧代码只读窗口），媒体双版本文件不删除（按相对键可继续读 original）。

协调关口：`add-qwen-video-review` 的 tasks 3.3/5.1 与 design 第 84 行等「取 5 行明细」口径，须在本变更归档后单独修订为「0–5 帧按 `captured_at` 序、货架层优先读事件列、双版本媒体辅助定位」，再继续 qwen apply；本变更 tasks 末尾设一条协调任务跟踪该修订，不直接编辑 qwen 文件。

# 数据库设计（PostgreSQL + pgvector）

> 状态：v0.5。依据：`Backend/docs/bayhack_table.xlsx`（Sheet1 四张表，唯一权威来源）、
> `Frontend_web/FRONTEND_API.md`（前端只读面）、`API_DESIGN.md`（边缘接口）、`openapi.yaml`、
> `Backend/docs/EDGE_REQUIREMENTS.md`（包裹与丢失收敛口径，经现行字段名对齐）。
> 核心表仍为四张，字段/类型/可空/约束与迁移 `001_init.sql` 完全一致，本版不改。
> 前端新增面只用「关联查询 + 计算字段」实现，见第 6 节；为支撑前端查询新增迁移 `002` 索引（第 4.2 节，只建索引、不改字段）。
> 包裹能力由迁移 `003` 新增 `parcels`、`parcel_records` 两表实现（第 3.5–3.6、6.5 节），外键只存在于这两张新表之间，不触碰核心四表。
> 004 启用 Agent 会话，005 启用独立视频分析表。机位与货架主表仍为预案。

## 1. 全局约定

| 项 | 约定 |
| --- | --- |
| 数据库 | PostgreSQL 14 及以上，启用 `vector` 扩展（pgvector） |
| 表 | 共 9 张业务表，含核心四表、两张包裹表、两张会话表和视频分析表 |
| 主键 | 视频分析表使用 event_id，其余业务表使用 id BIGSERIAL |
| 业务 ID | `human_id` 为唯一字符串，由边缘生成（1–100 字符、无控制字符），在人物档案表唯一，事件表与录像表引用它 |
| 向量 | `feature` 用 pgvector `vector(512)`（xlsx 标注“向量(512)”），类型上固定 512 维 |
| 层数 | `levels` 用 `SMALLINT`，1–20，自下而上（对 xlsx“长文本”的调整，已确认） |
| 路径 | `cover_path`、`image_path`、`file_path` 存服务端生成的私有存储键，不存客户端路径或 URL（对 xlsx“长文本”的调整，已确认）。这三个 `*_path` 列永不出现在任何前端响应中，前端只拿到媒体接口路径（见第 6.4 节） |
| 向量不出境 | `person_profiles.feature` 永不出现在任何前端响应、错误体与日志中；前端人物接口只返回档案字段与派生统计 |
| 时间 | `TIMESTAMPTZ`，对外 ISO 8601 UTC（`Z` 结尾、毫秒恒 3 位）；未知用 `null`，不用默认值 |
| 可空口径 | 按 xlsx 约束列：标“非空”的字段为 NOT NULL，其余字段可空；接口层另有必填校验，见 `API_DESIGN.md` |
| 外键删除 | 全部 `ON DELETE RESTRICT` |
| 前端读面不落库 | `FRONTEND_API.md` 的派生字段（时长、偏移、帧时间、在场、计数、最近事件等）全部为计算字段，不新增列、不新增表，在查询/响应组装层计算（公式见第 6.2 节） |
| 迁移 | `001` 建四表及初版索引；`002` 只新增前端读路径索引（`CREATE INDEX`，不含 ALTER/DROP/CREATE TABLE）；`003` 只新建包裹两表及一条流水索引（`CREATE TABLE` 仅限新表）。迁移执行器按文件名为序逐个执行（见 `app/db.py`） |

xlsx 字段名与本文列名的对应：事件表的“动作ID”取值为 `in` / `out` / `interaction`，本质是动作类型，列名用 `action`；动作详情表的“动作ID”为外键，列名用 `event_id`；录像表的“动作ID”同样是动作类型，列名用 `action`。

视频格式口径（`FRONTEND_API.md` Q-01，本次已确认）：按 **MP4(H.264)** 联调。数据库不存容器/编码字段，`file_path` 的扩展名来自入库时 `ffprobe` 探测结果（`app/media.py: probe_video`）；若边缘实际产出其他容器，前端播放兼容性另行评审（转码或播放方案），不在本表结构内解决。

## 2. 关系总览

```mermaid
erDiagram
    person_profiles ||--o{ events : "human_id"
    person_profiles ||--o{ recordings : "human_id"
    recordings ||--|| events : "recording_id（补充关联列，非空唯一）"
    events ||--o{ action_details : "event_id"
    parcels ||--o{ parcel_records : "parcel_id（仅新表之间）"
```

前端优先读取事件级货架和层号，历史行缺失时回退首条动作详情。

## 3. 表结构

“空”列：否 = NOT NULL，是 = 可空。基础四表建于 `migrations/001_init.sql`，`005` 新增视频分析表，`006`/`007` 按 v0.5 调整人物模板与双媒体/事件级货架列（见第 3 节各表与 9.5 节）。

### 3.1 `person_profiles` 人物档案表

门摄像头记录的人物档案，首次进来才建档。

| 字段 | 类型 | 空 | 约束与说明 |
| --- | --- | --- | --- |
| `id` | BIGSERIAL | 否 | 主键 |
| `human_id` | TEXT | 否 | 唯一。服务端生成 `H{id}`（与档案行同事务由自增 `id` 派生），边缘建档不再提交该值 |
| `cover_path` | TEXT | 是 | 代表截图的私有存储键；未上传截图时为空。永不原样返回，只返回封面可用性与媒体 URL |
| `first_seen_at` | TIMESTAMPTZ | 是 | 建档时间（首次看到该人的时间），由边缘上报 |

无更新、无删除接口（只追加）。相同特征允许各自建档，不做精确重复兜底。向量按模板存于 `person_templates`（见 3.1.1）。

#### 3.1.1 `person_templates` 人物模板表（迁移 `006` 新增）

每档案 1–5 条模板，槽位按建档数组序；比对只在当前 `model_version`（服务端配置 `REID_MODEL_VERSION`，默认 `osnet_x0_5_msmt17`）模板内进行，不同模型/预处理的向量不可比。

| 字段 | 类型 | 空 | 约束与说明 |
| --- | --- | --- | --- |
| `id` | BIGSERIAL | 否 | 主键 |
| `profile_id` | BIGINT | 否 | 外键 `person_profiles.id`，`ON DELETE CASCADE` |
| `slot` | SMALLINT | 否 | 槽位 1–5，`(profile_id, slot)` 唯一 |
| `feature` | VECTOR(512) | 否 | 该时刻的 512 维特征（服务端逐行 L2 归一化后存） |
| `captured_at` | TIMESTAMPTZ | 否 | 该模板采样时刻（建档探针 `captured_at`） |
| `model_version` | TEXT | 否 | 特征模型+预处理标识；变更模型须重建模板 |
| `created_at` | TIMESTAMPTZ | 否 | 默认 `now()` |

索引 `(model_version, profile_id)`。

### 3.2 `events` 事件表

记录人物行为和开始与结束的时间。事件必属一段录像，一段录像恰好一个事件。

| 字段 | 类型 | 空 | 约束与说明 |
| --- | --- | --- | --- |
| `id` | BIGSERIAL | 否 | 主键。前端列表/增量游标均以此为序（自增单调；孪生增量用 `id > after_id` 升序拉取） |
| `human_id` | TEXT | 是 | 外键 `person_profiles.human_id`。为空表示未识别到人物 |
| `action` | TEXT | 否 | 检查 `IN ('in','out','interaction')`，即 xlsx“动作ID”列的取值 |
| `camera_id` | TEXT | 是 | 看守摄像头编号（无摄像头主表，纯文本）。前端「设备详情」仅按此编号去重列表并展示该编号最近事件时间，不含在线/信号等状态字段 |
| `started_at` | TIMESTAMPTZ | 是 | 动作开始的绝对时间 |
| `ended_at` | TIMESTAMPTZ | 是 | 动作结束的绝对时间 |
| `recording_id` | BIGINT | 否 | 外键 `recordings.id`，非空唯一约束。事件必属一段录像；一段录像至多关联一个事件，由该唯一约束在数据库层保证；录像必有关联事件由上报单事务成对写入保证（见第 5 节）。xlsx 无此列，为关联录像与事件必需的补充列，已确认添加 |
| `shelf_id` | INTEGER | 是 | 事件级权威货架编号（迁移 `007`；`in`/`out` 为 null）。为 null 表示货架未知（仅 `interaction` 可出现） |
| `levels` | SMALLINT | 是 | 事件级权威层数：`interaction` 为 -1（未知层）或 1–20，`in`/`out` 为 null |
| `review_reasons` | TEXT[] | 否 | 事件级复核原因枚举数组，枚举 `[level_unknown, shelf_unknown, interaction_uncertain, insufficient_frames]`，默认空数组 |

一致性约束 `events_shelf_consistency`：`interaction` 行 `levels` 非空、`shelf_id` 为 null 时 `levels` 必须为 -1；`in`/`out` 的 `shelf_id`/`levels` 必须为 null、`review_reasons` 必须为空。动作详情行同步双写同一组值；历史行事件级列为空时读面回退首条详情行（见第 6.3 节）。

### 3.3 `action_details` 动作详情表

仅 `interaction` 事件有行，每事件 0–5 行，对应关键帧（不足 5 帧时 `events.review_reasons` 须含 `insufficient_frames`）；`in` / `out` 无行。`shelf_id`、`levels` 在各行内与事件级列双写一致；双版媒体各存一行内两个键，`captured_at` 列存帧绝对时间，行顺序（按 `id` 升序）即帧序。

| 字段 | 类型 | 空 | 约束与说明 |
| --- | --- | --- | --- |
| `id` | BIGSERIAL | 否 | 主键 |
| `event_id` | BIGINT | 否 | 外键 `events.id`，即 xlsx“动作ID（非空、FK）” |
| `shelf_id` | INTEGER | 是 | 货架编号（正整数，无货架主表） |
| `levels` | SMALLINT | 是 | 检查为空或 -1 或 1–20（`interaction` 行为 -1 或 1–20，与事件级列一致） |
| `image_path` | TEXT | 是 | 原始版关键帧私有存储键：`events/{event_id}/original/keyframes/{帧时间戳}.{ext}`，扩展名按解码格式 `jpg`/`png` |
| `annotated_image_path` | TEXT | 是 | 标注版关键帧私有存储键：`events/{event_id}/annotated/keyframes/{帧时间戳}.{ext}`（迁移 `007`） |
| `captured_at` | TIMESTAMPTZ | 是 | 帧绝对时间（迁移 `007`）。读面优先取列值，历史行为空时从文件名时间戳解析（第 6.2 节） |

“0–5 行”与各行 shelf_id/levels 双写一致由上报事务保证（接口层校验），表上不加延迟约束。

### 3.4 `recordings` 录像表

| 字段 | 类型 | 空 | 约束与说明 |
| --- | --- | --- | --- |
| `id` | BIGSERIAL | 否 | 主键 |
| `started_at` | TIMESTAMPTZ | 是 | 开始时间：片段第一帧的时间；动作开始前多留几秒 |
| `ended_at` | TIMESTAMPTZ | 是 | 结束时间：片段最后一帧的时间；动作结束后多留几秒 |
| `human_id` | TEXT | 是 | 外键 `person_profiles.human_id` |
| `action` | TEXT | 是 | 检查为空或 `IN ('in','out','interaction')`，即 xlsx“动作ID” |
| `file_path` | TEXT | 是 | 视频文件在私有存储中的键。永不原样返回，只返回播放 URL；浏览器直连播放按 MP4(H.264) 假定（见第 1 节），`Content-Type` 由服务端按存储键扩展名给出 |
| `annotated_file_path` | TEXT | 是 | 标注版视频私有存储键：`events/{event_id}/annotated/videos/{文件名}`（迁移 `007`；事件行建成后回填）。永不原样返回，媒体接口 `?variant=annotated` 读取；缺失时 404 `media_missing`，不回退原始版 |

`human_id` 与 `action` 与其事件行重复保存（xlsx 原样），写入时取同一次上报的同一组值。

### 3.5 `parcels` 包裹本体表（迁移 `003` 新增）

只存快递单号本体，状态与位置不落快照、全部从流水派生（第 6.5 节）。

| 字段 | 类型 | 空 | 约束与说明 |
| --- | --- | --- | --- |
| `id` | BIGSERIAL | 否 | 主键 |
| `parcel_no` | TEXT | 否 | 唯一，检查长度 1–100。全局唯一（已确认假设）；按文本精确匹配，保留前导零与大小写，不转数值 |
| `created_at` | TIMESTAMPTZ | 否 | 建档时间，默认 `now()` |

### 3.6 `parcel_records` 包裹流水表（迁移 `003` 新增）

快递员扫码上报的入/出库流水，是单号到货架、层号、取件码映射的唯一来源；只追加。外键只指向 `parcels.id`（`ON DELETE RESTRICT`），核心四表不引用本表、本表也不引用核心表。

| 字段 | 类型 | 空 | 约束与说明 |
| --- | --- | --- | --- |
| `id` | BIGSERIAL | 否 | 主键；与 `occurred_at` 共同决定派生排序（发生时间为主、id 决胜） |
| `parcel_id` | BIGINT | 否 | 外键 `parcels.id` |
| `client_record_id` | TEXT | 否 | 唯一，检查长度 1–100；扫码端生成的幂等键，同载荷重放返回原结果、异载荷 409 |
| `record_type` | TEXT | 否 | 检查 `IN ('inbound','outbound')` |
| `pickup_code` | TEXT | 是 | 取件码；`inbound` 非空、`outbound` 必 null（整行 CHECK 保证） |
| `shelf_id` | INTEGER | 是 | 货架编号；`inbound` 非空、`outbound` 必 null（正整数，无货架主表） |
| `levels` | SMALLINT | 是 | `inbound` 非空且 1–20、`outbound` 必 null（整行 CHECK + 值域 CHECK） |
| `occurred_at` | TIMESTAMPTZ | 否 | 扫码发生时间，由扫码端上报、后端强校验格式与时钟口径同边缘时间（D-07） |
| `created_at` | TIMESTAMPTZ | 否 | 落库时间，默认 `now()` |

首次入库扫码自动建档（`parcels` 与首条流水同事务）；出库扫码只接受已登记单号。再次入库即移位，旧流水不改写。

## 4. 索引

索引都是数据库的派生结构，不属于表字段；新增索引不改变任何列的类型、可空性与约束。为控制写放大，本次前端读路径只新增下表 `002` 的 5 个索引，初版索引全部保留不删。

### 4.1 初版索引（迁移 `001`）

| 表 | 索引 | 目的 |
| --- | --- | --- |
| `person_profiles` | `human_id` 唯一索引 | 建档判重、单查、事件外键 |
| `person_profiles` | `(id)` 主键 | 列表按建档顺序分页 |
| `events` | `(human_id)` | 按人回看事件 |
| `events` | `(recording_id)` 唯一索引 | 由录像查事件；非空唯一保证事件必有录像、一录像至多一事件 |
| `events` | `(started_at)` | 按时间检索 |
| `action_details` | `(event_id, id)` | 按事件取 5 帧并保持帧序 |
| `recordings` | `(human_id)` | 按人回看录像 |
| `recordings` | `(started_at)` | 按时间检索 |

不建向量 ANN 索引。特征导出后由边缘本地比对，后端不做相似搜索；存在性判断接口在库内逐行算余弦相似度（接口层行为，与前端读面无关）。

### 4.2 前端读路径索引（迁移 `002`，仅新增）

| 新索引 | 服务的查询 | 对应前端接口 |
| --- | --- | --- |
| `idx_events_human_id_id`（`events (human_id, id DESC)`） | 按人取事件列表（`id` 倒序）、每人最近一条事件、每人最近一条 `in`/`out`（在场派生） | 人物列表/详情、孪生快照 `persons` |
| `idx_events_action_id`（`events (action, id DESC)`） | 按动作筛选取最近事件、最近 20 条 interaction | 事件列表、孪生快照 `recent_interactions`、首页汇总最近事件 |
| `idx_events_camera_id_id`（`events (camera_id, id DESC)`） | 按摄像头取最近事件/事件列表、每个摄像头编号下 `id` 最大事件 | 实时预览降级、设备详情、孪生快照 `cameras` |
| `idx_events_started_at_action`（`events (started_at, action)`） | 时间窗口内按 `action` 分组计数（`started_at` 为空的事件天然不计入） | 首页汇总 `GET /home/summary` |
| `idx_action_details_shelf_levels_event_id`（`action_details (shelf_id, levels, event_id)`） | 按货架+层数（可独立按货架）关联筛选事件 | 事件列表、Agent 工具的 `scope` 筛选 |

其余前端查询用已有结构即可：全部列表按主键 `id` 游标分页（主键 B 树倒序扫描），孪生增量是 `id > after_id` 升序（主键正序），录像/事件互查走 `recording_id` 唯一索引，单事件取 5 帧走 `(event_id, id)`，人物按 `human_id` 单查走唯一索引。`levels` 单独筛选时上面的复合索引前导列缺失，靠后删选（黑客松规模可接受），不为它再加一个索引。

`002` 用普通 `CREATE INDEX IF NOT EXISTS`（与迁移执行器的事务内逐条执行方式一致）。若未来数据量大到建索引会阻塞写入，应由运维在迁移之外手动用 `CREATE INDEX CONCURRENTLY` 补/重建，索引名与本文保持一致即可。

### 4.3 包裹流水索引（迁移 `003`）

| 表 | 索引 | 目的 |
| --- | --- | --- |
| `parcel_records` | `idx_parcel_records_parcel_occurred_id (parcel_id, occurred_at DESC, id DESC)` | 按单号取最新流水（状态/位置派生、锚点与截断出库定位）；`parcels.parcel_no` 唯一索引支撑单号精确查询 |

## 5. 写入规则

| 规则 | 说明 |
| --- | --- |
| 一次上报的落库范围 | 一次 `POST /edge/recordings` 写 1 行 `recordings`、1 行 `events`、`interaction` 时另写 5 行 `action_details`，单个事务，要么全成要么全滚，不留半包 |
| 录像与事件成对 | 录像行与事件行在同一事务内成对写入，`events.recording_id` 指向该录像行。系统中不存在无事件的录像，也不存在无录像的事件，二者不能为空 |
| `human_id` 非空时 | 必须已建档（外键保证）；未建档整包拒绝，不自动建档 |
| `in` / `out` | 上报不带货架、层数与帧，`action_details` 不写行 |
| 媒体先校验后落盘 | 图片真实解码、视频可探测校验通过后才写存储键；失败整包回滚并清理暂存文件 |
| 路径生成 | 存储键全部由服务端生成，客户端只上传字节和文件名；文件名只接受安全 basename（不含 `/`、`\`、`..`、控制字符，≤255 字符） |
| 只追加 | 四张表均无 UPDATE/DELETE 业务路径，已发布事实不可覆盖（代码内仅在文件落盘失败时按整包补偿删除刚写入的行，见 `app/routes_events.py`、`app/routes_profiles.py`） |
| 前端读面只读 | 本版新增的前端接口与 Agent 内部工具均为只读查询，不写任何核心表；Agent 对话：无状态入口不落库（历史由前端全量传入），有状态入口将对话消息写入 `agent_messages`（迁移 004），同样不写核心表 |
| 包裹扫码上报 | `POST /parcels/scan-records` 在单个事务内可新建 `parcels` 行并写 1 行 `parcel_records`，只写包裹两表，核心四表不得写入；`client_record_id` 重放同载荷返回原结果、不新增行，异载荷 409 |
| 丢失收敛只读 | `POST /parcels/lost-search` 纯查询：读包裹两表定锚点/窗口，读 `events`+`action_details` 收敛候选；执行前后任何业务表行数不变 |

存储键模板：

| 对象 | 存储键模板 |
| --- | --- |
| 人物截图 | `person-covers/{human_id 的 URL 安全编码}.{ext}` |
| 上报清单留存 | `events/{event_id}/manifest.json`（仅内部审计，无下载路由） |
| 录像视频（原始版） | `events/{event_id}/original/videos/{客户端文件名}`，文件名形如 `{started}_{ended}.mp4`（时间戳等于清单声明时间） |
| 关键帧（原始版/标注版） | `events/{event_id}/{original\|annotated}/keyframes/{帧时间戳}.{ext}`（`ext` 按解码格式 `jpg`/`png`）；录像标注版同理存入 `annotated/videos/` |

存储为私有存储，不生成临时公网链接，媒体经后端接口读取。

## 6. 前端读面：字段映射、计算口径与查询骨架

本节是 `FRONTEND_API.md` 第 2–6 节在数据库侧的落点。所有前端字段只分三类：**持久化字段**（原样读列）、**关联字段**（经外键/关联表取列）、**计算字段**（应用层按公式算）。没有第四类——不存在为前端新加的列。

### 6.1 接口与数据来源对照

| 前端接口 | 用到的表与方式 | 备注 |
| --- | --- | --- |
| `GET /events` | `events` 主查（筛选列全在表内）+ `action_details` 关联取 `shelf_id`/`levels`；主键游标分页 | 筛选项与 `FRONTEND_API.md` 3.1 一一对应，未声明参数在接口层 422 |
| `GET /events/{event_id}` | `events` 单行 + 其 `recordings` 行 + 该事件 0–5 行 `action_details`（`id` 升序）+ 人物封面可用性 | `in`/`out` 时 `frames=[]`；`human_id` 为 null 时 `person=null` |
| `GET /person-profiles` | `person_profiles` 主查（不读模板向量）+ 每人事件派生（最近事件三元组、计数） | 列表按 `person_profiles.id` 倒序游标 |
| `GET /person-profiles/{human_id}` | 上一行全字段 + 该人 `events` 按 `id` 倒序前 10 条 | 无事件时派生三元组为 `null`、`event_count=0`、`recent_events=[]` |
| `GET /home/summary` | `events` 时间窗口分组计数 + 全表最近事件派生 | 窗口由前端按本地日界线换算 UTC 后传参；不传时服务端默认当前 UTC 日（口径在接口层，库内一律 UTC） |
| `GET /recordings/{recording_id}/media` | `recordings.file_path`（`variant=annotated` 时 `annotated_file_path`）定位私有文件，Range 转发；标注版缺失不回退原始版 | `file_path` 为空或文件不在存储中 → 404 `media_missing`；行不存在 → 404 `not_found`，两者须区分 |
| `GET /events/{event_id}/action-details/{action_detail_id}/media` | 先校验 `action_details.event_id` 与路径参数一致，再读 `image_path`（`variant=annotated` 时 `annotated_image_path`，缺失不回退） | 不属于该事件 → 404 `not_found`；行在但无文件 → `media_missing` |
| `GET /person-profiles/{human_id}/cover/media` | `person_profiles.cover_path` | 人物不存在 → `not_found`；无封面/文件缺失 → `media_missing` |
| `POST /agent/chat` | 内部只读工具查 `events`/`recordings`/`action_details`/`person_profiles`（不含模板向量） | 无状态入口：前端持历史全量传入，服务端不保存；有状态入口与会话接口见 `FRONTEND_API.md` 5.1.1；引用只能引用本轮工具实际查到的行（纪律在应用层，见 `FRONTEND_API.md` 5.3） |
| `GET /twin/snapshot` | `person_profiles` 全量 + 每人最近 `in`/`out` 派生在场；最近 20 条 interaction；`camera_id` 去重及每编号最近事件 | 在场只是派生标签：最近 `in`→`present`、`out`→`absent`、无 `in`/`out`→`unknown`；无 out 不等于仍在场，文案口径见 `FRONTEND_API.md` 6.1 |
| `GET /twin/events` | `events` 按 `id > after_id` 升序增量 | `after_id` 缺省 0；前端可见时每 5 秒轮询，隐藏暂停。坐标与入场点是前端静态配置（`FRONTEND_API.md` 6.3），库里只有 数字货架号、层号和文本相机编号 |
| `POST /parcels/scan-records` | 快递员扫码上报：入库登记单号/取件码/货架/层号（自动建档），出库只报单号；`client_record_id` 幂等 | 写 `parcels`（首次）+`parcel_records`；核心四表不写。见 6.5 |
| `GET /parcels/{parcel_no}` | 单号查询：派生状态、当前位置、取件码与升序流水 | 单号文本精确匹配（保留前导零/大小写），未登记 404 `parcel_not_registered` |
| `POST /parcels/lost-search` | 丢失收敛（纯只读）：锚点窗口内已知人物候选 + 未知事件单列 + 覆盖计数 | 见 6.5；不下责任结论、不输出概率分数 |

### 6.2 计算字段公式（全部不落库）

| 计算字段 | 公式或来源 | 为空条件 |
| --- | --- | --- |
| `duration_ms`（事件/录像） | `(ended_at − started_at)` 的毫秒整数，SQL 可写 `(EXTRACT(EPOCH FROM ended_at - started_at) * 1000)::bigint` | 任一时间为 null 时为 null（减法自动传播） |
| `offset_seconds` | `(events.started_at − recordings.started_at)` 的秒数，事件详情中挂在 `recording` 对象上 | 任一 `started_at` 为 null 时为 null |
| `frame_index` | 同事件内按 `action_details.id` 升序的序号 1–5，SQL 窗口函数 `ROW_NUMBER() OVER (PARTITION BY event_id ORDER BY id)` | 恒非空 |
| `captured_at`（帧时间） | 列优先：`action_details.captured_at` 非空取列值；为空（历史行）从 `image_path` 文件名时间戳段解析（最后一个 `/` 之后、第一个 `.` 之前，校验 `YYYYMMDDTHHmmssfffZ` 后转 ISO 8601） | 路径为空且列为空或时间戳段无法解析时为 null，不猜测 |
| `frame_offset_seconds` | `(captured_at − recordings.started_at)` 的秒数 | `captured_at` 或录像 `started_at` 为 null 时为 null |
| `cover_available` / `cover_url` | `cover_path` 非空为 true 并拼封面媒体路径，否则 false / null | 恒有布尔值 |
| `image_available` / `image_url` | `image_path` 非空为 true 并拼关键帧媒体路径，否则 false / null | 恒有布尔值 |
| `media_available` / `media_url` | `file_path` 非空为 true 并拼录像媒体路径，否则 false / null | 恒有布尔值 |
| `latest_event_id`、`latest_action`、`latest_started_at`（人物） | 该 `human_id` 在 `events` 中 `id` 最大一行的派生值 | 无事件时均为 null |
| `event_count`（人物） | `events` 中该 `human_id` 的行数 | 无事件时为 0 |
| `presence`（在场派生） | 最近一条 `in`/`out` 决定：`in`→`present`、`out`→`absent`、无 `in`/`out`→`unknown` | 见第 6.1 节口径 |
| `in_count`、`out_count`、`interaction_count`、`total_count` | 窗口 `started_at ∈ [time_from, time_to)` 内按 `events.action` 分组计数 | 恒为整数，可为 0 |
| `data_updated_at`、`latest_event_at` | `events.started_at` 最大值（忽略 null） | 表空或全 null 时为 null |
| `latest_event_id`（汇总/孪生） | `events.id` 最大值 | 表空时为 null |
| `next_after_id` | 本次增量返回事件 id 的最大值；无返回时原样回显入参 `after_id` | 恒为整数 |
| `generated_at` | 服务端生成本次响应的 UTC 时间（汇总、快照） | 恒非空 |

### 6.3 主要查询骨架（语义示意，实现以应用层为准）

事件列表货架层以事件级列为准（`events.shelf_id/levels`），事件级为空的历史行回退首条详情行（`COALESCE(e.shelf_id, d.shelf_id)`）；货架/层数筛选对有效值做等值匹配（`levels=-1` 表示未知层）：

```sql
SELECT e.*, COALESCE(e.shelf_id, d.shelf_id) AS shelf_id, COALESCE(e.levels, d.levels) AS levels,
       (EXTRACT(EPOCH FROM e.ended_at - e.started_at) * 1000)::bigint AS duration_ms
FROM events e
LEFT JOIN LATERAL (
  SELECT shelf_id, levels FROM action_details
  WHERE event_id = e.id ORDER BY id LIMIT 1
) d ON TRUE
WHERE e.id < :cursor                -- 游标：上页最后一条 id，首页不加此条件
  -- AND e.human_id = :human_id     -- 可选筛选，出现哪个拼哪个
  -- AND e.action = :action
  -- AND e.camera_id = :camera_id
  -- AND e.started_at >= :time_from AND e.started_at < :time_to
  -- AND e.recording_id = :recording_id
  -- AND COALESCE(e.shelf_id, d.shelf_id) = :shelf_id AND COALESCE(e.levels, d.levels) = :levels
ORDER BY e.id DESC
LIMIT :limit;
```

人物最近派生与孪生在场用 `LEFT JOIN LATERAL` 取该人 `id` 最大行（在场再限定 `action IN ('in','out')`）；首页计数是窗口内的分组计数，最近事件不跟窗口走；摄像头清单是编号去重后逐号取最大事件：

```sql
-- 在场: LEFT JOIN LATERAL (
--   SELECT action, started_at FROM events
--   WHERE human_id = p.human_id AND action IN ('in','out')
--   ORDER BY id DESC LIMIT 1) x ON TRUE
-- 首页计数: SELECT action, COUNT(*) FROM events
--   WHERE started_at >= :time_from AND started_at < :time_to GROUP BY action;
-- 摄像头: SELECT c.camera_id, e.id, e.started_at FROM
--   (SELECT DISTINCT camera_id FROM events WHERE camera_id IS NOT NULL) c
--   JOIN LATERAL (SELECT id, started_at FROM events
--     WHERE camera_id = c.camera_id ORDER BY id DESC LIMIT 1) e ON TRUE
--   ORDER BY c.camera_id;
-- 孪生增量: SELECT ... FROM events WHERE id > :after_id ORDER BY id ASC LIMIT :limit;
```

### 6.4 媒体可用性与路径口径

`*_available` 按「路径非空」派生（实现时另加 `<> ''` 空串兜底，防把事务内占位值当成真实文件）。路径非空但私有存储中无对应字节时，媒体接口回 404 `media_missing`，行级资源不存在才回 404 `not_found`。三个媒体 URL 由应用层用行主键/`human_id` 拼装（带 `/api/v1` 前缀，`human_id` 按 URL 规则百分号编码），前端只拼域名不再拼 Base URL；`cover_path`/`image_path`/`file_path` 本体永不下发。

### 6.5 包裹扫码、单号查询与丢失收敛

业务基线为 `Backend/docs/EDGE_REQUIREMENTS.md` 第 5.4/5.5、6.4、7.4、9 节，命名对齐现行库（`human_id`、整数 `id`、`levels`）。本节只读核心表、不写核心表；候选只表示窗口内在目标货架/层数有过交互的已知人物，不证明取走目标包裹，不下责任结论，不输出概率分数（`FRONTEND_API.md` 5.3 纪律同样适用）。

| 场景 | 派生与响应口径 |
| --- | --- |
| 包裹状态与位置 | 按 `(occurred_at, id)` 取最新流水：无→`pending`；最新为入库→`in_stock`，当前位置为该条 `shelf_id/levels`；最新为出库→`outbound`，当前位置为 null。`pickup_code`（响应当前码）取最新入库流水的取件码，出库后仍回该码供历史回看 |
| 扫码上报幂等 | `client_record_id` 全局唯一。载荷（单号、类型、取件码、货架、层号、发生时间）相同重放→200 原结果不新增行；任一不同→409 `parcel_record_conflict`。出库单号未登记→404 `parcel_not_registered`（不自动建档）；出库携带货架/层号/取件码→422 |
| 单号查询 | `GET /parcels/{parcel_no}` 文本精确匹配（保留前导零/大小写，不转数值）；未登记 404 `parcel_not_registered`；流水按 `occurred_at`、再 `id` 升序返回 |
| 收敛锚点 | `as_of` 前（缺省当前 UTC）按 `(occurred_at, id)` 最大入库流水的货架/层号/时间；无入库→422 `parcel_never_inbound`；锚点货架或层号为空→200 `location_incomplete` 且不做层级收敛（现行入库 CHECK 下不可达，保留防御分支） |
| 时间窗 | 默认 `[锚点时间, as_of)`；锚点后最早出库早于右界时截断右界并回显 `anchor_outbound_at`。人工窗两端必填、`window_start < window_end` 且 `window_end <= as_of`，否则 422 `invalid_window`；回显 `window_source=derived/manual` |
| 收敛与覆盖 | 命中＝`action='interaction'` 且 `events.started_at` 与窗半开相交、经 `action_details` 命中锚点货架+层号。已知人物按人分组（本期统一 `tier=B`，按末次交互时间倒序、`human_id` 升序），未知（`human_id` 为 null）事件单列。覆盖计数：`published_recording_count`＝窗内 interaction 事件的录像去重数，`uncovered_recording_count`＝货架/层号命中但 `started_at` 为 null 的录像去重数（不得计作无事件），`matched_event_count`＝命中事件数。结论枚举 `candidates_found/only_unknown_events/no_candidates_in_coverage/location_incomplete` 为 200，`parcel_not_registered` 为 404，`parcel_never_inbound/invalid_window` 为 422 |

## 7. 已知简化与边界（xlsx 口径）

以下能力 xlsx 未定义，本设计不实现，恢复时需另行评审，接口文档中不出现相关字段：

| 能力 | 现状 |
| --- | --- |
| 特征精确重复兜底、模型空间（model_name/version、dimensions、feature_sha256） | 已由迁移 `006` 落地为 `person_templates.model_version`：向量不再存档案单列，每模板带 `model_version`+`captured_at`，比对只在当前版本内进行；`feature_sha256` 与精确重复兜底仍无，相同特征可建多个 `human_id` |
| 上报幂等重放（清单摘要比对） | 无业务 ID 入库（事件、录像、帧只有自增 `id`），同一段录像重复上报会产生重复行；边缘断网补传必须避免重复发，或后续评审补业务 ID 列（补列需改核心表，须单独评审，不在本版） |
| 摄像头、货架主数据与配置版本校验 | 核心四表内无主表。`camera_id` 为文本、`shelf_id` 为正整数，不校验是否存在、是否在配置内；`levels` 只校验 1–20，不校验不超过货架层数。第 8 节有可选辅助主表设计，但不给现有列加外键 |
| 设备在线/离线、信号、固件、存储容量、分组 | 无此类字段。前端「设备详情」只列编号（事件去重）与最近事件时间（第 8 节辅助表亦刻意不存状态列，见下） |
| 直播流、云台、语音对讲、抓拍指令 | 无此类字段与接口。实时预览用最新录像回放降级（`FRONTEND_API.md` 4.3） |
| 多模态复核 | 见 8.4，按事件保存，包裹收敛仍使用原上报值 |
| 包裹单号与丢失收敛 | 已由迁移 `003` 的 `parcels`/`parcel_records` 实现单号查询与只读收敛（第 3.5–3.6、6.5 节）；候选仅表示窗口内目标货架/层数有过交互的已知人物，不作取件/责任归因，无多模态复核 Tier A 分层。无包裹—事件归属绑定字段，边缘单号扫码绑定事件另行立项 |

## 8. 辅助表设计（Agent 会话两表已由 004 落地，其余仍延期）

> 本节是已确认「允许另设辅助新表」口径下的设计预案：三组表与现有 4 表字段完全脱钩，Agent 会话两表已由迁移 `004` 落地并被对话接口调用（`add-agent-conversation`）；`cameras`/`shelves` 仍为预案、不写迁移、不被任何接口调用，逐项评审后从后续迁移起落库（包裹两表已由 `003` 落地，见第 3.5–3.6 节，不在本节范围）。设计原则有三：
>
> 1. **不给现有列加外键**：`events.camera_id` 为文本、`action_details.shelf_id` 为正整数，启用辅助表后也只在应用层可选校验，绝不回头给核心表加约束（避免影响现有字段口径与已上线数据）。
> 2. **自然键即现有编号**（`camera_id` / `shelf_id` 本身作主键），禁止再生成一列自增 `id` 与之双写另一套标识。
> 3. Agent 会话表已启用（迁移 004）：接口契约见 `FRONTEND_API.md` 5.1.1，采用独立有状态端点而非给无状态接口加 `session_id`，双入口并存。

### 8.1 `cameras` 摄像头登记表（可选）

前端现有页面只按事件里出现过的编号去重展示；此表是给将来「设备清单维护」用的登记册，不存任何实时状态（信号/在线/固件按 `FRONTEND_API.md` 7.2 明确不展示，与本表无关，将来若要存状态须另行评审）。

| 字段 | 类型 | 空 | 约束与说明 |
| --- | --- | --- | --- |
| `camera_id` | TEXT | 否 | 主键，取值域与 `events.camera_id` 完全一致（1–100 字符、无控制字符，应用层校验） |
| `display_name` | TEXT | 是 | 展示名（机位名），纯展示、不参与匹配 |
| `location_label` | TEXT | 是 | 位置文本标签，如「货架区东侧」。三维坐标仍归前端静态配置（`FRONTEND_API.md` 6.3），不进库 |
| `created_at` | TIMESTAMPTZ | 否 | 登记时间，默认 `now()` |
| `updated_at` | TIMESTAMPTZ | 否 | 展示字段维护时间，默认 `now()`，与登记册维护同事务更新 |

### 8.2 `shelves` 货架登记表（可选）

| 字段 | 类型 | 空 | 约束与说明 |
| --- | --- | --- | --- |
| `shelf_id` | INTEGER | 否 | 主键，取值域与 `action_details.shelf_id` 完全一致 |
| `display_name` | TEXT | 是 | 展示名，如「E3 货架」 |
| `max_level` | SMALLINT | 是 | 该货架实际层数上限，检查为空或 1–20。仅登记册信息：`action_details.levels` 的库级检查仍只有 1–20，「不超过本架层数」由应用层在启用后可选校验，核心表检查不变 |
| `created_at` | TIMESTAMPTZ | 否 | 登记时间，默认 `now()` |
| `updated_at` | TIMESTAMPTZ | 否 | 同 `cameras.updated_at` |

孪生场景里每个 `shelf_id/levels` 的三维坐标与每层 Y 值是前端静态映射配置（`FRONTEND_API.md` 6.3，数值以现场量测为准），后端不返回坐标；此表不存坐标，避免前后端双份真源。

### 8.3 `agent_sessions` / `agent_messages` Agent 会话表（已由迁移 `004_agent_sessions.sql` 落地，`add-agent-conversation`）

| 表 | 字段 | 类型 | 空 | 约束与说明 |
| --- | --- | --- | --- | --- |
| `agent_sessions` | `id` | BIGSERIAL | 否 | 主键 |
| `agent_sessions` | `title` | TEXT | 是 | 会话标题，前端可传或由首条提问截取 |
| `agent_sessions` | `created_at` | TIMESTAMPTZ | 否 | 默认 `now()` |
| `agent_sessions` | `updated_at` | TIMESTAMPTZ | 否 | 默认 `now()`，追加消息时更新 |
| `agent_messages` | `id` | BIGSERIAL | 否 | 主键；会话内顺序即 `id` 升序，满足「前端全量历史按时间升序」口径 |
| `agent_messages` | `session_id` | BIGINT | 否 | 外键 `agent_sessions.id`，`ON DELETE RESTRICT`（与全局口径一致；删会话须先删消息，接口层不提供删会话即可回避） |
| `agent_messages` | `role` | TEXT | 否 | 检查 `IN ('user','assistant')`，与 `POST /agent/chat` 的 `messages[].role` 枚举一致（不存 system） |
| `agent_messages` | `content` | TEXT | 否 | 消息正文（已停止轮次仍存已收部分并在应用层标注，不新增状态列） |
| `agent_messages` | `citations` | JSONB | 否 | 默认 `'[]'::jsonb`，检查 `jsonb_typeof(citations) = 'array'`；元素结构即 `FRONTEND_API.md` 5.3 的 citation 对象，引用行本体不复制进库、凭 `event_id` 等键回查核心表 |
| `agent_messages` | `created_at` | TIMESTAMPTZ | 否 | 默认 `now()` |

启用状态（`add-agent-conversation`）：条件已满足并落地——历史拉取与有状态对话接口见 `FRONTEND_API.md` 5.1.1（`POST /agent/sessions`、`GET /agent/sessions/{id}/messages`、`POST /agent/sessions/{id}/chat` 等）；采用独立有状态端点而非给无状态接口加 `session_id`，`POST /agent/chat` 保持原契约、不落库（双入口并存）；`FRONTEND_API.md` 5.1/7.2 的真源表述已同步修订。

### 8.4 视频分析

迁移 005 将异步任务与结果保存在同一行。`video_analyses.event_id` 是指向 `events.id` 的主外键，删除事件时级联清理。历史事件不回填。核心四表均不新增字段。

| 列 | 用途 |
| --- | --- |
| kind、status | description 或 interaction。pending、running、completed、failed |
| next_attempt_at、attempts、cycle_attempts | 领取时间、累计次数和本轮次数 |
| worker_id、lease_token、lease_expires_at | 仅 running 持有，过期后旧写入失效 |
| description、interaction_review、error_code | 成功描述、仅交互成功的 JSONB 复核对象、仅失败的受控错误 |
| created_at、updated_at、started_at、finished_at | 调度和执行时间，只有终态有完成时间 |
| model、model_version、prompt_version、policy_version、sampling、duration_ms、request_id、elapsed_ms、input_tokens、output_tokens | 服务商和采样信息、耗时与最近一次调用计量，未提供的数据为空 |

两个部分索引分别覆盖待执行的 (next_attempt_at,event_id) 和运行中的 lease_expires_at。复核结构与回放规则见 [视频分析](VIDEO_ANALYSIS.md)。

## 9. 迁移顺序

| 顺序 | 迁移 | 内容 |
| --- | --- | --- |
| 1 | `001_init.sql`（已落地） | 建 `person_profiles`、`recordings`、`events`、`action_details` 四表及初版索引（建表序为满足外键：人物、录像、事件、动作详情），并启用 `vector` 扩展 |
| 2 | `002_frontend_read_indexes.sql`（本版新增） | 只新增第 4.2 节 5 个前端读路径索引：`CREATE INDEX IF NOT EXISTS`，不改任何字段/约束，不删旧索引 |
| 3 | `003_parcels.sql`（本版新增） | 新建 `parcels`、`parcel_records` 两张包裹表及流水索引（建表序为满足外键：本体、流水）；不改核心四表任何字段/约束 |
| 4 | `004_agent_sessions.sql`（已落地） | 新建 `agent_sessions`、`agent_messages` 两表及 `(session_id,id)` 索引（建表序：会话、消息；外键仅存在于两者之间）；不改核心四表任何字段/约束。`cameras`、`shelves` 仍延期（第 8.1/8.2 节） |
| 5 | `005_video_analyses.sql` | 新增视频分析表及两个调度索引 |
| 6 | `006_person_templates.sql` | 新建 `person_templates`（每档案 1–5 条、`(profile_id,slot)` 唯一、`(model_version,profile_id)` 索引），删除 `person_profiles.feature` 旧列（模拟数据不回填） |
| 7 | `007_edge_dual_media.sql` | `recordings` 加 `annotated_file_path`；`events` 加权威 `shelf_id`/`levels`/`review_reasons` 与 `events_shelf_consistency` 约束并回填首条详情值；`action_details` 加 `annotated_image_path`/`captured_at`、层数检查放宽至 -1 或 1–20；新增 `events(shelf_id, levels, started_at)` 索引 |
| 8 | `008_numeric_shelf_ids.sql` | 三张表的货架号改为 INTEGER，范围 1–2147483647。层号保持 SMALLINT。同步转换消息引用与视频 observed 的货架号，保留空值和判定对象 |

升级前请备份并停写。旧货架号须为无前导零的十进制正整数。字母编号、越界等会触发事务回滚，需先明确映射再重试。迁移本身不清空数据。

## 9.5 部署升级与回滚（迁移 006/007）

v0.5 结构变化：迁移 `006` 新建 `person_templates`（每档案 1–5 条 512 维模板，含 `captured_at`/`model_version`，`(profile_id, slot)` 唯一）并删除 `person_profiles.feature` 旧列；迁移 `007` 为 `recordings` 增加 `annotated_file_path`、为 `events` 增加事件级权威 `shelf_id`/`levels`/`review_reasons` 及一致性约束、为 `action_details` 增加 `annotated_image_path`/`captured_at` 并放宽层数至 -1 或 1–20，同时新增 `events(shelf_id, levels, started_at)` 索引。

升级前置（直接替换，无兼容窗口）：

1. 备份数据库与媒体卷；确认目标库仅含模拟数据后清空 `person_profiles`/`person_templates`/`recordings`/`events`/`action_details` 与媒体卷模拟文件（旧单特征不回填）。
2. 停写新契约流量，应用 006/007（应用启动自动迁移；迁移运行器跳过文件名含 `rollback` 的脚本）。
3. 回滚窗口内旧代码只读：如需回滚，执行 `007_rollback.sql`（先）与 `006_rollback.sql`（后）并恢复备份；回滚后旧列 `feature` 由槽位 1 模板回填。

已在隔离库完整演练升级与回滚（约束拒绝、重复槽位拒绝、回滚后结构一致）。进程内同机位占用不落库，重启清空。

## 10. 待确认项

| 编号 | 事项 | 状态 |
| --- | --- | --- |
| B-01 | `events.recording_id` 为补充关联列，非空唯一（xlsx 无此列）；事件必属录像、录像必有事件，二者不能为空 | 已确认，`001` 已落地 |
| B-02 | 录像表 `action`、`human_id` 与事件表重复，是否接受冗余（xlsx 原样） | 本版沿用原样、写入取同一组值；前端读面以 `events` 为准，`recordings` 两列只作上报留痕 |
| B-03 | 上报无幂等、重复上报产生重复行，是否接受（边缘侧重试策略需配合） | 本版维持无业务 ID（不改核心表加列）；边缘补传前须自查避免重发 |
| B-04 | `first_seen_at`、`started_at`、`ended_at` 数据库层可空、接口层必填，是否接受 | 本版维持不变；前端派生字段对 null 时间一律按「未知」口径（见第 6.2 节） |
| F-01 | 录像容器/编码白名单，浏览器能否直连播放（`FRONTEND_API.md` Q-01） | 已定：按 MP4(H.264) 联调，库不存格式字段；实际若非此容器，另行评审转码/播放方案 |
| F-02 | 关键帧时间戳段是否恒为 `YYYYMMDDTHHmmssfffZ`（`FRONTEND_API.md` Q-02） | 已定：由入库存储键模板恒定生成（毫秒截断 3 位），反解析失败为 `null` |
| F-03 | `shelf_id`/`camera_id` 完整清单与场景坐标来源（`FRONTEND_API.md` Q-03） | 已知：后端只有事件里出现过的编号；坐标归前端静态配置。第 8 节登记表为可选预案，本期不建 |
| F-04 | 首页「今日」口径（`FRONTEND_API.md` Q-04） | 已知：前端换算本地日界线为 UTC 窗口传参，服务端不做时区换算；不传用 UTC 当日 |
| F-05 | 第 8 节辅助表何时启用 | 部分已定：Agent 会话两表已由迁移 `004` 落地（`add-agent-conversation`，有状态接口见 `FRONTEND_API.md` 5.1.1）；`cameras`/`shelves` 仍未定，逐项评审后再从后续迁移起 |

# 数据库设计（PostgreSQL + pgvector）

> 状态：草案 v0.1，待确认。依据：`EDGE_REQUIREMENTS.md`。
> 本文只给表格形式的设计，不含 SQL。确认后再产出 DDL 与迁移脚本。
> 配套文档：`API_DESIGN.md`、`openapi.yaml`。

## 1. 全局约定

| 项 | 约定 |
| --- | --- |
| 数据库 | PostgreSQL 14 及以上，启用 `vector` 扩展（pgvector） |
| 命名 | 表名复数 snake_case；主键、外键、唯一约束、检查约束的名字在写 DDL 时统一命名 |
| 绝对时间 | `TIMESTAMPTZ`，按 UTC 读写；对外是 ISO 8601 UTC，最多毫秒 |
| 偏移与时长 | `INTEGER` 毫秒 |
| 业务 ID | 调用方生成的 `TEXT`，1–100 字符，不含控制字符（下文记作 `ID_TEXT`） |
| 层数 | `SMALLINT`，自下而上 1–20，未知为 `NULL` |
| 枚举 | `TEXT` 加 `CHECK`，不用 PostgreSQL `ENUM`，方便增量迁移 |
| 向量 | pgvector 无定长 `vector` 加 `dimensions` 列，不把 512 写进类型 |
| 媒体 | 库内只存服务端生成的 `storage_key` 和 `media_status`（`available` / `missing`），字节放在私有存储 |
| 未知 | 一律 `NULL`，不用默认值伪装成已知 |
| 追加 | 事实表只追加，业务接口没有 UPDATE/DELETE 路径；`edge_interaction_reviews` 是唯一按状态机更新的表 |
| 外键删除 | 全部 `ON DELETE RESTRICT` |

## 2. 表清单

| 表 | 里程碑 | 用途 |
| --- | --- | --- |
| `cameras` | M2 | 摄像头登记 |
| `camera_configs` | M2 | 摄像头配置版本 |
| `shelves` | M2 / M4 | 货架主数据，含层数上限 |
| `camera_config_shelves` | M2 | 某个配置版本能覆盖哪些货架，用于校验上报 |
| `person_profiles` | M1 | 人物档案与特征 |
| `recordings` | M2 | 录像事实 |
| `events` | M2 | 事件事实 |
| `evidence` | M2 | 交互事件的 5 张关键帧 |
| `edge_interaction_reviews` | M3 | 多模态复核，独立于事件 |
| `review_embeddings` | M3 后置，可选 | 复核描述的文本向量 |
| `parcels` | M4 | 包裹本体 |
| `parcel_records` | M4 | 入库出库流水 |

配置类表（`cameras`、`camera_configs`、`shelves`、`camera_config_shelves`）没有写接口，由初始化脚本或运维命令维护，见 `API_DESIGN.md` 第 13 节假设 A-02。
## 3. 关系总览

```mermaid
erDiagram
    cameras ||--o{ camera_configs : "配置版本"
    camera_configs ||--o{ camera_config_shelves : "覆盖"
    shelves ||--o{ camera_config_shelves : "被覆盖"
    camera_configs ||--o{ recordings : "录制于"
    recordings ||--o{ events : "包含"
    shelves ||--o{ events : "zone_id"
    events ||--o{ evidence : "关键帧"
    events ||--o| edge_interaction_reviews : "复核"
    review_embeddings ||--o| edge_interaction_reviews : "描述向量"
    parcels ||--o{ parcel_records : "流水"
    shelves ||--o{ parcel_records : "位置"
    person_profiles }o..o{ events : "person_id，无外键"
```

## 4. 表结构

“空”列：否 = NOT NULL，是 = 可空。`ID_TEXT` 指 1–100 字符、不含控制字符的 TEXT。

### 4.1 `cameras`

| 字段 | 类型 | 空 | 约束与说明 |
| --- | --- | --- | --- |
| `camera_id` | ID_TEXT | 否 | 主键，如 `door-cam-1` |
| `name` | TEXT | 是 | 展示名 |
| `created_at` | TIMESTAMPTZ | 否 | 写入时间 |

### 4.2 `camera_configs`

| 字段 | 类型 | 空 | 约束与说明 |
| --- | --- | --- | --- |
| `camera_id` | ID_TEXT | 否 | 外键 `cameras` |
| `config_version` | ID_TEXT | 否 | 如 `v1` |
| `description` | TEXT | 是 | 备注 |
| `created_at` | TIMESTAMPTZ | 否 | 写入时间 |

主键 `(camera_id, config_version)`。配置版本一旦被录像引用就不再修改，要改货架清单就新建版本。

### 4.3 `shelves`

| 字段 | 类型 | 空 | 约束与说明 |
| --- | --- | --- | --- |
| `shelf_id` | ID_TEXT | 否 | 主键，如 `E3`。对外字段名是 `shelf_id`，在 `events` 里列名为 `zone_id` |
| `name` | TEXT | 是 | 展示名 |
| `level_count` | SMALLINT | 否 | 1–20，该货架的层数上限。上报和入库时校验 `shelf_level <= level_count` |
| `created_at` | TIMESTAMPTZ | 否 | 写入时间 |

### 4.4 `camera_config_shelves`

| 字段 | 类型 | 空 | 约束与说明 |
| --- | --- | --- | --- |
| `camera_id` | ID_TEXT | 否 | 与 `config_version` 组成外键 `camera_configs` |
| `config_version` | ID_TEXT | 否 | |
| `shelf_id` | ID_TEXT | 否 | 外键 `shelves` |

主键 `(camera_id, config_version, shelf_id)`。边缘上报时用它校验“货架在该摄像头配置版本内”（FR-E-02），丢失查询用它划定要检查的录像范围。
### 4.5 `person_profiles`（M1）

| 字段 | 类型 | 空 | 约束与说明 |
| --- | --- | --- | --- |
| `person_id` | ID_TEXT | 否 | 主键，边缘生成的随机串 |
| `feature` | `vector` | 否 | 无定长。写入前校验：所有分量有限（非 NaN、非 Inf）且不全为零 |
| `dimensions` | INTEGER | 否 | 检查 `dimensions = vector_dims(feature)` 且 `> 0`。当前模型空间为 512，配置白名单 `[512]` |
| `model_name` | TEXT | 否 | 模型空间标识，不同空间不得混用比对 |
| `model_version` | TEXT | 否 | 同上 |
| `feature_sha256` | TEXT | 否 | 小写十六进制 64 位，算法见下 |
| `cover_storage_key` | TEXT | 是 | 私有存储键，由服务端生成 |
| `cover_media_status` | TEXT | 否 | `available` 或 `missing`；没有上传截图时为 `missing` |
| `cover_content_type` | TEXT | 是 | `image/png` 或 `image/jpeg`，与 `cover_storage_key` 同空同非空 |
| `cover_sha256` | TEXT | 是 | 截图字节摘要，用于重放比较，与 `cover_storage_key` 同空同非空 |
| `first_seen_at` | TIMESTAMPTZ | 否 | 边缘首次看到该人的时间 |
| `source_camera_id` | ID_TEXT | 是 | 审计用，不建外键 |
| `created_at` | TIMESTAMPTZ | 否 | 后端写入时间，列表导出的排序与游标依据 |

约束与索引：

| 名称 | 内容 | 目的 |
| --- | --- | --- |
| 唯一 | `(model_name, model_version, feature_sha256)` | 精确重复兜底（FR-P-04），并发建档时由唯一约束裁决 |
| 检查 | `cover_storage_key IS NOT NULL` 当且仅当 `cover_media_status = 'available'` | FR-P-06 |
| 索引 | `(model_name, model_version, created_at, person_id)` | 增量导出：按空间过滤，按 `(created_at, person_id)` 升序翻页 |
| 向量索引 | 不建 | 一期边缘本地比对，不做服务端 ANN |

`feature_sha256` 算法：把特征逐值转成 IEEE 754 float32 小端字节，依次拼接，取 SHA-256。pgvector 以 float32 存储，这样摘要与落库值一致。把 `dimensions` 与模型空间排除在摘要外，它们由唯一约束的其他列承担。

截图状态说明：库内状态是写入时的状态。读取时如果存储里实际找不到文件，接口同样返回 404 `media_missing`，不会改库。

### 4.6 `recordings`（M2）

| 字段 | 类型 | 空 | 约束与说明 |
| --- | --- | --- | --- |
| `recording_id` | ID_TEXT | 否 | 主键，边缘生成 |
| `camera_id` | ID_TEXT | 否 | 与 `config_version` 组成外键 `camera_configs` |
| `config_version` | ID_TEXT | 否 | |
| `source_mode` | TEXT | 否 | 检查 `= 'sdk'`，保留列方便以后接入其他来源 |
| `started_at` | TIMESTAMPTZ | 是 | 边缘上报时必填。空表示未校准或无法换算，查询时计入覆盖缺口（FR-C-03） |
| `duration_ms` | INTEGER | 否 | 检查 `> 0`。等于 `ended_at - started_at`，`ended_at` 不落库 |
| `manifest_sha256` | TEXT | 否 | 清单规范化 JSON 的 SHA-256，用于幂等比较（见 API_DESIGN 7.3） |
| `video_sha256` | TEXT | 否 | 视频字节摘要 |
| `storage_key` | TEXT | 否 | 视频私有存储键，由服务端生成 |
| `media_status` | TEXT | 否 | `available` 或 `missing` |
| `publication_status` | TEXT | 否 | 检查 `= 'published'`。事务回滚后不留未发布行，该列只是兼容语义 |
| `created_at` | TIMESTAMPTZ | 否 | 后端写入时间 |

索引：`(camera_id, config_version)` 外键支撑；`(started_at)` 供丢失查询按时间窗过滤。
### 4.7 `events`（M2）

| 字段 | 类型 | 空 | 约束与说明 |
| --- | --- | --- | --- |
| `event_id` | ID_TEXT | 否 | 主键，边缘生成 |
| `recording_id` | ID_TEXT | 否 | 外键 `recordings` |
| `zone_id` | ID_TEXT | 是 | 外键 `shelves.shelf_id`。`shelf_interaction` 必填，`enter_zone` / `leave_zone` 必须为空 |
| `shelf_level` | SMALLINT | 是 | 1–20。`shelf_interaction` 必填，其余必须为空 |
| `person_id` | ID_TEXT | 是 | 空表示未识别到人物。**不建外键**：需求 7.2 要求兼容既有 `G` 编号命名空间；已建档校验在上报事务内由应用层完成（FR-E-04） |
| `track_key` | TEXT | 是 | 本期恒为 `NULL` |
| `event_type` | TEXT | 否 | `enter_zone` / `leave_zone` / `shelf_interaction` |
| `observation_status` | TEXT | 否 | 检查 `= 'candidate'` |
| `start_offset_ms` | INTEGER | 否 | 相对录像起点，`>= 0` |
| `end_offset_ms` | INTEGER | 否 | `>= start_offset_ms`，且不超过所属录像 `duration_ms`（跨表，应用层在发布事务内校验） |
| `detection_source` | TEXT | 否 | 检查 `= 'automatic'` |
| `summary` | TEXT | 是 | 本期恒为 `NULL` |
| `created_at` | TIMESTAMPTZ | 否 | 后端写入时间 |

约束与索引：

| 名称 | 内容 | 目的 |
| --- | --- | --- |
| 检查 | 当 `event_type = 'shelf_interaction'` 时 `zone_id` 与 `shelf_level` 非空；否则两者都为空 | FR-E-02 |
| 检查 | `person_id` 非空时无控制字符且长度 ≤ 100 | 放宽后的人物编号规则 |
| 索引 | `(zone_id, shelf_level, event_type, recording_id)` | 丢失查询：按货架、层数、类型过滤 |
| 索引 | `(recording_id)` | 回读录像的事件 |
| 索引 | `(person_id)` | 按人回看 |

事件的绝对时间不落库，用 `recordings.started_at + offset` 换算。

### 4.8 `evidence`（M2）

仅 `shelf_interaction` 事件有行，每个事件恰好 5 行。`enter_zone` / `leave_zone` 没有行。

| 字段 | 类型 | 空 | 约束与说明 |
| --- | --- | --- | --- |
| `evidence_id` | ID_TEXT | 否 | 主键，边缘生成 |
| `event_id` | ID_TEXT | 否 | 外键 `events` |
| `frame_index` | SMALLINT | 否 | 1–5，按时间升序编号 |
| `offset_ms` | INTEGER | 否 | 相对录像起点；同事件内严格递增，落在 `[0, duration_ms]` 内（需求 FR-E-03 只要求在录像窗口内，不要求在事件窗口内，见 A-15） |
| `bbox_json` | JSONB | 是 | 本期恒为 `NULL` |
| `storage_key` | TEXT | 否 | 私有存储键，由服务端生成 |
| `content_type` | TEXT | 否 | `image/jpeg` 或 `image/png`，由解码结果决定 |
| `sha256` | TEXT | 否 | 帧字节摘要 |
| `media_status` | TEXT | 否 | `available` / `missing` |
| `created_at` | TIMESTAMPTZ | 否 | 后端写入时间 |

唯一：`(event_id, frame_index)`、`(event_id, offset_ms)`。"每事件 5 行"由发布事务保证，不依赖延迟触发器。

### 4.9 `edge_interaction_reviews`（M3）

| 字段 | 类型 | 空 | 约束与说明 |
| --- | --- | --- | --- |
| `edge_review_id` | TEXT | 否 | 主键，服务端确定性生成：`edge-review:{recording_id}` |
| `event_id` | ID_TEXT | 否 | 外键 `events`，唯一（一事件至多一行） |
| `status` | TEXT | 否 | `pending` / `running` / `completed` / `failed` |
| `verdict` | TEXT | 是 | `consistent` / `inconsistent` / `inconclusive` |
| `observed_shelf_id` | ID_TEXT | 是 | 模型观察到的货架，不建外键（模型可能给出配置外的值） |
| `observed_shelf_level` | SMALLINT | 是 | 1–20 |
| `description` | TEXT | 是 | 模型给出的描述 |
| `model_key` | TEXT | 是 | 实际调用的模型名 |
| `model_version` | TEXT | 是 | |
| `embedding_id` | TEXT | 是 | 外键 `review_embeddings`，可选后置 |
| `error_code` | TEXT | 是 | 仅 `failed` 时有值，取受控码（API_DESIGN 第 9.3 节） |
| `attempts` | INTEGER | 否 | `>= 0`，默认 0，每次领取加 1 |
| `worker_id` | TEXT | 是 | 当前租约持有者 |
| `lease_expires_at` | TIMESTAMPTZ | 是 | 租约到期时间 |
| `created_at` | TIMESTAMPTZ | 否 | 随上报事务写入 |
| `started_at` | TIMESTAMPTZ | 是 | 最近一次领取时间 |
| `finished_at` | TIMESTAMPTZ | 是 | 进入终态的时间 |
| `updated_at` | TIMESTAMPTZ | 否 | 每次状态变更刷新 |

`edge_review_id` 取录像 ID 是因为一段录像至多一个事件（需求 2 节业务口径）。

状态一致性检查：

| 状态 | `verdict` | `error_code` | `worker_id` / `lease_expires_at` | `finished_at` | `started_at` |
| --- | --- | --- | --- | --- | --- |
| `pending` | 空 | 空 | 都空 | 空 | 可有（重试后保留上次值） |
| `running` | 空 | 空 | 都非空 | 空 | 非空 |
| `completed` | 非空 | 空 | 都空 | 非空 | 非空 |
| `failed` | 空 | 非空 | 都空 | 非空 | 非空 |

重置重试（`failed` 或租约过期的 `running` → `pending`）时清空 `verdict`、`error_code`、`finished_at`、租约字段，`attempts` 保留。

`observed_*`、`description`、`model_*` 只在 `completed` 时有值。`failed` 行的 `model_key` / `model_version` 记录失败那次调用用的模型，用于排障，所以失败时 `model_*` 可以非空。

索引：`(status, lease_expires_at)` 供 worker 领取；`(event_id)` 唯一约束已覆盖。领取用行级锁跳过已锁行（`FOR UPDATE SKIP LOCKED`），在短事务里把状态置为 `running` 并写租约，模型调用在事务外。

### 4.10 `review_embeddings`（M3 后置，可选）

编码未配置时本表为空，不影响复核终态。

| 字段 | 类型 | 空 | 约束与说明 |
| --- | --- | --- | --- |
| `embedding_id` | TEXT | 否 | 主键，服务端生成 |
| `embedding` | `vector` | 否 | 描述文本的向量，无定长 |
| `dimensions` | INTEGER | 否 | 等于 `vector_dims(embedding)` |
| `model_name` / `model_version` | TEXT | 否 | 编码模型空间 |
| `created_at` | TIMESTAMPTZ | 否 | |

本期不建 ANN 索引。
### 4.11 `parcels`（M4）

| 字段 | 类型 | 空 | 约束与说明 |
| --- | --- | --- | --- |
| `parcel_id` | ID_TEXT | 否 | 主键，调用方生成 |
| `parcel_no` | TEXT | 否 | 快递单号，1–100 字符，唯一。按文本原样保存，保留前导零和大小写，不转数值 |
| `created_at` | TIMESTAMPTZ | 否 | 后端写入时间 |

状态、位置、层数都不存在本表，全部从 `parcel_records` 派生（见第 5 节）。

### 4.12 `parcel_records`（M4）

| 字段 | 类型 | 空 | 约束与说明 |
| --- | --- | --- | --- |
| `record_id` | ID_TEXT | 否 | 主键，调用方生成，幂等键 |
| `sequence_no` | BIGINT | 否 | 唯一，数据库序列分配，全局单调递增，决定“最新一条” |
| `parcel_id` | ID_TEXT | 否 | 外键 `parcels` |
| `record_type` | TEXT | 否 | `inbound` / `outbound` |
| `shelf_id` | ID_TEXT | 是 | 外键 `shelves`。入库必填。出库为空（A-07） |
| `shelf_level` | SMALLINT | 是 | 见下方约束 |
| `operator_id` | ID_TEXT | 否 | 操作人编号，取自请求体（A-04），不校验身份 |
| `occurred_at` | TIMESTAMPTZ | 否 | 服务端写入时刻，不接受调用方传入（A-06）。入库时间就是它 |
| `created_at` | TIMESTAMPTZ | 否 | 与 `occurred_at` 同值，保留以便以后允许补录时分开 |

约束与索引：

| 名称 | 内容 | 目的 |
| --- | --- | --- |
| 检查 | `record_type = 'inbound'` 时 `shelf_id` 非空，`shelf_level` 为空或 1–20 | 数据库层允许历史无层数行；新入库由接口强制必填（FR-L-01） |
| 检查 | `record_type = 'outbound'` 时 `shelf_id` 与 `shelf_level` 都为空 | FR-L-01 |
| 唯一 | `sequence_no` | 排序依据 |
| 索引 | `(parcel_id, sequence_no)` | 取最新流水、取锚点 |
| 索引 | `(parcel_id, record_type, sequence_no)` | 取某时点前最近一次入库 |

写入规则（应用层，在同一事务内先对 `parcels` 行加锁再写流水，避免同一包裹并发写入时序号与状态判断错位）：

| 当前状态 | 允许写入 | 否则 |
| --- | --- | --- |
| `pending`（无流水） | 入库 | 出库返回 409 `invalid_state_transition` |
| `in_stock` | 出库 | 入库返回 409 `invalid_state_transition`（移库不在范围内，A-08） |
| `outbound` | 入库（重新入库） | 出库返回 409 `invalid_state_transition` |

幂等判断先于状态判断：同 `record_id` 已存在时，比较 `parcel_id`、`record_type`、`shelf_id`、`shelf_level`、`operator_id`，全部一致返回 200 原记录，任一不同返回 409 `record_conflict`（FR-L-02）。`occurred_at` 不参与比较。

## 5. 包裹状态派生

不建视图也不存冗余列，读取时按下表计算。

| 条件 | `status` | 当前位置 |
| --- | --- | --- |
| 该包裹没有流水 | `pending` | 空 |
| `sequence_no` 最大的一条是入库 | `in_stock` | 该条的 `shelf_id`、`shelf_level` |
| `sequence_no` 最大的一条是出库 | `outbound` | 空；同时返回“最近一次入库”的位置供历史回看 |

## 6. 丢失查询的数据访问路径

只读查询，事务内不写任何业务表（D-04）。使用只读事务，保证一次查询内各步看到一致的快照。

| 步骤 | 访问 | 依赖索引 |
| --- | --- | --- |
| 1 定位包裹 | `parcels` 按 `parcel_no` 精确等值 | `parcel_no` 唯一索引 |
| 2 取锚点 | `parcel_records` 取 `parcel_id` 下 `record_type='inbound'`、`occurred_at < as_of` 的 `sequence_no` 最大一条 | `(parcel_id, record_type, sequence_no)` |
| 3 取截断出库 | 锚点之后 `sequence_no` 更大且 `occurred_at < as_of` 的最早一条出库 | `(parcel_id, sequence_no)` |
| 4 覆盖统计 | 在窗内与 `recordings` 相交且其 `camera_config_shelves` 含目标货架的录像：`started_at` 非空的计入已纳入，空的计入未纳入 | `recordings(started_at)`、`camera_config_shelves` 主键 |
| 5 命中事件 | `events` 按 `zone_id`、`shelf_level`、`event_type='shelf_interaction'` 过滤，再用换算出的绝对时间与窗相交 | `events(zone_id, shelf_level, event_type, recording_id)` |
| 6 关联复核与封面 | 左连接 `edge_interaction_reviews`、`person_profiles` | 各自主键、唯一约束 |

相交的定义：事件绝对区间为 `[started_at + start_offset_ms, started_at + end_offset_ms]`，窗为半开区间 `[window_start, window_end)`。事件起点早于 `window_end` 且终点不早于 `window_start` 即纳入（A-09）。

## 7. 媒体存储键

| 对象 | 存储键模板 | 说明 |
| --- | --- | --- |
| 人物截图 | `person-covers/{sha256前 2 位}/{person_id 的 URL 安全编码}.{ext}` | 服务端生成，客户端无法指定 |
| 录像视频 | `recordings/{recording_id 的 URL 安全编码}/source.{ext}` | |
| 关键帧 | `recordings/{recording_id 的 URL 安全编码}/frames/{evidence_id 的 URL 安全编码}.{ext}` | 客户端文件名只用于校验与排序，不进入存储键 |

客户端提交的文件名只接受安全 basename：不含 `/`、`\`、`..`、控制字符，长度不超过 255。存储为私有存储，不生成临时公网链接，读取经后端接口转发。

## 8. 迁移顺序

从零建库，分四步。每一步可独立回滚到上一步的状态。

| 迁移 | 内容 | 对应里程碑 |
| --- | --- | --- |
| 001 | 启用 `vector` 扩展；建 `cameras`、`camera_configs`、`shelves`、`camera_config_shelves`、`person_profiles` | M1 |
| 002 | 建 `recordings`、`events`、`evidence` | M2 |
| 003 | 建 `review_embeddings`、`edge_interaction_reviews` | M3 |
| 004 | 建 `parcels`、`parcel_records` 与序列 | M4 |

M5（丢失收敛）不新增表。

## 9. 待确认项

本文依赖的假设 A-04、A-06、A-07、A-08、A-09 以及配置类表的维护方式，见 `API_DESIGN.md` 第 13 节。


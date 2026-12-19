# 数据库设计（PostgreSQL + pgvector）

> 状态：草案 v0.2，待确认。依据：`Backend/docs/bayhack_table.xlsx`（Sheet1 四张表）。
> 本文只给表格形式的设计，不含 SQL。确认后再产出 DDL 与迁移脚本。
> 配套文档：`API_DESIGN.md`、`openapi.yaml`。
> 本期范围外（暂停，不设计表）：多模态复核表、包裹表、丢失收敛相关表，恢复时另行评审。

## 1. 全局约定

| 项 | 约定 |
| --- | --- |
| 数据库 | PostgreSQL 14 及以上，启用 `vector` 扩展（pgvector） |
| 表 | 共 4 张：`person_profiles`（人物档案表）、`events`（事件表）、`action_details`（动作详情表）、`recordings`（录像表） |
| 主键 | 每张表 `id BIGSERIAL` 自增主键（xlsx 标注“长文本 PK、自增加”，按自增整数实现） |
| 业务 ID | `human_id` 为唯一字符串，由边缘生成（1–100 字符、无控制字符），在人物档案表唯一，事件表与录像表引用它 |
| 向量 | `feature` 用 pgvector `vector(512)`（xlsx 标注“向量(512)”），类型上固定 512 维 |
| 层数 | `levels` 用 `SMALLINT`，1–20，自下而上（对 xlsx“长文本”的调整，已确认） |
| 路径 | `cover_path`、`image_path`、`file_path` 存服务端生成的私有存储键，不存客户端路径或 URL（对 xlsx“长文本”的调整，已确认） |
| 时间 | `TIMESTAMPTZ`，对外 ISO 8601 UTC（`Z` 结尾、最多毫秒） |
| 可空口径 | 按 xlsx 约束列：标“非空”的字段为 NOT NULL，其余字段可空；接口层另有必填校验，见 `API_DESIGN.md` |
| 外键删除 | 全部 `ON DELETE RESTRICT` |

xlsx 字段名与本文列名的对应：事件表的“动作ID”取值为 `in` / `out` / `interaction`，本质是动作类型，列名用 `action`；动作详情表的“动作ID”为外键，列名用 `event_id`；录像表的“动作ID”同样是动作类型，列名用 `action`。

## 2. 关系总览

```mermaid
erDiagram
    person_profiles ||--o{ events : "human_id"
    person_profiles ||--o{ recordings : "human_id"
    recordings ||--|| events : "recording_id（补充关联列，非空唯一）"
    events ||--o{ action_details : "event_id"
```

## 3. 表结构

“空”列：否 = NOT NULL，是 = 可空。

### 3.1 `person_profiles` 人物档案表

门摄像头记录的人物档案，首次进来才建档。

| 字段 | 类型 | 空 | 约束与说明 |
| --- | --- | --- | --- |
| `id` | BIGSERIAL | 否 | 主键 |
| `human_id` | TEXT | 否 | 唯一。边缘生成的唯一字符串，即 xlsx“人物ID（唯一的）” |
| `feature` | `vector(512)` | 否 | 外观特征，非空 |
| `cover_path` | TEXT | 是 | 代表截图的存储键；未上传截图时为空 |
| `first_seen_at` | TIMESTAMPTZ | 是 | 建档时间（首次看到该人的时间），由边缘上报 |

无更新、无删除接口（只追加）。特征不设模型空间列、不做精确重复兜底，同特征不同 `human_id` 允许各自建档，这是 xlsx 简化口径的已知边界，见第 6 节。

### 3.2 `events` 事件表

记录人物行为和开始与结束的时间。事件必属一段录像，一段录像恰好一个事件。

| 字段 | 类型 | 空 | 约束与说明 |
| --- | --- | --- | --- |
| `id` | BIGSERIAL | 否 | 主键 |
| `human_id` | TEXT | 是 | 外键 `person_profiles.human_id`。为空表示未识别到人物 |
| `action` | TEXT | 否 | 检查 `IN ('in','out','interaction')`，即 xlsx“动作ID”列的取值 |
| `camera_id` | TEXT | 是 | 看守摄像头编号（无摄像头主表，纯文本） |
| `started_at` | TIMESTAMPTZ | 是 | 动作开始的绝对时间 |
| `ended_at` | TIMESTAMPTZ | 是 | 动作结束的绝对时间 |
| `recording_id` | BIGINT | 否 | 外键 `recordings.id`，非空唯一约束。事件必属一段录像；一段录像至多关联一个事件，由该唯一约束在数据库层保证；录像必有关联事件由上报单事务成对写入保证（见第 5 节）。xlsx 无此列，为关联录像与事件必需的补充列，已确认添加 |

### 3.3 `action_details` 动作详情表

仅 `interaction` 事件有行，每事件恰好 5 行，对应 5 张关键帧；`in` / `out` 无行。`shelf_id`、`levels` 在 5 行内取值相同；`image_path` 按帧的时间戳命名（见下方该列说明与第 5 节存储键模板），文件名中的时间戳随帧时间递增，行顺序（按 `id` 升序）即帧序 1–5。

| 字段 | 类型 | 空 | 约束与说明 |
| --- | --- | --- | --- |
| `id` | BIGSERIAL | 否 | 主键 |
| `event_id` | BIGINT | 否 | 外键 `events.id`，即 xlsx“动作ID（非空、FK）” |
| `shelf_id` | TEXT | 是 | 货架编号（无货架主表，纯文本） |
| `levels` | SMALLINT | 是 | 检查为空或 1–20 |
| `image_path` | TEXT | 是 | 关键帧图片的存储键，以帧时间戳命名：`action-details/{event_id}/{YYYYMMDDTHHmmssfffZ}.{ext}`。时间戳取该帧的 `captured_at`（UTC、毫秒恒为 3 位），如 `action-details/21/20261218T091000000Z.jpg`；帧时间严格递增，故同事件内文件名不重复且可按字典序排序。表内无 `captured_at` 列，帧的绝对时间仅编码在该文件名中 |

“恰好 5 行”由上报事务保证（接口层校验），表上不加延迟约束。

### 3.4 `recordings` 录像表

| 字段 | 类型 | 空 | 约束与说明 |
| --- | --- | --- | --- |
| `id` | BIGSERIAL | 否 | 主键 |
| `started_at` | TIMESTAMPTZ | 是 | 开始时间：片段第一帧的时间；动作开始前多留几秒 |
| `ended_at` | TIMESTAMPTZ | 是 | 结束时间：片段最后一帧的时间；动作结束后多留几秒 |
| `human_id` | TEXT | 是 | 外键 `person_profiles.human_id` |
| `action` | TEXT | 是 | 检查为空或 `IN ('in','out','interaction')`，即 xlsx“动作ID” |
| `file_path` | TEXT | 是 | 视频文件在私有存储中的键 |

`human_id` 与 `action` 与其事件行重复保存（xlsx 原样），写入时取同一次上报的同一组值。

## 4. 索引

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

不建向量 ANN 索引。特征导出后由边缘本地比对，后端不做相似搜索。

## 5. 写入规则

| 规则 | 说明 |
| --- | --- |
| 一次上报的落库范围 | 一次 `POST /edge/recordings` 写 1 行 `recordings`、1 行 `events`、`interaction` 时另写 5 行 `action_details`，单个事务，要么全成要么全滚，不留半包 |
| 录像与事件成对 | 录像行与事件行在同一事务内成对写入，`events.recording_id` 指向该录像行。系统中不存在无事件的录像，也不存在无录像的事件，二者不能为空 |
| `human_id` 非空时 | 必须已建档（外键保证）；未建档整包拒绝，不自动建档 |
| `in` / `out` | 上报不带货架、层数与帧，`action_details` 不写行 |
| 媒体先校验后落盘 | 图片真实解码、视频可探测校验通过后才写存储键；失败整包回滚并清理暂存文件 |
| 路径生成 | 存储键全部由服务端生成，客户端只上传字节和文件名；文件名只接受安全 basename（不含 `/`、`\`、`..`、控制字符，≤255 字符） |
| 只追加 | 四张表均无 UPDATE/DELETE 业务路径，已发布事实不可覆盖 |

存储键模板：

| 对象 | 存储键模板 |
| --- | --- |
| 人物截图 | `person-covers/{human_id 的 URL 安全编码}.{ext}` |
| 录像视频 | `recordings/{recording_id}/source.{ext}` |
| 关键帧 | `action-details/{event_id}/{帧时间戳}.{ext}`，如 `action-details/21/20261218T091000000Z.jpg` | 帧时间戳为该帧 `captured_at` 的 UTC 紧凑格式 `YYYYMMDDTHHmmssfffZ`；`ext` 按解码格式取 `jpg` / `png`。客户端帧文件名不进入存储键 |

存储为私有存储，不生成临时公网链接，媒体经后端接口读取。

## 6. 已知简化与边界（xlsx 口径）

以下能力 xlsx 未定义，本设计不实现，恢复时需另行评审，接口文档中不出现相关字段：

| 能力 | 现状 |
| --- | --- |
| 特征精确重复兜底、模型空间（model_name/version、dimensions、feature_sha256） | 无。`vector(512)` 只固定维度；相同特征可建多个 `human_id`，不同模型特征混在同一列由边缘自律 |
| 上报幂等重放（清单摘要比对） | 无业务 ID 入库（事件、录像、帧只有自增 `id`），同一段录像重复上报会产生重复行；边缘断网补传必须避免重复发，或后续评审补业务 ID 列 |
| 摄像头、货架主数据与配置版本校验 | 无主表。`camera_id`、`shelf_id` 为纯文本，不校验是否存在、是否在配置内；`levels` 只校验 1–20，不校验不超过货架层数 |
| 多模态复核（`edge_interaction_reviews`） | 暂停 |
| 包裹与丢失收敛（`parcels` 等） | 暂停 |

## 7. 迁移顺序

从零建库，一次建齐四张表：迁移 `001` 建 `person_profiles`、`recordings`、`events`、`action_details` 及全部索引，并启用 `vector` 扩展。

## 8. 待确认项

| 编号 | 事项 |
| --- | --- |
| B-01 | 已确认：`events.recording_id` 为补充关联列，非空唯一（xlsx 无此列）；事件必属录像、录像必有事件，二者不能为空 |
| B-02 | 录像表 `action`、`human_id` 与事件表重复，是否接受冗余（xlsx 原样） |
| B-03 | 上报无幂等、重复上报产生重复行，是否接受（边缘侧重试策略需配合） |
| B-04 | `first_seen_at`、`started_at`、`ended_at` 数据库层可空、接口层必填，是否接受 |

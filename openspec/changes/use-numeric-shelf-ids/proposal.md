# 货架号和层号统一使用整数

## Why

包裹和事件靠货架号、层号匹配。现有层号已为整数，货架号却接受任意文本，导致同一位置可能用不同格式登记和查询。

## What Changes

- **BREAKING** 将包裹流水、事件和动作详情的 `shelf_id` 统一为正整数。JSON 请求按数字校验，查询参数按十进制解析，响应使用数字。
- 已知层号取 1–20，事件保留未知层 -1 和已有空值规则。单号和取件码继续按字符串处理。
- 同步适配入库、出库查询、丢件追溯、边缘上报、事件筛选、视频复核、Agent 工具、历史引用与 H5 对话页。
- 本机备份后仅清空 `parcels` 和 `parcel_records`，不回填模拟数据。保留其他业务记录。通用迁移不清空任何表，遇到无法判定的旧编号时整批回滚。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

- `database-schema` 统一三张表的货架列及历史结构化数据的数值类型。
- `parcel-tracking` 约束入库参数、当前位置、流水和丢件查询锚点。
- `edge-event-ingest` 校验事件及关键帧的数字货架号。
- `event-read-api` 统一筛选和读接口的字段类型。
- `agent-conversation` 统一范围、工具参数和引用的传输类型。
- `video-analysis` 按整数解析和比对画面中可确认的货架号。

## Impact

涉及 PostgreSQL 迁移、FastAPI 路由与领域校验、MCP、视频复核、接口文档和测试。H5 修改真实数据类型与解析，仓库内回放工具同步调整上报值。外部边缘端需同步更新 JSON 请求。

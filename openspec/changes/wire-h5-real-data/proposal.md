# Proposal

## Why

master 上的 H5 默认展示内置 mock 数据，切到 real 模式后调用的 `/user`、`/device-groups`、`/cameras`、`/recordings`、`/alarm-messages`、`/review-records` 后端并不存在，页面必然失败；同时前端事件类型是本地偏移模型，与后端游标分页契约不匹配，实时预览是 Canvas 程序化绘制的假画面。后端已提供真实的 `/home/summary`、`/events`、`/events/{id}`、`/person-profiles` 与媒体接口（本地容器实测有数据），现场只有一个驿站、两个机位且没有直播流，需要先把真实数据链路接通。

## What Changes

- **BREAKING** H5 默认数据源改为真实后端，移除站点上下文对分组/设备/录像列表的批量加载与默认 mock 回退；请求失败或无数据时按区域提示，不再静默展示样例数据。AI 追溯已有的显式开发开关（`VITE_TRACE_MODE=mock`）保留。
- 首页接入后端汇总（按浏览器本地今日窗口计数）与最近事件；门口、货架两个机位固定展示，进出（`in`/`out`）归门口、交互（`interaction`）归货架，事件保留原始 `camera_id` 供核查。
- 事件列表使用后端游标分页：全部事件、货架（`action=interaction`）、门口（`in`、`out` 两路游标合并）；事件详情展示关联录像、关键帧、人物封面与视频分析，并按服务端偏移定位播放。
- 双路预览循环播放由两段本地素材转码生成的静音 H.264 MP4（门口、货架各一段），沿用实时监控 LIVE 样式，不显示回放提示与预览进度条；预览与事件证据严格分离。
- 人物档案、消息与“我的”页面改用真实人物与事件数据；嵌入式 3D 孪生固定 `source=api`，不再回退自带回放。
- 隐藏后端不支持的模拟状态、在线状态、告警、人工审核与设备控制入口；登录会话（本地手机号）与检测到的人物档案分区展示，互不混淆。
- 更新 `Frontend_web/FRONTEND_API.md` 与 H5 README 的页面—接口对照与预览素材说明。

## Capabilities

### New Capabilities
- `station-monitoring`: 单驿站双机位的真实数据展示、双路预览播放与事件证据核查行为。

### Modified Capabilities
- 无。后端读接口、媒体接口与 Agent 会话契约不变，仅新增前端消费侧能力。

## Impact

影响范围限于 `Frontend_web/H5`（API 客户端、站点上下文、页面、预览/孪生组件、样式、构建脚本与测试）与两份前端文档；预览派生文件在构建时由 FFmpeg 生成且不入 Git。无需数据库迁移、不修改边缘上报协议、不部署直播服务。既有未归档变更 `frontend-read-api-layer` 仅定义独立接口层且无页面接入，本变更直接复用现有请求工具落地页面，不改动其原文。

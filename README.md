<div align="center">

<img src="Frontend_web/H5/public/favicon-tracescope.png" alt="TraceScope Vision" width="120" />

# TraceScope Vision

**BayHack Security：面向快递驿站的边缘视觉安防与包裹追溯系统**

门口认人，货架取证，后端复核，对话追溯。每个结论都能回到具体的事件、录像和关键帧。

[![BayHack 2026 企业原生AI共创奖](https://img.shields.io/badge/%F0%9F%8F%86_BAYHACK_2026-%E4%BC%81%E4%B8%9A%E5%8E%9F%E7%94%9FAI%E5%85%B1%E5%88%9B%E5%A5%96-2ea44f?style=for-the-badge)](https://github.com/TraceVisionLab/bayhack-security)
[![BayHack 2026 落地潜力奖](https://img.shields.io/badge/%F0%9F%8F%85_BAYHACK_2026-%E8%90%BD%E5%9C%B0%E6%BD%9C%E5%8A%9B%E5%A5%96-f39c12?style=for-the-badge)](https://github.com/TraceVisionLab/bayhack-security)
[![BayHack 2026 生活方式奖](https://img.shields.io/badge/%F0%9F%8F%85_BAYHACK_2026-%E7%94%9F%E6%B4%BB%E6%96%B9%E5%BC%8F%E5%A5%96-8e44ad?style=for-the-badge)](https://github.com/TraceVisionLab/bayhack-security)
[![BayHack 2026 硬件奖](https://img.shields.io/badge/%F0%9F%8F%85_BAYHACK_2026-%E7%A1%AC%E4%BB%B6%E5%A5%96-2980b9?style=for-the-badge)](https://github.com/TraceVisionLab/bayhack-security)

**大湾区黑客松 BayHack 2026 获奖项目**：企业原生 AI 共创奖 · 落地潜力奖 · 生活方式奖 · 硬件奖

**在线演示**：[产品介绍页](https://tracevisionlab.github.io/bayhack-security/) · [H5 操作界面](https://tracevisionlab.github.io/bayhack-security/h5/)（演示数据）

[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](LICENSE)
![Backend](https://img.shields.io/badge/Backend-FastAPI%20%2B%20PostgreSQL-009688)
![Frontend](https://img.shields.io/badge/Frontend-React%2019%20%2B%20Vite-61DAFB)
![Edge](https://img.shields.io/badge/Edge-Jetson%20Nano%20%7C%20RK3568-76B900)
![ReID](https://img.shields.io/badge/ReID-OSNet%20x0.5-orange)

</div>

---

## 项目简介

驿站里要弄清两件事：谁进出了门，谁在哪个货架的哪一层取放了东西。光照变化、遮挡和相似着装会让单帧识别出错，现场也不可能为每个新面孔标注数据再训练。

本项目不训练模型。门口设备检测并跟踪人，提取 OSNet 特征，向后端检索人物档案；第一次进门查不到匹配时，自动用 3–5 张合格裁剪建档，模型权重不变。货架设备只查询、不建档，负责判断取放动作发生在哪一层。后端把两路结果落库，再让视觉模型复核，最后由对话 Agent 回答追溯问题。

## 特性

- **只检索，不微调**：冻结的开源权重 + 自己实现的筛选与判定逻辑。新增人物只需一次进门。
- **宁可存疑，不乱认**：身份判定只有 `matched`、`no_match`、`ambiguous`、`insufficient_support` 四种结果。模糊、被遮挡、外观不一致的裁剪在边缘端直接丢弃。
- **证据可回查**：每个事件保存原始和标注两路 H.264 录像以及关键帧。助手回答里的引用由数据库重建，不取自模型记忆。
- **视觉模型第二意见**：后端可把关键帧与边缘上报的时间、货架号、层号交给 Qwen 做交叉核对，输出一致、不一致、无法判定三态。默认关闭。
- **包裹丢失追溯**：按运单号查在架状态，并列出在对应货架层有过交互的人。
- **数字孪生**：按现场录像还原的驿站三维场景，事件按时间在场景中重现。
- **移动端 H5**：设备与事件总览、关键帧审核、AI 追溯助手（SSE 流式输出）、孪生页。

## 系统架构

```mermaid
flowchart LR
    subgraph Edge["边缘设备"]
        A["Jetson Nano<br/>门口 · 进出与建档"]
        B["RK3568<br/>货架 · 取放与层号"]
    end

    subgraph Server["后端 (FastAPI + PostgreSQL/pgvector)"]
        direction TB
        C["人物档案与 ReID 比对"]
        D["事件与录像存储"]
        E["视频复核 (Qwen)"]
        F["追溯 Agent (DeepSeek)"]
    end

    subgraph Client["前端"]
        G["H5 移动端"]
        H["3D 数字孪生"]
    end

    A -- "特征向量 / 事件录像" --> C
    B -- "特征向量 / 事件录像" --> D
    C --- D
    D --> E
    D --> F
    F --> G
    D --> G
    D --> H
```

两个摄像头互不通信，通过后端的人物档案库联动，关联键是 `human_id`。门口设备是唯一的建档入口。

| 设备 | 位置 | 职责 | 建档 |
| --- | --- | --- | --- |
| Jetson Nano | 门口 | 判断谁进门、谁出门 | 是 |
| RK3568 | 货架前 | 判断谁在哪一层取放 | 否，只查询 |
| 后端 | 服务器 | 保存档案、判定、留存证据、追溯问答 | 保存 |

## 目录结构

```text
bayhack-security/
├── Backend/          后端：FastAPI 接口、Agent、数据库迁移、视频分析、接口文档
├── Edge_device/
│   ├── Jetson/       门口设备（Jetson Nano）：取流、姿态检测、进出判断、ReID、事件打包
│   └── rk3568/       货架设备（RK3568）：取放会话、伸手分析、层号判定、证据打包与上传
├── Frontend_web/
│   └── H5/           移动端网页（React + Vite），含接口文档 FRONTEND_API.md
├── 3D_generation/    驿站三维数字孪生页面（Three.js，无需构建）
├── Design/           设计资料：PRD、库表设计、3D 外壳、App UI 参考
└── openspec/         OpenSpec 规范与变更记录
```

## 技术栈

| 层 | 技术 |
| --- | --- |
| 边缘检测 | YOLO26n-Pose（TensorRT / RKNN / ONNX） |
| 边缘 ReID | OSNet x0.5（MSMT17 预训练），512 维特征 |
| 后端 | Python、FastAPI、Uvicorn、PostgreSQL 16 + pgvector、Pillow、httpx |
| Agent | DeepSeek Harness SDK（Anthropic Messages 协议） |
| 视频复核 | 通义千问视觉模型，经 DashScope 兼容接口调用 |
| 前端 | React 19、React Router 7、TypeScript、Vite 6、lucide-react |
| 数字孪生 | Three.js |
| 部署 | Docker（单容器：后端 + PostgreSQL，由 supervisord 管理） |

## 快速开始

### 1. 启动后端

```bash
cd Backend
cp .env.example .env        # 按需填写模型密钥，见下文
docker compose up -d
curl http://127.0.0.1:18000/health
```

后端默认监听 `18000` 端口，数据库只在容器内监听，不对外发布。

没有配置 `DEEPSEEK_API_KEY` 时，对话接口返回 `503`，会话读取等其他接口照常可用。视频复核由 `VIDEO_ANALYSIS_ENABLED` 控制，默认 `false`。启用前请确认画面可以交给所选区域的模型服务处理，详见 [视频分析文档](Backend/docs/VIDEO_ANALYSIS.md)。

### 2. 启动 H5 前端

需要 Node.js 20+。

```bash
cd Frontend_web/H5
npm install
npm run dev                 # http://localhost:5173
```

开发服务器把同源的 `/api` 代理到 `http://127.0.0.1:18000`，可用环境变量 `VITE_API_BASE` 修改。局域网内的手机可直接访问开发地址。

追溯页设置 `VITE_TRACE_MODE=mock` 可使用离线演示数据。流式读取的测试：

```bash
npm run test:agent
```

### 3. 单独打开数字孪生页面

H5 的「孪生」入口已经嵌入了这个页面。单独运行时：

```bash
python3 3D_generation/serve.py      # http://127.0.0.1:8799
```

没有后端时，页面自动播放自带的回放数据。没有边缘设备时，可以用回放工具往后端上报一批演示数据：

```bash
python3 3D_generation/tools/edge_replay.py --dry-run     # 先看会报什么
```

两段现场录像含可辨认的人，不在仓库里，需要自行放入 `3D_generation/media/`。详见 [3D_generation/README.md](3D_generation/README.md)。

### 4. 边缘设备

| 设备 | 说明 |
| --- | --- |
| Jetson Nano（门口） | [Edge_device/Jetson/README.md](Edge_device/Jetson/README.md)，含离线 mock 后端、回放脚本和现场校准清单 |
| RK3568（货架） | [Edge_device/rk3568/edge-agent/README.md](Edge_device/rk3568/edge-agent/README.md)，支持文件回放与 MIPI 实时摄像头 |

## 后端接口概览

接口前缀为 `/api/v1`。

| 接口 | 调用方 | 用途 |
| --- | --- | --- |
| `POST /person-profiles` | 边缘设备 | 建档，提交 1–5 条 512 维特征模板，服务端发 `human_id` |
| `POST /person-profiles/exists` | 边缘设备 | 多模板比对，返回 `decision` |
| `POST /edge/recordings` | 边缘设备 | 上报一段录像（原始版与标注版）和一个事件 |
| `GET /events`、`GET /events/{id}` | 前端 | 事件列表与详情 |
| `GET /recordings/{id}/media` | 前端 | 录像与关键帧，支持 Range |
| `GET /parcels/{parcel_no}` | 前端 | 包裹状态 |
| `POST /parcels/lost-search` | 前端、Agent | 包裹丢失追溯 |
| Agent 会话接口 | 前端 | 流式追溯问答，SSE |

完整契约：

- [接口设计](Backend/docs/API_DESIGN.md)
- [OpenAPI](Backend/docs/openapi.yaml)
- [边缘接口](Backend/docs/EDGE_API.md)
- [数据库设计](Backend/docs/DATABASE_DESIGN.md)
- [前端接口](Frontend_web/FRONTEND_API.md)

## 身份判定阈值

门口默认阈值如下，均可通过 `Backend/.env` 或请求中的 `thresholds` 覆盖。

| 配置 | 默认值 | 含义 |
| --- | --- | --- |
| `REID_DOOR_BEST_SCORE` | 0.75 | 最优分达到才可能判为匹配 |
| `REID_DOOR_MARGIN` | 0.10 | 最优分需领先次优分的差距 |
| `REID_DOOR_NO_MATCH_BELOW` | 0.60 | 低于此值直接判无匹配 |
| `REID_DOOR_MIN_SUPPORT_FRAMES` | 3 | 至少有几帧达到支持分 |
| `REID_SHELF_MATCH_SCORE` | 0.65 | 货架端匹配分 |
| `REID_SHELF_MIN_BOUND_OBSERVATIONS` | 3 | 绑定身份所需的连续观测数 |

## 开发状态

- 后端、H5 前端和数字孪生页面可以在本机联调。
- Jetson 端的视频源、跟踪、方向判断和接口客户端已有模块实现。完整双视频事件封装、持久断网队列和实机推理仍待集成验证。
- 端侧帧率尚未做实机测量。
- 后端当前没有设备鉴权，只能部署在受信网络，不要暴露到公网。
- 人物特征比对目前是全量点积，没有向量索引，档案增多时耗时线性增长。

## 开发约定

项目采用 [OpenSpec](openspec/) 规范驱动开发。功能变更先在 `openspec/changes/` 下建立提案、设计与任务，再实施。规范文档使用简体中文。

## 共创团队

迹域 TraceScope 由六人团队在 BayHack 2026 现场共创完成：

| 成员 | 方向 | 负责内容 |
| --- | --- | --- |
| **Johan** | 后端与云部署 | 负责事件与核查接口、云端部署和各模块联调 |
| **View** | 算法研发 | 关联视频事件与关键词，定位原始录像片段 |
| **Celine** | 软硬结合 | 3D 外壳打印，部署算法 |
| **Hank** | AI Agent | 开发 Agent 服务，为答复附上证据引用 |
| **Aarin** | 前端开发 | 设计查询、回看、对话和人工核查界面 |
| **Suerte** | 3D 孪生 | 负责 3D 数字孪生场景与货架层高亮呈现 |

## 许可证

本项目以 **GNU General Public License v3.0** 发布，全文见 [LICENSE](LICENSE)。

```text
TraceScope Vision · BayHack Security
Copyright (C) 2026 BayHack Security contributors

This program is free software: you can redistribute it and/or modify
it under the terms of the GNU General Public License as published by
the Free Software Foundation, either version 3 of the License, or
(at your option) any later version.

This program is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
GNU General Public License for more details.
```

第三方组件保留各自的许可证，例如 `3D_generation/vendor/` 中的 Three.js、`Edge_device` 参考源码中随附的 OSNet 与 cosmo-edge，以及模型权重文件。分发时请同时遵守它们的条款。

<div align="center">

<sub>BayHack 2026</sub>

</div>

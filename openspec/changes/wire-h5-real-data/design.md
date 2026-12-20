# Design

## Context

master 现状（已核查代码与本地后端容器）：

- `Frontend_web/H5/src/api/client.ts` 默认 `mode: "mock"`，real 分支调用 `/user`、`/device-groups`、`/cameras`、`/recordings`、`/alarm-messages`、`/review-records`；后端 `Backend/app/routes/` 无这些路由，real 模式必然 404。
- `src/station.tsx` 用 `Promise.all` 并行加载分组、设备、已发布录像，任一失败阻断整页；页面类型（`StationEvent` 字符串 id + 录像内偏移、`Query`、`Recording`）与后端契约（整数 `id`、游标分页、`action` 枚举、`offset_seconds`）不兼容。
- 后端真实可用：`GET /home/summary`、`/events`、`/events/{id}`、`/person-profiles[/{human_id}]` 及录像/关键帧/封面媒体路由（见 `Frontend_web/FRONTEND_API.md` 第 1.3、3 节）。本地库实测：事件动作与 `camera_id` 交叉（同一编号多种动作并存，另有测试编号），必须按动作归类而非按编号建机位。
- `LivePreview` 是 Canvas 程序化假画面；`StationTwin` 在 mock 时强制回放、real 时不带 `source`，由孪生页自行回退到内置回放。
- 两段预览素材在 `Backend/data/in.mp4`、`interaction.mp4`（720×1280 HEVC），宿主机无 ffprobe，后端容器内有 FFmpeg 7.1.6。工作区 `public/previews/` 已有未跟踪的转码副本，尚未入 Git 也未被忽略。
- AI 追溯（`AssistantPage` + `agentClient` 会话 API）已接入真实后端，仅 `VITE_TRACE_MODE=mock` 时走演示页；登录会话是纯本地手机号（`session.ts`）。两者不属于本次改造，仅需与新数据层解耦。

## Goals / Non-Goals

**Goals:**

- 首页、机位、事件、人物、消息与“我的”五条页面链路全部改读真实只读接口，失败/空数据按区域隔离展示。
- 两路预览用批准素材循环播放且与事件证据分离；孪生嵌入固定后端数据源并可按事件定位。

**Non-Goals:**

- 不新增后端接口、不改数据库结构、不做设备注册表、直播流、远程控制、告警或人工审核。
- 不清理历史测试事件，不改独立 3D 页面的演示数据策略，不做账户鉴权改造。

## Decisions

### 1. 按动作固定双机位，编号只做溯源

路由机位标识固定为 `door`（`in`/`out`）与 `shelf`（`interaction`）。依据：实测同一 `camera_id` 跨动作出现，按编号建机位会产生多余空机位或漏事件；按动作归类与汇总接口口径一致（门口 = `in_count + out_count`）。备选“取两个最常见编号”被否决：测试编号混入时结果不稳定且会漏事件。

### 2. 新增监控数据层，复用既有请求工具

新建 `src/api/monitor.ts` 承载汇总、事件列表/详情、人物列表/详情的类型与请求，复用 `client.ts` 的 `requestResponse`、`queryString`、错误映射与取消语义；媒体 URL 由服务端返回（已带 `/api/v1` 前缀），使用时只拼域名，不再拼 baseUrl。`client.ts` 中与 AI 追溯相关的会话接口保持不动；站点上下文删除分组/设备/录像批量加载，改为固定机位定义 + 本地会话状态。默认数据源直接走真实接口（不再以 localStorage 的 mode 决定 mock/real），`mock.ts` 仅保留给 `VITE_TRACE_MODE=mock` 的演示追溯路径。备选“给 client.ts 加 real 分支并保留双模式开关”被否决：双模式会长期产生静默假数据，且其类型体系与后端不兼容。

### 3. 游标合并分页（门口双路）

- 全部：单路 `GET /events`（无 `action`）游标翻页。
- 货架：`action=interaction` 单路。
- 门口：`action=in`、`action=out` 两路各自保存 `next_cursor` 与未消费队列；每页从两路队首取较大 `id` 凑满一页，某一队首为空且该路仍有 `next_cursor` 时先补拉该路。后端只支持单 `action` 筛选，故不下载全量再过滤（历史事件多，联调库已超 600 条且持续增长）；也不向后端新增多值 `action` 参数，以零后端改动为优先。合并逻辑写成纯函数并单测。

### 4. 时间窗口与计数口径

首页按浏览器本地“今日零点—次日零点”转 UTC 后传 `time_from`/`time_to` 给汇总接口；总数取 `total_count`，门口 = `in+out`，货架 = `interaction`。最近事件用汇总的 `recent_events`（后端固定最近 10 条），不参与当日计数。

### 5. 预览素材构建期生成，与证据分离

H5 新增 `scripts/prepare-previews.mjs`：仅处理固定两个输入（`Backend/data/in.mp4` → 门口、`interaction.mp4` → 货架），用本机 FFmpeg 优先、缺失时回退后端容器 FFmpeg（容器名可由环境变量覆盖）转码为无音轨 H.264/yuv420p MP4，输出到 `public/previews/` 并在 `.gitignore` 忽略；源文件更新时间或大小变化时重新生成，缺失单个输入时只报错该路不阻断构建其余产物。npm 的 `predev`/`prebuild` 钩子调用它。预览组件为静音自动播放的 `<video loop playsInline muted>`，正常播放沿用 LIVE 徽标样式且不渲染进度条；播放失败显示占位提示。事件详情只用事件自身 `media_url`，加载元数据后以 `offset_seconds` 定位、帧点击以 `frame_offset_seconds` 定位，分析对象（`video_analysis`）若存在按纯文本只读展示。

### 6. 孪生嵌入固定 `source=api`

`StationTwin` 始终传 `source=api`，整数事件 id 时再传 `event`；后端空/离线由孪生页自身状态呈现（其逻辑已支持 `source=api` 不回退）。独立打开 3D 页面（`3D_generation/index.html`）行为不变。

## Risks / Trade-offs

- [历史测试事件进入统计与列表] → 按已确认口径如实展示，详情保留原始 `camera_id` 便于核查，不在前端过滤。
- [源素材为 HEVC 且宿主机可能缺 FFmpeg] → 构建脚本双通道（本机/容器）转码并明确报错路径；转码失败时预览降级为占位，业务数据不受影响。
- [预览含真实现场画面] → 产物仅包含两段批准片段，不挂载整个 `Backend/data` 目录（内含数据库备份）；部署仍沿用驿站内网访问范围。
- [“LIVE”徽标与循环回放的观感差异] → 按既定监控样式保留 LIVE 徽标，但不提供回放进度，避免误认为事件证据；后续接入真流时替换预览组件即可。
- [旧浏览器缓存默认 mock 配置] → 数据层不再读取旧模式配置决定数据源，旧缓存自动失效。

## Migration Plan

无数据库迁移。部署顺序：准备两段源素材 → 运行预览生成 → 构建并发布 H5 前端（沿用同源 `/api/v1` 代理与媒体 Range 转发）。回滚为恢复上一版前端构建产物即可，无需回滚数据。

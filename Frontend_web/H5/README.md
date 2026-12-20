# BayHack Security · H5 移动端

智能安防摄像头的手机网页端:设备总览、实时预览(程序化 mock 画面)、设备详情(云台/抓拍/语音/录像/回放定位)、报警消息、区域事件时间线、事件详情与关键帧、人工审核、AI 追溯助手、驿站数字孪生 3D。

视觉风格:蓝 / 银 / 黑深邃科技风,玻璃拟态面板、深空环境光、3D 倾斜卡片与辉光强调。

## 本地运行

需要 Node.js 20+。在本目录执行:

```powershell
npm install
npm run dev          # http://localhost:5173,局域网地址可供手机访问
npm run typecheck
npm run build        # tsc + vite build,产物 dist/(不提交)
npm run preview
```

## 追溯助手联调

运行 `npm run dev` 后打开 [AI 追溯](http://localhost:5173/trace)。默认通过同源 `/api/v1` 请求真实后端，Vite 代理到 `http://127.0.0.1:18000`。其他页面由全局数据源配置控制，默认使用演示数据。

在 `Backend` 目录配置模型凭据并启动 `docker compose up -d backend`，访问 `http://127.0.0.1:18000/health` 检查服务。首问创建会话，后续提问复用会话，刷新会从服务器重新读取消息。默认查询全部范围，可按录像和货架筛选。点击引用卡可查看事件、原始关键帧和录像。

可在 H5 目录的 `.env.local` 或启动命令的环境变量中设置以下选项。修改后重启 Vite，生产构建需重新打包。

- `VITE_API_BASE=http://127.0.0.1:18000` 指定开发代理目标，填写协议、主机和端口即可。
- `VITE_TRACE_MODE=mock` 启用离线演示和原有的计划确认流程。

生产环境需将同源 `/api/v1` 转发到后端，支持 SSE 实时转发和录像 Range 请求。执行 `npm run test:agent` 可验证流式读取、超时、异常与停止。

## 路由

| 路由 | 页面 |
| --- | --- |
| `/` | 首页:站点态势、多画面预览、设备分组列表(在线状态、程序化实时预览) |
| `/devices/:cameraId` | 设备详情:大播放器、语音/录像/抓拍/全屏、PTZ 云台、报警、录像回放进度定位、存储与云存储、设备信息 |
| `/events` | 事件:录像选择、按区域/类型筛选、覆盖提示、时间线 |
| `/events/:eventId` | 事件详情:关键帧翻页与缩略图、人工审核提交、时间线、跳转孪生 |
| `/trace` | AI 追溯、范围筛选、流式问答、证据核查、历史会话 |
| `/twin` | 数字孪生(页签页,上栏与底部导航同其他页签):嵌入仓库 `3D_generation/` 的驿站孪生页面(按现场录像还原的场景、多人行程时间线、机位视角);mock 模式放它自带的回放,真实模式读后端,`?event=<整数事件号>` 定位到该事件 |
| `/messages` | 消息中心:报警/离线汇总、未读标记、跳转事件或设备 |
| `/profile` | 我的、审核记录搜索与详情、用户信息 |

## 源码结构

```text
src/
  api/          client、mock、agentClient、agentStream、类型与错误处理
  components/   底部导航、Sheet、Tag、状态块、LivePreview(canvas 实时预览)、EvidenceFrame(SVG 关键帧)
  pages/        首页、设备详情、事件、事件详情、追溯、孪生、消息中心、我的
  format.ts     标签文案与时间格式化
  hooks.ts      useLoad、本地偏好、3D 倾斜、时钟
  station.tsx   全局数据上下文
  styles.css    深色科技主题
```

## 说明

- 演示模式的实时画面与关键帧使用 `LivePreview` / `EvidenceFrame` 程序化绘制。
- 数字孪生页面在仓库根目录的 `3D_generation/`(说明见该目录的 README)。`twin3d.plugin.js` 在开发时把它托管在同源的 `/twin3d/`,构建时拷进 `dist/twin3d/`,所以开发和构建都需要仓库里有这个目录;页面自己经同源 `/api/v1` 读后端。
- `src/pages/TwinPage.tsx` 是之前手搭的示意场景,已不挂路由。


## 驿站监控数据接线（wire-h5-real-data）

默认数据源是真实后端（同源 `/api/v1`，开发代理到 `VITE_API_BASE` 或 `127.0.0.1:18000`）；请求失败或无数据时按区域提示，不再回退内置样例。仅 `VITE_TRACE_MODE=mock` 时追溯页使用离线演示数据。

- 机位固定两路：`/devices/door`（进出 `in`/`out`）、`/devices/shelf`（货架 `interaction`）。事件按动作归类，详情保留边缘上报的原始 `camera_id`。
- 首页使用 `GET /home/summary`（浏览器本地今日窗口）与最近事件；事件列表使用游标分页（门口为 `in`/`out` 双路合并）；事件详情用后端给出的偏移定位录像与关键帧。
- 双机位预览：`predev`/`prebuild` 自动运行 `scripts/prepare-previews.mjs`，把 `Backend/data/in.mp4`、`interaction.mp4` 转为无音轨 H.264（`public/previews/door.mp4`、`shelf.mp4`，不入 Git、`npm run prepare:previews` 可手动重跑）。优先本机 FFmpeg，缺失时回退后端容器 FFmpeg（`PREVIEW_FFMPEG_CONTAINER`，默认 `bayhack-backend`）。预览仅是环境画面，不是事件证据。
- 嵌入孪生固定读取后端数据（`source=api`），后端无数据时显示空状态，不回退演示回放。
- 数据层在 `src/api/monitor.ts`；接口细节见 [FRONTEND_API.md](../FRONTEND_API.md) 第 10 节。

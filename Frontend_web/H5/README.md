# BayHack Security · H5 移动端

单驿站移动端固定显示门口和货架两路画面。业务数据通过同源 `/api/v1` 读取。门口合并进出事件，货架只展示交互，原始摄像头编号保留在事件详情。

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

运行 `npm run dev` 后打开 [AI 追溯](http://localhost:5173/trace)。默认通过同源 `/api/v1` 请求真实后端，Vite 代理到 `http://127.0.0.1:18000`。首页、事件、消息和人物档案也使用真实接口，不受旧版模拟设置影响。

在 `Backend` 目录配置模型凭据并启动 `docker compose up -d backend`，访问 `http://127.0.0.1:18000/health` 检查服务。首问创建会话，后续提问复用会话，刷新会从服务器重新读取消息。默认查询全部范围，可按录像和货架筛选。点击引用卡可查看事件、原始关键帧和录像。

可在 H5 目录的 `.env.local` 或启动命令的环境变量中设置以下选项。修改后重启 Vite，生产构建需重新打包。

- `VITE_API_BASE=http://127.0.0.1:18000` 指定开发代理目标，填写协议、主机和端口即可。
- `VITE_TRACE_MODE=mock` 启用离线演示和原有的计划确认流程。

生产环境需将同源 `/api/v1` 转发到后端，支持 SSE 实时转发和录像 Range 请求。执行 `npm run test:agent` 可验证流式读取、超时、异常与停止。

## 路由

| 路由 | 页面 |
| --- | --- |
| `/` | 今日统计、双机位预览和近期事件。今日按浏览器本地时区统计 |
| `/devices/door`、`/devices/shelf` | 机位画面、驿站孪生、对应事件。可用 `?event=数字编号` 定位 |
| `/events` | 按机位、动作或今日筛选，支持游标分页 |
| `/events/:eventId` | 事件原始信息、录像定位、关键帧、分析与孪生跳转 |
| `/messages` | 最近事件 |
| `/trace` | AI 追溯、流式会话、引用与丢失追踪 |
| `/profile` | 人物档案、关联事件及本地账户入口 |
| `/login`、`/register` | 本地账户交互，没有接入后端鉴权 |

嵌入式 3D 场景由 `twin3d.plugin.js` 从仓库的 `3D_generation/` 提供，构建后在 `dist/twin3d/`。浏览器需支持 WebGL 2。设备页使用后端事件数据源，场景无法加载时仍可查看机位画面和事件。

事件详情直接读取后端原始录像，浏览器需支持对应编码。无法解码时可尝试下载原始文件，关键帧和分析结果独立显示。运行 `npm run test:monitor` 验证接口、角色分类、分页和素材缓存。

## 双机位预览素材

将门口和货架原视频分别放在仓库的 `Backend/data/in.mp4` 和 `Backend/data/interaction.mp4`。这两个文件不随 Git 分发。运行 `npm run dev` 或 `npm run build` 时会自动生成静音 H.264 预览，使用本机带 libx264 的 FFmpeg，或已运行的后端容器（从 Backend 目录执行 `docker compose up -d backend`）。手动刷新可在 H5 目录执行 `npm run predev`。素材缺失或转码失败时，该路预览提示不可用。

预览沿用 LIVE 样式，画面来自本地循环素材。事件证据和 3D 场景按后端事件读取。两段静音副本位于 `public/previews`，会随构建进入 `dist/previews`，部署时需限制站点访问范围。

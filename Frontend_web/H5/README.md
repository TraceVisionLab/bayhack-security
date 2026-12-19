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

## 数据源:mock ↔ 真实后端切换

默认 `mock` 模式,全部数据来自 `src/api/mock.ts`,无后端即可完整演示(含 AI 追溯分析流程、人工审核本地持久化)。

接入真实后端时,在「我的 → 设置 → 服务设置」切换为真实模式并填写:

- 服务地址:默认同源 `/api/v1`(开发环境由 Vite 代理到 `VITE_API_BASE`,默认 `http://127.0.0.1:8000`)
- 访问凭据:Bearer Token(存 localStorage,仅开发联调)

接口层集中在 `src/api/client.ts`,路径与参考后端契约(`/user`、`/cameras`、`/recordings`、`/events`、`/alarm-messages`、`/review-records`、`/agent/*`)一一对应;`src/api/types.ts` 为两端共用类型。后端就绪后只需保证返回同形状 JSON,页面无需改动。可替换点见代码注释(`LivePreview` 的 canvas 流、`EvidenceFrame` 的 SVG 关键帧、孪生场景的 mock 尺寸)。

## 路由

| 路由 | 页面 |
| --- | --- |
| `/` | 首页:站点态势、多画面预览、设备分组列表(在线状态、程序化实时预览) |
| `/devices/:cameraId` | 设备详情:大播放器、语音/录像/抓拍/全屏、PTZ 云台、报警、录像回放进度定位、存储与云存储、设备信息 |
| `/events` | 事件:录像选择、按区域/类型筛选、覆盖提示、时间线 |
| `/events/:eventId` | 事件详情:关键帧翻页与缩略图、人工审核提交、时间线、跳转孪生 |
| `/trace` | AI 追溯:选录像与区域、示例问题、计划确认、执行步骤、结论与证据卡、历史会话 |
| `/twin` | 数字孪生(页签页,上栏与底部导航同其他页签):嵌入仓库 `3D_generation/` 的驿站孪生页面(按现场录像还原的场景、多人行程时间线、机位视角);mock 模式放它自带的回放,真实模式读后端,`?event=<整数事件号>` 定位到该事件 |
| `/messages` | 消息中心:报警/离线汇总、未读标记、跳转事件或设备 |
| `/profile` | 我的:审核记录搜索与详情、服务设置(mock/real 切换) |

## 源码结构

```text
src/
  api/          types、client(唯一服务入口,mock/real 双模)、mock(样例数据)、errors
  components/   底部导航、Sheet、Tag、状态块、LivePreview(canvas 实时预览)、EvidenceFrame(SVG 关键帧)
  pages/        首页、设备详情、事件、事件详情、追溯、孪生、消息中心、我的
  format.ts     标签文案与时间格式化
  hooks.ts      useLoad、本地偏好、3D 倾斜、时钟
  station.tsx   全局数据上下文
  styles.css    深色科技主题
```

## 说明

- 实时画面与关键帧当前为程序化绘制的演示画面;真实接入时替换 `LivePreview` / `EvidenceFrame` 内部渲染,组件契约不变。
- AI 追溯为 mock 模拟分析(本地检索事件生成结论卡),切换真实模式后走后端 `/agent/*` 接口与 SSE 需按契约补齐。
- 数字孪生页面在仓库根目录的 `3D_generation/`(说明见该目录的 README)。`twin3d.plugin.js` 在开发时把它托管在同源的 `/twin3d/`,构建时拷进 `dist/twin3d/`,所以开发和构建都需要仓库里有这个目录;页面自己经同源 `/api/v1` 读后端。
- `src/pages/TwinPage.tsx` 是之前手搭的示意场景,已不挂路由。

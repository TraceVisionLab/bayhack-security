# 设计

## 1. 孪生以 iframe 卡片嵌入设备详情页

孪生本体是 `<repo>/3D_generation` 的静态页（`index.html` + `main.js`，由 `twin3d.plugin.js` 以同源 `/twin3d/` 托管，H5 页面已通过 `meta[name="station-twin"]` 校验它是否加载成功）。不再重写三维场景，直接复用：

- 新增 `components/StationTwin.tsx`：负责 iframe 地址、加载遮罩、失败重试、与 iframe 的 `postMessage` 通信。
- 地址参数：`?embed=card` 始终带上；mock 模式加 `source=replay`；真实模式且事件号为纯数字时加 `event=<id>`。
- 加载完成前显示 `.twin-stage__cover` + `Spinner`，失败显示错误与「重试」（重新挂载 iframe）；成功时 iframe 淡入。

## 2. 孪生页卡片模式（3D_generation）

- `index.html` 头部脚本在 `html` 上按地址栏 `embed=card` 打 `card` 类。
- `html.card` 样式：隐藏孪生自带的时间线 `#timeline`（`--tl` 归 0），三维画面 `#view` / `#camview` 撑满 iframe；窄屏下「显示设置」面板默认收起（`main.js` 启动时 `setFolded(true)`），需要时点「展开」。
- `main.js` 新增 `message` 监听（只接受 `e.source === window.parent`）：
  - `twin:seek { ms, startedAt }`：`api` 模式（共同时钟）按 `T = (startedAt + ms - data.origin) / 1000` 换算，其余按 `T = ms / 1000`；调用 `setPlaying(false)` 后 `seek(T)`（`seek` 内部会 clamp 到 `tl.range`）。
  - `twin:play { on }`：`setPlaying(on)`。
- 启动完成（`window.__twin` 就绪）后向 `parent` 发送 `{ type: "twin:ready" }`，外层收到后再补发当前 `seek` 与 `play`，避免加载前的消息丢失。

## 3. 设备详情页的「视频查看」模块

把现有「录像回放」卡片升级为「视频查看」，放在云台 PTZ 之后、报警消息之前：

1. 卡片头：标题「视频查看」 + 播放/暂停按钮（控制孪生动画）+ 时长 Tag。
2. 孪生舞台 `.twin-stage`（移动端约 340px 高，宽屏约 420px）。
3. 时间轴：保留现有进度条和事件刻度，拖动或点击刻度即改 `scrubMs` 并暂停孪生；`scrubMs` 变化时向孪生发送 `twin:seek`。
4. `scrubber__labels` 与「最近关键帧」跳转保持不变。

事件详情页「在数字孪生中查看」进入对应摄像头的设备页并带 `?event=` 与 `?t=<start_offset_ms>`；设备页用 `t` 初始化 `scrubMs`（自动定位并 seek 孪生），`event` 透传给孪生 iframe（仅纯数字事件号）。

页面顺序：实时画面 → 控制条 → 云台 PTZ → **视频查看** → 报警消息 → 存储入口 → 设备信息。

## 4. 入口调整

- 删除 `/twin` 路由（命中兜底重定向到首页）、`pages/TwinEmbedPage.tsx`、`pages/TwinPage.tsx`（旧的手写三维页，已不挂路由）。
- 首页「数字孪生」快捷入口与菜单项改为进入第一台在线（或第一台）设备的详情页。
- 事件详情页右上角「在数字孪生中查看」改为进入对应录像摄像头的设备页，并带上 `?event=` 与 `?t=`。

## 5. 底部导航

去掉「孪生」后剩四项：首页、事件、追溯、我的。四个等分平铺，取消中间凸起的圆形按钮：

- 激活项：图标与文字用品牌蓝，图标下方加一条短指示条（`.bottom-nav__mark`）。
- 追溯项：图标保留渐变圆底作为品牌识别，但不凸起、不压住列表内容。
- 导航栏整体加高一点的安全区留白（`--nav-h: 72px`），图标 22px、文字 11px。

## 6. 样式

- 删除整页孪生样式（`.page--twin3d`、`.twin3d*`、`.twin__*`、`.twin-cam*`、`.twin-event*` 等）及 `pages/TwinPage.tsx`。
- 新增 `.twin-stage`、`.twin-stage__frame`、`.twin-stage__cover`、`.video-view__tools`、`.video-view__stage`。
- 底部导航样式整体替换（去掉 `.bottom-nav__center` / `.bottom-nav__orb`）。

## 7. 影响范围

- 改动：`3D_generation/index.html`、`3D_generation/main.js`、`Frontend_web/H5/src/components/StationTwin.tsx`（新增）、`Frontend_web/H5/src/pages/DeviceDetailPage.tsx`、`Frontend_web/H5/src/pages/HomePage.tsx`、`Frontend_web/H5/src/pages/EventDetailPage.tsx`、`Frontend_web/H5/src/pages/TwinEmbedPage.tsx`（删除）、`Frontend_web/H5/src/pages/TwinPage.tsx`（删除）、`Frontend_web/H5/src/App.tsx`、`Frontend_web/H5/src/components/ui.tsx`、`Frontend_web/H5/src/styles.css`
- 不改：`src/api/*`、后端接口、`twin3d.plugin.js`

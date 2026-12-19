# 任务

- [x] 孪生页卡片模式：`3D_generation/index.html` 支持 `embed=card`（`html.card` 隐藏时间线），`main.js` 增加 `postMessage` 监听（`twin:seek` / `twin:play`）与 `twin:ready` 通知，窄屏默认收起「显示设置」
- [x] 新增 `components/StationTwin.tsx`：iframe 加载、遮罩、失败重试、`twin:seek` / `twin:play` 通信
- [x] 设备详情页把「录像回放」升级为「视频查看」：孪生舞台 + 播放/暂停 + 时间轴 + 关键帧跳转，拖动时间轴联动孪生；支持 `?event=` / `?t=`
- [x] 删除 `/twin` 路由与 `pages/TwinEmbedPage.tsx`、`pages/TwinPage.tsx`，首页与事件详情页的孪生入口改为进入设备详情页
- [x] 底部导航去掉「孪生」并重做四项布局与样式（等分、短指示条、追溯项圆底不凸起）
- [x] 清理整页孪生样式，新增卡片内孪生舞台样式
- [x] 完成类型检查与生产构建，浏览器实测拖动时间轴联动与底部导航

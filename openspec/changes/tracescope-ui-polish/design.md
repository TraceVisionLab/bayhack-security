# 设计

品牌组件统一读取 TraceScope 透明资源，浅色页面使用蓝色渐变图标。滚动条使用浅蓝轨道和圆角滑块，返回顶部按钮固定在底部导航上方并在滚动超过 420px 后出现。

列表容器使用 IntersectionObserver 在接近视口时添加 `is-visible`，同时通过 `content-visibility: auto` 延迟屏外绘制。鼠标设备保留卡片 hover 和轻微倾斜，粗指针设备关闭倾斜和 hover 依赖；所有动效遵守 `prefers-reduced-motion`。


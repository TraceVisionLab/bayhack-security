# 任务

- [x] 新增骨架组件与样式（`ui.tsx` 的 `Skeleton`、`.trace-skeleton` shimmer），并接入 `prefers-reduced-motion`
- [x] `api/mock.ts`：`mockStartRun` 返回运行中状态与部分 `progress`，`mockGetRun` 逐步推进至终态，字段不超出 `Run` 类型
- [x] `AssistantPage.tsx`：`startRun` 后按 `status` 轮询 `getRun`，渲染真实 `progress`、进度条、计时与停止中按钮态；无 `progress` 时回退本地步骤动画
- [x] `AssistantPage.tsx`：计划卡步骤错峰入场、结论摘要打字机、统计数字 count-up、事件卡错峰入场、底部引用说明最后淡入
- [x] 加载态接入：首屏骨架、计划生成骨架、事件卡摘要骨架、关键帧占位淡入、历史会话骨架
- [x] 终态呈现：失败显示错误与「重试」、停止渲染 `run_status` 卡、补渲染 `run_summary` 卡
- [x] 完成类型检查与生产构建，浏览器实测各阶段（首屏 / 计划 / 运行中 / 完成 / 停止 / 减弱动效）渲染与加载态；失败分支与停止共用 `.turn-error` 呈现

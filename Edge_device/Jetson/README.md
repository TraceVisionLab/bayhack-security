# BayHack Jetson Nano 门口 A

本目录是门口设备项目根目录。开发包位于 `BayHack-Nano-Agent开发包/`，保存模型、接口样例和参考源码。

## 项目结构

```text
config/                 设备与运行配置样例
docs/                   需求确认、性能记录和现场校准文档
mock-server/            后端提议接口的离线模拟服务
scripts/                设备探测、引擎构建、启动与回放命令
src/door_agent/
  sources/               USB 摄像头和视频文件输入
  vision/                姿态检测、跟踪、方向、裁剪与 OSNet
  identity/              查人、建档条件和回执校验
  recording/             环形缓存、原片与标注片、事件清单
  backend/               本地 mock 和提议接口适配
  replay/                本地视频上传和任务状态入口
  queue/                 断网任务保存与恢复
tests/                  离线回放和接口契约检查
var/
  models/                Nano 本机生成的 TensorRT 引擎
  replay/                本地回放暂存文件
  queue/                 待处理事件和附件
  logs/                  运行日志
```

## 已对齐的实现边界

- 输入帧共用处理流程，摄像头和上传的视频使用同一套检测、跟踪、进出判断及事件生成逻辑。
- 视频上传按本地调试入口设计，提供任务状态查询。回放时间以提交时的 UTC 为默认起点，按视频 PTS 映射帧时间，并允许指定起点复现实验。
- 默认使用本地 mock。开发包提议接口与后端 v0.4.0 字段不兼容，接真实服务前需确认新版契约和测试地址。
- 模型文件从开发包读取。TensorRT 引擎在 Nano 本机生成并保存在 `var/models/`。
- mock-server/ 实现查人、建档、双视频事件上传和接口异常模拟，默认监听本机 18080 端口。
- docs/ 保存需求确认、性能记录模板和现场校准清单。
- config/device.example.json 将门口方向校准设为未完成，自动建档必须等现场确认后启用。
- 视频源、最新帧队列、TensorRT/OSNet 运行适配、轨迹跟踪、方向判断及提议版 API 客户端已有模块实现。完整双视频事件封装、回放 HTTP 入口、持久断网队列和实机推理仍待集成验证。

# RK3568 货架 Edge Agent（shelf-B）

运行在 LubanCat-2（RK3568）上的货架 B 摄像头 Agent。

## 用途

- 持续筛选货架前的交互行为（取放等）。
- 对交互者做人员检索（`exists`），**从不建档**。建档是门口设备的职责，本板不会调用 `POST /person-profiles`。
- 判断被交互的货架层。
- 打包原始视频与标注视频，并附配对关键帧，上传到后端。

## 目录结构

```
edge-agent/
├── config/
│   ├── default.yaml            # 主配置（设备、模型路径、推理、上传、交互阈值）
│   └── shelf_calibration.yaml  # 货架/层多边形标定
├── models/                     # yolo26n-pose.onnx、osnet.rknn（shelf.rknn 见下文）
├── src/shelf_agent/
│   ├── sources/       # FrameSource：file | mipi
│   ├── inference/     # pose.py（RKNN/ONNX）、encoder.py（ReID 编码）
│   ├── interaction/   # tracker、detector（SessionMachine）、reach、pipeline、calibration、params
│   ├── identity/      # reid.py：候选向量与 peers
│   ├── evidence/      # packager.py：EvidencePackager
│   ├── upload/        # client.py、spool.py
│   ├── app.py         # 入口
│   └── clock.py
├── tools/             # check_calibration.py
├── scripts/           # start.sh、stop.sh、shelf-agent.service
├── tests/             # test_offline.py
└── data/
    ├── spool/         # 持久化上传队列
    └── videos/        # 输入测试视频
```

## 快速开始

使用 venv 内的 Python：`.venv/bin/python`，并设置 `PYTHONPATH=src`（`scripts/start.sh` 已自动设置）。以下命令均在 `edge-agent/` 目录下执行。

```bash
# 文件回放（连接后端）
bash scripts/start.sh --source file:data/videos/interaction.mp4 --pace asap

# 仅离线打包，不调用后端
bash scripts/start.sh --source file:data/videos/interaction.mp4 --pace asap --no-upload

# 实时摄像头
bash scripts/start.sh --source mipi:/dev/video-camera0

# 快速单矩形测试（只有单层，无法区分层号）
bash scripts/start.sh --source file:data/videos/interaction.mp4 --roi x1 y1 x2 y2

# 停止
bash scripts/stop.sh
```

- 实时摄像头的 GStreamer 管线在 `MipiSource` 内部。本 BSP 上 OpenCV 无法打开 RKISP 节点，因此不要改用 `cv2.VideoCapture`。
- 常驻运行使用 systemd：`scripts/shelf-agent.service`（安装步骤见该文件头部注释）。
- 标定可视化检查：

```bash
.venv/bin/python tools/check_calibration.py --frame <video> --at-sec <t> --config config/shelf_calibration.yaml
```

- 测试：

```bash
PYTHONPATH=src .venv/bin/python tests/test_offline.py
```

## 后端契约

已部署服务：`http://192.168.200.110:18000`（proposal 格式 API）。

| 接口 | 说明 |
|---|---|
| `POST /api/v1/person-profiles/exists` | JSON：`camera_id`、`action:"interaction"`、`started_at`、`ended_at`、`captured_at`（3-5 个）、`features`（3-5 个 512 维向量）、`peers` |
| `POST /api/v1/edge/recordings` | multipart：`manifest` + `original_files[]` + `annotated_files[]`。每组包含 1 个视频和最多 5 张关键帧，两组文件名一致 |
| `GET /api/v1/events`、`GET /api/v1/home/summary` | 查询 |

注意：`/docs` 是已部署后端的 Swagger UI，其 OpenAPI 对 POST 请求体的描述不完整。字段以 `devkit/` 内的 proposal YAML（`devkit/openapi-edge-proposal.yaml`）为准。

## Mock 服务

`../mock-server/mock_server.py --port 18080` 在本地实现同一份 proposal 契约（仅用标准库，加上 numpy）。使用时把 `config/default.yaml` 的 `upload.base_url` 指向它，例如 `http://127.0.0.1:18080`。

## 数据流

```
FrameSource (file|mipi)
  -> pose（shelf.rknn 存在则用 RKNN，否则 ONNX 回退）
  -> IoU tracker
  -> SessionMachine（全货架手腕触发）
  -> reach 锚点 + 层投票
  -> OSNet ReID 候选（3-5 个向量 + peers）
  -> exists（有限重试；失败则封存 human_id=null，事件仍会上传）
  -> EvidencePackager（H.264 原始+标注视频、配对关键帧、自校验）
  -> Spool（pending / done / quarantined / unknown_result）
  -> drain worker
```

## 模型

| 文件 | 状态 |
|---|---|
| `models/yolo26n-pose.onnx` | 存在 |
| `models/shelf.rknn` | **缺失**。提供的 zip 已损坏，其中没有该文件 |
| `models/osnet.rknn` | 存在，已在板上验证（与 CPU 参考的余弦相似度 0.9994-0.9999） |

重新生成 `shelf.rknn`：

1. 在装有 RKNN Toolkit2 2.5.0 的 x86 主机上，用 `devkit/tools/convert_pose.py` 转换 `devkit/pose/yolo26n-pose.onnx`。
2. 把产物放到 `models/shelf.rknn`。
3. 重启 Agent。文件存在时会自动选用 RKNN。

板上 `librknnrt` 版本为 2.3.0。venv 中的 `rknn-toolkit-lite2` 2.5.0 wheel 可以正常加载用 2.3.2 转换的 OSNet。

## 已知限制

- ONNX 姿态回退在本板约 0.9 s/帧（测试 p50 为 887 ms）。实时 30 fps 摄像头下推理会跟不上配置的推理帧率。生产环境应使用 `models/shelf.rknn`。
- 当前 `config/shelf_calibration.yaml` 是取自 devkit `observations.jsonl` 的回放基线多边形，**不是现场标定**。上线前必须按现场画面重新标定。
- 证据不足时层投票可能返回 `-1`（符合规范的“未知”）。
- 回放文件时，标注视频只标注做过推理（已存帧）的帧，中间的源帧以未标注形式写入。
- 大包上传时观察到读超时（服务端响应慢）。Spool 对结果不明确的失败标记为 `unknown_result`，不盲目重试（尚不支持幂等键）。
- `exists` 在空闲时观察到的延迟约 6 s。

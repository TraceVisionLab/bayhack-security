# 权重与参考代码定位

## 可直接使用的文件

两块板统一使用 YOLO26n-Pose 和 OSNet x0.5 MSMT17 combineall。原始权重已附，日常推理直接使用板端格式。模型自检先看 START_HERE.md。实际文件、字节数和 SHA256 见 models.json。原始 .pt、.pth 留给转换主机，不要求在 4 GB 板子安装 PyTorch。

| 包内文件 | 用途 | SHA256 |
|---|---|---|
| `weights/yolo26n-pose.pt` | 姿态原始权重 | `eb3bb8268828aeaf515cec23a4bfafd793944a86fe9af94ba7823609c14522a9` |
| `weights/osnet_x0_5_msmt17.pth` | 行人外观原始权重 | `e96cbd20ee9cc3c6dcc0e8f4fbba8c8069d47647a5a96a59ce381fb785c54f68` |
| `pose/yolo26n-pose.onnx` | 姿态静态图 | `e25c11e90e2aada4b3eac1abb1769b1641b11b67e1e615179da609a39e23f7d6` |
| `reid/osnet.onnx` | 行人静态图 | `5e4e4dfe5e1811b932145a775a134f3b297e5be4355f82606fc80f3b6261c399` |
| `pose/shelf.rknn` | RK 姿态模型 | `c7798917eba559cadadb51ad7531d83cddcaf05c250d260b352fb9f8b030e619` |
| `reid/osnet.rknn` | RK 行人模型 | `9b1f1dd81d38672d8ae6336d27049437522d8017baddc3ac23ee04041e99a85c` |

## 权重丢失或需核验时

优先使用随包原件或同一发布批次的服务器副本。按下列路径从指定提交恢复，必要时才访问来源链接。校验值与本包不一致时暂停加载并确认版本。链接来自原项目 manifest，未验证实时下载权限。

- **姿态**　比赛项目 vision/models/yolo26n-pose.pt。[原始权重链接](https://github.com/ultralytics/assets/releases/download/v8.4.0/yolo26n-pose.pt)，来源清单 pose/manifest.json。YOLO26n-Pose 输出人框和 17 个 COCO 关键点。旧项目没有启用包裹检测器。
- **查人**　比赛项目 vision/models/reid/osnet_x0_5_msmt17.pth。[原始权重链接](https://drive.google.com/file/d/1DHgmb6XV4fwG3n-CnCM0zdL9nMsZ9_RF/view)，[模型目录](https://kaiyangzhou.github.io/deep-person-reid/MODEL_ZOO)，来源清单 reid/source.json。网络结构位于 reference/partrace/vision/station_vision/reid/_vendor/osnet.py，来源版本和许可在同目录 SOURCE.json、LICENSE。只用分类头之前的特征，禁止随机权重兜底。
- **多模态复核**　旧项目使用比赛外部接口。可借鉴 shelf_session/review.py 中的证据校验和不确定判断。旧服务地址、凭据和历史授权不能直接沿用。当前未指定视觉复核供应商和模型，后端保留待复核状态，板端照常上传。未附大模型、实际监控片段或人物档案。

## 输入和输出

| 模块 | TensorRT/ONNX | RKNN |
|---|---|---|
| YOLO26n-Pose | RGB 等比缩放、补边至 640×640，NCHW float32，除以 255 | RGB NHWC uint8，转换时已内置除以 255 |
| OSNet | 先将原始人框裁剪调整成高 256 宽 128，RGB 除以 255。每通道减 [0.485,0.456,0.406] 再除 [0.229,0.224,0.225]，NCHW float32 | 同样尺寸的 RGB NHWC uint8，图内已使用 mean=[123.675,116.28,103.53] 和 std=[58.395,57.12,57.375] |

均固定 batch=1。YOLO 输出可转为 8400×56，需 NMS 并逆变换坐标。OSNet 每帧输出 512 维，先检验有限且非零，再单独 L2 归一化。查人和建档使用 3–5 个同人独立向量，不合并。reid/test.npz 只含合成输入和 CPU 参考值。自检阈值 0.99 只检查同一输入跨引擎的一致性。赛事身份判断阈值见任务书。

## 找源码时先查这些位置

- [ParTrace Vision](https://github.com/SUertee/partrace-vision)　`f07ab2ac60df2c8e8f560e800be2501742c26302`
- [CosmoEdge](https://github.com/cosmo-wander-ai/cosmo-edge)　`c7f7028c2dd4ea412e063aa5f3c700551439914a`
- [BayHack Security](https://gitee.com/viwe-monai/bayhack-security)　`c67a748044d673575e43bbfdd938573dc6537bf9`

如需要完整项目，在具备权限的工作机独立检出，按 models.json 中的 git URL 和 commit 比对。仓库若要求登录，使用团队已有的授权渠道。不要把访问令牌写入 URL 或对话。参考代码为摘录，保留原许可与声明，仅在项目内部使用。

| 目的 | 本包内路径 | 阅读重点 |
|---|---|---|
| 旧项目 A/B 串联 | reference/partrace/vision/backend_adapter.py | 查看流程，旧接口不照搬 |
| 进入方向、选取裁剪与预处理 | reference/partrace/vision/station_vision/reid/ | direction.py、keyframes.py、encoder.py |
| 货架判定和证据 | reference/partrace/vision/station_vision/shelf_session/ | detector.py 的 SessionMachine、five_frames，reach.py 的首次伸手和分层，review.py 的复核 |
| 货架标定 | reference/partrace/vision/station_vision/shelf_calibration/ | manual.py、editor.html。现场重新标定 |
| 服务端多模板 | reference/partrace/vision/station_vision/reid/ | profile_store.py 的 register、matching.py 的 GalleryMatcher、session_identity.py 的 resolve_session_identities，参数见上级 runtime_parameters.py |
| CosmoEdge 视频与告警 | reference/cosmo-edge/src/ | flow/channel/AlgChannelMp4.cc、nn/utils/tracker/tracker_wrap.cc、util/GeometricCalculation.h。借鉴单路处理、跟踪和几何运算，按目标芯片适配 |
| 现有服务 | reference/Backend-v0.4.0/EDGE_API.md | 现有三接口。后端包内 bayhack-security/Backend/ 还有实际路由、数据库和测试 |

## 需要重新转换时

在 Linux x86_64 的独立环境运行。命令从开发包根目录执行，输出目录必须尚不存在。保留原模型。已导出的板端文件可直接测试，通常可跳过这一步。

```bash
python tools/export_pose.py build/pose-onnx
python tools/rebuild_osnet.py onnx build/reid-onnx
# 下两项各使用对应 Toolkit2 环境，输入取自随包的 ONNX
python tools/convert_pose.py build/pose-rk
python tools/rebuild_osnet.py rknn build/reid-rk
```

参考导出环境为 Python 3.12、torch 2.6.0、torchvision 0.21.0、numpy 1.26.4、onnx 1.17.0、onnxruntime 1.20.1、ultralytics 8.4.174、onnxslim 0.1.82，另需 OpenCV 和 Pillow。依赖和驱动未随包安装。pose 静态 opset 12、end2end=False、nms=False。RK 姿态使用 Toolkit2 2.5.0，曾有 Unkown op target: 0 编译告警，须用板端加载及腕肘坐标回放验收，行人使用 2.3.2，均为 rk3568 非 INT8。若更新源 ONNX，核验后在单独工作副本同步替换对应输入，再重新转换和记录摘要。Nano 在本机生成两个 TensorRT 引擎，勿复用其他 GPU 的引擎。首次转换失败先记录设备系统、驱动、导出环境、错误节点和校验值，切勿静默换模型。

# BayHack · Nano 门口开发

任务书　[01-Nano-门口Agent任务书.md](01-Nano-门口Agent任务书.md)

## 第一条命令

在刚解压的根目录运行 `python3 tools/visit.py`。只用标准库，校验 SHA256SUMS、组装七步请求并对照样例回执，全程离线。修改代码后请用未改动的交接副本校验。出现校验失败先确认文件完整性。仅在显式加 --post-test 时写入合成数据，该开关只供后端部署人员在隔离空库使用。

## 文件入口

- 打开本包的角色任务书，按设备范围实施。对照 04-进门到出门接口时序.html 可以切换当前和拟改接口。
- 查找权重、模型输入输出、参考项目、原始链接、文件摘要或版本时读 WEIGHTS_AND_SOURCES.md 和 models.json。转换工具在 tools/ 下，仅在服务器的独立环境运行。
- 其他项目代码位于 reference/，只用于对照。严禁把旧项目凭据、人物库或比赛服务地址带进此次实现。

## 板端启动顺序

1. 读取本包任务书。参照 PROMPT.txt 实施。先复核设备型号、摄像头、环境、可用内存和磁盘。机位和站点编号以现场配置为准。
2. 在新的工作副本 pose/ 中检查脚本和依赖后执行下列命令。probe.sh 仅做设备探测。旧 run.py 是短视频离线示例，需继续实现业务服务。先验证模型，再接真实视频和标定，最后联调。

```bash
export OPENBLAS_CORETYPE=ARMV8 OPENBLAS_NUM_THREADS=1
bash probe.sh
bash build-nano.sh
python3 smoke.py nano
```

3. 切到同级 reid/ 验证第二个模型。失败时给出系统和模型版本、失败节点及实际输入格式，继续开发离线模块。reference/Backend-v0.4.0/EDGE_API.md 仅作当前后端对照。

## OSNet 验证

在 reid/ 下执行以下命令。使用新的工作副本，避免覆盖已有引擎。

```bash
export OPENBLAS_CORETYPE=ARMV8 OPENBLAS_NUM_THREADS=1
/usr/src/tensorrt/bin/trtexec --onnx=osnet.onnx --saveEngine=osnet.engine --fp16 --workspace=512
python3 check_osnet.py nano
```

引擎在本机生成。RGB 输入按 0–1 缩放并按 encoder.py 做均值方差标准化，float32 NCHW。另在 pose/ 按 README.txt 构建门口姿态引擎。

输入均为真实人体框裁剪后缩放至高 256、宽 128。输出每帧 512 维，必须逐条 L2 归一化。test.npz 含 5 组合成 RGB 数据和原版 CPU 参考输出，脚本的 0.99 是同一输入跨运行时数值一致性检查，不能当作身份判定阈值。服务器对照结果在 reid/*.json。开发板运行、真实人物效果、跨设备准确率均待验证。

## 联调约定

一位新访客进门，Nano 查人、申请建档、报 in。RK3568 独立查人、报 interaction。Nano 离店查人、报 out。查到已建档人物时跳过建档。4060 Ti 统一比对和发号，关联三段证据，供手机、Web 和智能体按单号与时间查件。两板之间不互传人物 ID。模型判断只提供核查线索。

- **请求字段**看根目录 openapi-edge-proposal.yaml，**时序**看 04 文档。proposal/01–07 是同一访客的七个步骤，含完整特征数组、合成媒体及预期回执。mock-manifests/ 是独立边界样例。用例中的 H1、door-demo、shelf-demo、E3 和时间戳仅用于测试。业务事件使用后端实际返回的编号。
- **现有接口**以压缩包中的 EDGE_API.md 和路由代码为准。新载荷和 v0.4.0 不兼容。端口 18000 是原 Compose 默认值，本包测试建议 18080。联调以部署负责人实际发布的内网地址和契约为准。BASE_URL 不带 /api/v1。
- **交付前**记录实际提交、版本、模型摘要、已运行命令和结果。区分离线样例、实机和端到端验证。日志中只保留请求跟踪号、状态、耗时和错误类型。不要回传凭据、完整特征和现场原始画面。

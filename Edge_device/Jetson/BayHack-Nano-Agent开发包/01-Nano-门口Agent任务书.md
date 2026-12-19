# BayHack · Jetson Nano 门口 A 开发任务书

2026-12-19 · 独立任务书 · 业务口径已确认，新增 API 字段名和错误处理需后端联调。

**给设备 Agent 的指令**　请在 Jetson Nano 上实现门口进出服务。按下文完成代码、回放、真机测试和交付，不要只输出设计说明。只负责 A 机位。先检查设备、现有仓库和后端实际 OpenAPI，再在独立项目目录增量开发。保护已有系统环境、账号和录像。缺少联调参数时完成可离线部分并列出阻塞项。

**你负责门口。** 先用真实进门和出门各校准一次方向，再做跟踪和查人。认出旧人复用 ID，首次进门查不到才申请建档。出门不建档。最后把进出分别打包发到后端。完成标准是同一个人的进出能通过后端 ID 串起来，身份不明也能回看。

## 我们要解决什么问题

驿站收到“快递找不到了”的反馈后，店员在手机或网页输入单号。后端根据入库时间、货架、层数找到相关片段，展示有哪些人接触过这一层、当时做了什么，以及可核对的原片。系统提供候选线索，最终由店员判断。

| 环节 | 负责什么 | 和谁交换什么 |
| --- | --- | --- |
| Nano · 门口 A | USB 摄像头判断进出，为第一次进门的人申请建档 | 发外观特征给后端，取回人物 ID，上传进出原片和标注片 |
| RK3568 · 货架 B | MIPI 摄像头筛出有效交互，估计货架层，提取动作关键帧 | 同样查人，永不建档。上传双视频和最多 5 个关键帧，每帧有原图和标注图 |
| 4060 Ti · 后端 | 比对人物、生成 ID、存事件和媒体、调多模态模型复核 | 查人和建档回人物 ID，上报回录像和事件编号，向手机、Web 和智能体提供查询、回放 |
| 手机、Web 与智能体 | 查件、筛选、展示、人工核查 | 只经后端查业务结果，不向两块板直接查人 |

完整请求顺序与七份示例回执见交接包内 [进门到出门接口时序](04-进门到出门接口时序.md)。

**一次完整联调**　甲首次进门，Nano 查无匹配，向后端建档拿到 H1。甲伸手接触 E3 第三层，RK 查到 H1，把一次连续操作和证据一起上传。甲离开，Nano 只查档再报 out。三个事件各自有录像，通过 H1 串联。若 RK 没认出甲，仍上传未知事件，不能按“最近进门的人”补 ID。

设备经腾讯云 WireGuard 内网分别访问 4060 Ti。两板不互传档案、不直连数据库。Windows 仅用于开发。

## 人物比对 · 恢复比赛的多模板方法

每张合格人体裁剪单独跑 OSNet x0.5，输出 512 个数并做 L2 归一化。一次查人、建档均接受同人 3–5 个独立向量，优先 5 个。**不平均向量。** 5 个向量对一份 5 模板档案最多算 25 个余弦分数。每张输入图对同一人的模板取最高 3 个分数求均值，少于 3 个时用全部可用模板。后端按机位继续判定。比赛原来使用本地档案，本项目把档案和比对集中在服务器。

- 门口取各帧得分的中位数。比赛默认最高档案分 ≥0.75，领先第二名 ≥0.10，且至少 3 帧各自 ≥0.70。只有一份档案时第二分取 -1。还要排除同机位同时出现的不同人误用同一编号。离店沿用评分，只查不建。
- 货架以同一时刻所有候选人做一对一分配，连续命中再检查整段会话。按比赛默认值，冷启动时前两次支持还没绑上 ID，第 3 次才绑定。5 次稳定观测能有 3 次已绑定，覆盖 60%。3–4 个向量允许提交，但没有历史时可能仍返回未知，不能重复采样凑票。
- 上次比赛的持续跟踪能使用交互之前的历史。拟改版为了每次只查一次，先按单个 3–5 帧窗口重放，不能完全恢复跨窗口历史。完整复现还需要传连续观测并保持追踪状态。门口原程序会给疑似重复者建待核档，本次按确认的业务限制，疑似重复不自动建档。阈值均需现场标定。

## 如何读查人回执

| 拟改版 200 的字段 | 板端动作 |
|---|---|
| exists=true，decision=matched，human_id 为字符串 | 用该编号标注并写入本次事件 |
| exists=false，decision=no_match，human_id=null | 人物未知，未匹配到档案。仅 Nano 有效进门且样本合格可申请建档 |
| exists=false，decision=ambiguous 或 insufficient_support，human_id=null | 结果存疑或证据不足，标未知，绝不自动建档 |
| 超时、503、字段冲突或格式不合法 | 查询失败，有限重试。到封片仍无法确认，照常上报事件，human_id 为 JSON null |

低分不能证明库里绝对没有此人。货架和出门无论如何不建档。事件禁止拿本地轨迹号、档案主键 id 或字符串“未知”代替 human_id。

比赛源码依据：[逐帧编码](https://github.com/SUertee/partrace-vision/blob/f07ab2ac60df2c8e8f560e800be2501742c26302/vision/station_vision/reid/encoder.py#L61-L73) · [门口模板判重](https://github.com/SUertee/partrace-vision/blob/f07ab2ac60df2c8e8f560e800be2501742c26302/vision/station_vision/reid/profile_store.py#L274-L299) · [货架匹配](https://github.com/SUertee/partrace-vision/blob/f07ab2ac60df2c8e8f560e800be2501742c26302/vision/station_vision/reid/matching.py#L58-L66) · [五帧选择](https://github.com/SUertee/partrace-vision/blob/f07ab2ac60df2c8e8f560e800be2501742c26302/vision/station_vision/shelf_session/detector.py#L145-L170)。

## 设备与启动

- 12 月 18 日现场实测为 192.168.200.2，原版 Nano 4 GB，JetPack 4 系列、L4T R32.7.3、Ubuntu 18.04、Python 3.6.9、CUDA 10.2、TensorRT 8.2.1.8、PyCUDA、OpenCV 4.1.1、NumPy 1.19.5。USB UVC HD camera 位于 /dev/video0。先核对驱动和相机名称，按实际协商结果记录宽高、格式和帧率。V4L2 读到 1280×720 YUYV，OpenCV 默认曾回落至 640×480，需显式设置并回读。原有取帧验证不代表实时推理速度。
- 启动进程前设置 `OPENBLAS_CORETYPE=ARMV8`、`OPENBLAS_NUM_THREADS=1`，实测可避免默认环境导入库报 Illegal instruction。勿全局升级 JetPack、CUDA、Python。上次根盘仅余 6.9 GB，先核算引擎、环形缓存和断网上限。
- 本包 pose/ 含离线测试起点。核验 SHA256SUMS 后审阅 build-nano.sh、smoke.py、run.py。在 Nano 本机用 trtexec 构建 FP16 引擎，先验证单帧和固定样片。OSNet 已导出为 reid/osnet.onnx，在 Nano 本机另建 osnet.engine。如遇算子问题，先给出失败节点和可复现输入。旧 Python 不支持原代码中的部分语法/API，按算法移植，避免在板端直接加载整套训练框架。

## 业务流程

1. 给进门方向配置 `entry_direction=ltr|rtl`。现场用已知进出各一段验方向。镜头沿纵深时先调整机位或验证定向越线方案。方向未校准时仅输出测试轨迹，禁止凭猜测建档。
2. 复用 `vision/station_vision/reid/direction.py::movement_events`。同一轨迹取人框中心 x 除以图像宽度，用前后 200 ms 中位数平滑，流式处理需等待后窗。相邻真实观测间隔超过 500 ms 分段。一个方向至少 3 次观测、持续 ≥200 ms、净位移 ≥画宽 8%。映射为 in 或 out，折返从极值点重新验证反向段。固定门口视野可另配门区，避免店内横向走动触发。未达标、静止或短时摆动均不报。两个人同过分别跟踪，轨迹串人时取消身份绑定。
3. 跟踪期间缓存人体候选，检测到可靠方向后按下方规则请求 exists。已有档案直接复用响应 human_id。**只有 in 且达到建档质量、查询返回 no_match，才允许建档**。3、4、5 帧都可建档，不强求 5 帧。同一本地入门事件只启动一个建档任务。先锁定、再查档避免并发重复。提交 profile 时复用 in 查询的机位、动作、时间窗、采样时间及 features，再加 first_seen_at，可选 cover 选择同轨迹最清晰人体图，禁止客户端分配 human_id。收到 201 且 ID 合法后再用于标注和事件。first_seen_at 取最初看见该人的源帧时间。
4. out 永远只查。未匹配、查人服务异常、证据不足等情况标记未知，照常完成有效进出上报。不能把本地 track_id、访客编号或上一个人的 ID 当成 human_id。进门建档回执不明先查档恢复，禁止自动换 ID 重建。出现同一人被分为多轨迹时按时间与空间连续性去重，不跨识别不明的遮挡强行合并。
5. 每个有效方向段封成一个事件，生成无叠加原片、同时间轴的标注片。实时预览在拿到 ID 前显示“未知”。封片时只对可信的同一轨迹回填标签。每包仅含一个 in 或 out 和两段对应视频，省略 action_detail。出入不带货架图片。

## A 机位最小验收

| 输入 | 后端期望 |
| --- | --- |
| 首次清晰入门，decision=no_match | 单次建档，返回 H1。上报 in，event.human_id=H1 |
| H1 再入、出门 | 不再建档。分别 1 个 in 和 1 个 out，均引用 H1 |
| 陌生人只出门 | 0 建档，out 的 human_id=null，标注“未知” |
| 轨迹停留、小幅左右抖动 | 0 进出事件，0 建档 |
| 同一人完整进门后再折返 | 按独立有效方向段报 in、out；不得持续逐帧上报 |
| 查询 503、档案质量差或两人遮挡 | 不擅建档或错绑人。能确认方向时仍上报 |

## 现版接口和拟改接口

依据为上传的 bayhack-security 压缩包（Git HEAD 为 c67a748），重点核对了 `Backend/docs/EDGE_API.md`、`app/routes/profiles.py`、`app/routes/events.py`、`app/domain/manifest.py` 及 `migrations/001_init.sql`。下文路径相对 Backend。EDGE_API.md 标注后端 **v0.4.0**。API_DESIGN.md 和 docs/openapi.yaml 仍是 v0.3 草案。网址前缀一直是 `/api/v1`。Compose 默认宿主机端口 18000，按现有内网规划可配 `http://192.168.200.6:18000`，未验证该地址有运行中的服务。

| 环节 | 压缩包 v0.4.0 已实现 | 拟改版，等待后端实现 |
|---|---|---|
| 查人 POST /person-profiles/exists | JSON 含 feature[512]、similarity_threshold。全库取最高余弦分，同分按最小 id，≥ 阈值命中 | 每次一名目标，features 为 3–5 行，每行 512 个数，带采样时间和机位。阈值移至服务端 |
| 查人回执 200 | exists、human_id、similarity、similarity_threshold、metric | 保留前 3 项和 metric，改用 decision 说明结论。低分、竞争和证据不足要区分 |
| 建档 POST /person-profiles | profile 内设备必传 human_id、feature、first_seen_at。可加 cover。重复编号 409，不同编号可存相同特征 | Nano 传本次进门的多帧查人数据和 first_seen_at，可加 cover。后端发 human_id。201 仍返回 id、human_id、first_seen_at、cover_available |
| 上报 POST /edge/recordings | manifest + 重复 files。进出 1 段视频，交互 1 段视频和恰好 5 张图片。全包文件名唯一 | manifest + original_files + annotated_files。原始、标注各 1 段视频。交互另附 0–5 个时刻的两版图。同组唯一，跨组同名 |
| 动作详情 | shelf_id 必填字符串，levels 只收 1–20，images 固定 5 项 | 未知货架可为 null，未知层 -1，增加 review_reasons，按实际帧数入库 |
| 上报回执 201 | recording_id、event_id、action、action_detail_ids | 建议沿用这四项。上一次方案额外写的 human_id 回显取消，设备从本次提交清单保留身份 |
| 重传 | X-Request-ID 用于查日志，不能去重 | 建议建档和上报支持 Idempotency-Key，启用前回执丢失先对账 |

**两版不能混发。** 现版拒绝未声明字段，直接传 features、两组媒体或 review_reasons 会报 422。先用隔离测试地址跑拟改版，切换前明确部署版本。保留真实证据，不用丢标注片、复制帧或虚构身份的方式兼容旧版。

## 设备要调用的接口 · 拟改版

所有请求均为 POST，路径前缀 `/api/v1`。查人和建档的数字数组见交接包 proposal/，每一步的表单示例见 request.txt。

1. **查人 /person-profiles/exists**　JSON 传 camera_id、action、started_at、ended_at、captured_at、features。起止时间覆盖本次方向段或会话，captured_at 为按 UTC 严格递增的采样时间数组，features 为逐项对应的 3–5 行数值，每行 512 维。门口不发 peers。货架另传 peers，单人给 []，有竞争者时每人一组与目标采样时间对齐的特征，缺测位置填 null，同一行轨迹不能换人。只发同一次匹配所需信息，不发坐标和本地轨迹号。200 读取 exists、human_id、decision、similarity、metric。metric 固定 cosine。只按合法匹配结果绑定，不凭单个分数改写判断。
2. **建档 /person-profiles**　只允许 Nano 首次有效进门且上一步为 no_match。multipart 中 profile 是上述 in 查询 JSON 增加 first_seen_at，沿用同批样本，不含 human_id。可附一张 PNG/JPEG 封面 cover。201 取 human_id，另有 id、first_seen_at、cover_available。复查冲突时 409 后重新查人。
3. **事件 /edge/recordings**　multipart 上传 JSON 部分 manifest 和两组附件 original_files、annotated_files。recording 含 started_at、ended_at、file_name。event 含 human_id、action、camera_id、started_at、ended_at。仅交互加同级 action_detail，含 shelf_id、levels、images、review_reasons。201 保存 recording_id、event_id、action、action_detail_ids，按时间顺序核对明细数。人物编号从发送的清单读取。

- 同一事件的原片和标注片必须来自同一时间轴。原片不烧录框、标签或骨架；标注片在本地按可信轨迹绘制人框与 human_id，未知显示“未知”。建议缓存轻量绘制信息，结束后异步渲染。每包仅报一个事件，不发坐标、轨迹号和本地文件路径。

## 文件命名和上传

**一个事件按原始版和标注版分组，每组内录像与关键帧分目录。** 板端先按本地任务号隔离，后端按返回的 event_id 建私有目录。下面用 event-21 举例。original/ 放原始资料，annotated/ 放同时间、同名的标注资料。各自的 videos/ 只存 MP4，keyframes/ 只存图片。无图时不创建 keyframes/。manifest.json 只放一次。

```text
event-21/
├── manifest.json
├── original/
│   └── videos/
│       └── 20261219T021500000Z_20261219T021510000Z.mp4
└── annotated/
    └── videos/
        └── 20261219T021500000Z_20261219T021510000Z.mp4
```

- 视频文件名为 `{片段首帧UTC}_{片段末帧UTC}.mp4`，取 recording 的真实首末帧，包含动作前后预留。时间格式 YYYYMMDDTHHmmssfffZ，精确到毫秒。门口每组只有一段视频，建档封面走独立请求。
- 一次 multipart/form-data POST。manifest 是 application/json，recording.file_name 和每项 images[].file_name 各写一次同名文件的 basename。原始文件逐个用 original_files 字段，标注文件逐个用 annotated_files 字段。同组多文件重复相应字段。recording.file_name 归入 videos/，images[].file_name 归入 keyframes/。两个组文件名集合必须分别与清单完全相等，不能按到达顺序配对。
- 在同组内重名报错，跨组同名是必要条件。后端按“事件 ID + 版本目录 + 媒体类型目录 + 文件名”存放，绝不能将两组平铺进同一目录。请求 filename 只含文件名，不带目录、斜杠、URL 或存储路径。original_files、annotated_files 是本次提议的表单字段名，需两端和后端一起采用。

## 两端共用的模型和时钟

- 参考 [ParTrace Vision 固定版本](https://github.com/SUertee/partrace-vision/tree/f07ab2ac60df2c8e8f560e800be2501742c26302/vision)。原始姿态权重 `vision/models/yolo26n-pose.pt`，SHA256 为 `eb3bb8268828aeaf515cec23a4bfafd793944a86fe9af94ba7823609c14522a9`。它给出人体框与姿态。仓库未启用包裹检测器，不能据此断言拿走了哪个包裹。
- 行人特征用 `vision/models/reid/osnet_x0_5_msmt17.pth`，SHA256 为 `e96cbd20ee9cc3c6dcc0e8f4fbba8c8069d47647a5a96a59ce381fb785c54f68`。两板必须固定相同权重、颜色空间、预处理、向量顺序与版本。用 `station_vision/reid/encoder.py` 作对照，加载 backbone，eval，取分类头前 512 维，不能用姿态坐标、随机权重或占位向量补齐。模型版本和摘要放本机运行清单。
- 还原 letterbox 到源图坐标，框左上取 floor、右下取 ceil 并裁边界。人体裁剪 BGR→RGB，按原版 PIL 双线性调整为高 256、宽 128，除 255，按 RGB 均值 [0.485,0.456,0.406] 和标准差 [0.229,0.224,0.225] 标准化。L2 归一化，逐向量验证 float32 有限、非零、512 维。加速后如已在图内归一化，禁止重复处理。
- 参考 `reid/keyframes.py` 的 enrollment_candidate 和 select_keyframes，对同一条轨迹按框尺寸、清晰度、边缘截断、遮挡、躯干可见度、帧间距和外观一致性选最多五张真实裁剪。查人和 Nano 新建档均接受 3–5 张，优先 5 张。建议先按原版默认 200 ms 最小间隔分散选帧，剔除重复裁剪和离群外观。仅 1–2 张时不查、不建，身份未知，有效动作仍上报。多人交叉后禁止拼不同人的帧。按需批量或顺序提取特征，不用每帧跑 OSNet。模型不足、质量差或特征不全不能证明是新人，继续完成事件，身份不明传 JSON null。
- 已在服务器用五个合成输入验证原 OSNet 每帧输出 512 维，固定 batch=1、opset 12 的 ONNX Runtime CPU 与 PyTorch 对照最大绝对差约 0.000004。该测试不代表板端模型已转换或跨镜识别准确。拿同一批授权裁剪在两板和服务器逐张比较，报告余弦差、输出形状、同人和异人混淆，再确定阈值。0.85 只是现版单向量接口示例。
- 参考 [CosmoEdge](https://github.com/cosmo-wander-ai/cosmo-edge/tree/c7f7028c2dd4ea412e063aa5f3c700551439914a) 的 `src/flow/channel/AlgChannelMp4.cc`、`src/nn/utils/tracker/tracker_wrap.cc` 和 `src/util/GeometricCalculation.h`。同路只采集一次，连续编码进入有界环形缓存，缩放分支供推理。忙时丢旧推理帧，录像连续。保存源帧序号、PTS、单调时钟、UTC 映射和本地轨迹号。跟踪预测框不能充当真实关键点。按设备实现推理适配，不能照装其他芯片的软件包。
- 开机记录校时状态。建议首测 720p、25 FPS 录像、约 10 FPS 推理、本地缓存 120 秒、动作前后各 3 秒，全部可配置，受实际相机格式和容量约束。动作结束后等后卷完整再封片。关键帧对齐、环形缓存截断和转码后，以成品实际首末帧校正时间。设备时钟跳变时隔离有问题的片段并告警，不能拿上传时刻替代采集时刻。

## 本地队列与异常处理

通过受信内网访问后端，基础路径为 `/api/v1`，主机候选 192.168.200.6，Compose 默认端口 18000。未配置时使用本地 mock。不得直写数据库、向另一块板索要身份、下载人物向量库或上传整路视频。MVP 无鉴权，保留统一鉴权入口。演示公网入口不得直通板端接口。使用受限工作目录、容量报警与已确认媒体清理策略。日志只记录状态、耗时、错误码和 request_id，禁止记录向量、人物裁剪、完整请求体或秘密。

时间必须为 UTC 且以 Z 结尾，最多三位毫秒。录像开始 < 录像结束，录像开始 ≤ 动作开始 ≤ 动作结束 ≤ 录像结束。API_DESIGN 中结束时间“不得晚于开始”与 OpenAPI 及样例矛盾，按后两者执行。event.human_id 键必传，非空只能来自后端已确认的档案。camera_id、非空 shelf_id、非空 human_id 均为 1–100 字符。文件名不含路径、双点或控制字符，同组唯一且 ≤255 字符，清单和附件一一对应。现版 JSON 限额 64 KiB，拟改版查询和 profile 建议各 1 MiB、封面 5 MiB、manifest 2 MiB、事件媒体合计 64 MiB。发送前实际序列化计字节，真实解码图片，ffprobe 核验录像。MP4/H.264 是首测建议，编码白名单待后端冻结。

断网先本地封存，任务按轨迹与动作编号唯一，原始附件、清单摘要和状态一起持久化。建档成功后才能绑定其 ID。查询失败限次退避，可在封片前补查。不能因查人慢而停止采集。已知未发出的事件恢复后重传。201 记回执，已确认任务重启后不重发。v0.4.0 的两项写接口无幂等键去重，发送后回执丢失或进程在发送中退出时进入“结果待核”，禁止盲重发。X-Request-ID 仅关联请求。幂等键冲突 409 时隔离并核对原任务，413/415/422 分类隔离并修正，禁止无限重试。待后端支持幂等后才对不明写入结果使用同一键和同一载荷重试。队列满须报告，不能静默删除未确认事件。

## 联调回执与失败处理

查人命中后用返回的 human_id 画框。未命中时显示“未知”。当结果不明时，先查任务回执或对账，不按未知新人处理。验证两组同名可接收、少一组或某帧只有单边时整包拒收。

## 交付要求

提交可运行代码、依赖锁定、无秘密配置样例、摄像头标定说明、离线回放、mock 后端与契约测试、启动/停止/恢复命令、实机验收记录。首测 3、4、5 张分别生成 3、4、5 个长度 512、范数约 1 的向量，2 张不得发起查档。断言 v0.4.0 拒收时任务进入待适配状态且原媒体可恢复。先验证文件和模拟响应，再接相机和测试后端。提供正常、未知、多人、断网重启、回执丢失、时间倒置、附件缺失的结果。记录源帧率、实际推理帧率、P95 推理耗时、内存峰值、温度、队列深度和实收事件数，区分模拟、回放、真实设备、真实后端。禁止把摄像头取帧或空图推理当成业务验收。

资料索引：[会议文字记录](https://b028nt7cxjd.feishu.cn/minutes/obcnwf341qxt84jw31isn2q6?from=from_copylink) 的 00:00、08:36、17:53 三段，[会议纪要](https://b028nt7cxjd.feishu.cn/docx/C7X3dROfoo3M9AxQuYAcn2xyn6e?from=from_copylink)，以及项目方提供的 bayhack_table.xlsx、DATABASE_DESIGN.md、API_DESIGN.md、openapi.yaml 和 EDGE_REQUIREMENTS.md。机位分工与不确定事件处理以项目负责人 12 月 19 日答复为准。旧版特征导出、本地全库比对、两阶段传片协议不属于本轮实现。

## 附录 · 独立清单样例（各自回放，非同一次到店）

### in · 每组 1 段录像，0 个关键帧

```json
{
  "recording": {
    "started_at": "2026-12-19T02:15:00.000Z",
    "ended_at": "2026-12-19T02:15:10.000Z",
    "file_name": "20261219T021500000Z_20261219T021510000Z.mp4"
  },
  "event": {
    "human_id": "H1",
    "action": "in",
    "camera_id": "door-demo",
    "started_at": "2026-12-19T02:15:03.000Z",
    "ended_at": "2026-12-19T02:15:07.000Z"
  }
}
```

### out · 每组 1 段录像，0 个关键帧

```json
{
  "recording": {
    "started_at": "2026-12-19T02:15:00.000Z",
    "ended_at": "2026-12-19T02:15:10.000Z",
    "file_name": "20261219T021500000Z_20261219T021510000Z.mp4"
  },
  "event": {
    "human_id": null,
    "action": "out",
    "camera_id": "door-demo",
    "started_at": "2026-12-19T02:15:03.000Z",
    "ended_at": "2026-12-19T02:15:07.000Z"
  }
}
```

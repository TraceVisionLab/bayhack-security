# BayHack · RK3568 货架 B 开发任务书

2026-12-19 · 独立任务书 · 业务口径已确认，新增 API 字段名和错误处理需后端联调。

**给设备 Agent 的指令**　请在鲁班猫 2 上实现货架交互筛选、人物查档、层位初判和证据上报。按下文完成代码、回放、真机测试和交付，不要只输出设计说明。只负责 B 机位。先检查设备、现有仓库和后端实际 OpenAPI，在独立目录增量开发。缺少联调参数时先做离线验证。**任何分支均禁止调用建档接口，板端不调用多模态模型。**

**你负责货架。** 先标定货架和层，再从视频筛选连续交互。每次有效交互先查人，生成双视频与成对关键帧，发给后端复核。未命中不建档，层不清传 -1。完成标准是能在系统里按货架和时间找到交互，并在原图与标注图间切换。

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

- 12 月 18 日实测为 192.168.200.4，LubanCat-2 RK3568 4 GB，Debian 12、Python 3.11.2。MIPI OV8858 经 ISP 从 /dev/video-camera0 → /dev/video8 出 NV12，1632×1224，短测约 29.87 FPS。开机复核设备映射，跳过黑帧并等曝光稳定。转换或裁剪 4:3 原图后保留正逆坐标变换，不能直接拉伸为 16:9 继续用旧多边形。
- NPU 为 /dev/dri/renderD129，librknnrt 2.3.0 可加载。此前默认 Python 缺 numpy、cv2、rknnlite。用隔离环境匹配 aarch64、Python、驱动和运行库，勿覆盖系统 librknnrt。本包 pose/ 含离线测试起点。校验 SHA256SUMS 后审阅 run.py 与 smoke.py。
- 旧包 shelf.rknn 由 Toolkit2 2.5.0 导出，编译有 `Unkown op target: 0` 提示。先加载测试，再和服务器 ONNX 对比真实人框、腕肘和五帧链路。若不兼容优先在服务器按板端版本重新转换，禁止用其他芯片模型包。OSNet 已使用 Toolkit2 2.3.2 转换为 reid/osnet.rknn，先验证非 INT8 版本。若 NPU 负载高，优先稀疏运行 ReID，保留录像与真实腕部观测。旧脚本的一个矩形只够测试，不能用于判层。

## 复用比赛大模型之前的筛选逻辑

参考 ParTrace 的 `vision/backend_adapter.py` 中 B 路经 `observe → detect_sessions → extract → review_once(None,…)`。以 `station_vision/shelf_session/detector.py` 的 SessionMachine 和 `reach.py` 为准。下面各门槛是旧代码初值，可配置并用实测回归。禁止把复核后排除的案例当成板端模型天然能排除的动作。

1. 标定每个实体货架及各层多边形，自下而上编号 1–20。保存参考图、标定版本、源分辨率，按帧检查配准。按轨迹维护空闲、待确认、进行中、结束状态。旧代码把单个货架各层当作一个区域；同画面多货架需要分架维护，出现重叠歧义时不能把同一次操作复制给两个货架。
2. **先筛动作。** 两腕取 COCO 索引 9、10，置信度 ≥0.35。手腕在层多边形内或距边 ≤10×源图宽/720 像素算命中整架。至少 3 次有效观测、持续 ≥300 ms，且同手在稳定参考系相对起点最大位移 ≥5×宽/720 像素，三个条件同时成立才进入进行中。待确认时缺人、配准无效或出区即清空，起始观测间隔超过 150 ms 重算。按源时间做联合判断。单帧越界、普通路过和长时间静止手腕不上传。
3. 同一人同架的连续访问合并，不按帧、左右手或手腕途经的层数拆单。取首次合格序列起点作开始，结束取最后有效命中时刻。有效画面里离架距离超过 max(50×宽/720, 0.8×人体框宽) 持续 ≥1 秒，或连续未命中超过 5 秒则结束。已激活后失踪或配准失败 ≥750 ms，以最后可靠时刻收尾并标记边界存疑。缺帧不等于收手。全程无有效标定要报设备异常，禁止凭空造交互。
4. **再判断首次伸手和层数。** 肘 7/8、腕 9/10 构成前臂，沿肘到腕方向外推 0.4 倍估计手掌。参考 reach.first_reach 寻找最早接近、峰值、持续退回。峰值前后 120 ms 内，0.25、0.4、0.55 倍三个外推点必须唯一落到同一层才投一票。每源帧最多一票。至少 3 票且占有效观测 ≥70% 才给层数。无锚点、投票不足、遮挡、跨层矛盾或配准存疑时传整数 **levels=-1**，不以腕点高度猜层。-1 不表示交互不成立。
5. **证据来自原片。** 正常按操作前、伸手起点、首次峰值、收手、操作后选 5 张真实图片。无可靠锚点按旧 five_frames 回退到开始前 300 ms、动作 25%/50%/75%、结束后 300 ms 附近。若采样重复，回原帧率录像找互异相邻帧，严格递增，不能复制、插值或伪造时间。不可把回退图当作已确认接触。保留同时间轴原片、标注片，后端用原图复核。无需传坐标。
6. 会话期间按比赛默认 4 Hz 收集人体特征，保留连续有效观测和同帧竞争者。结束后按真实时间查人，优先用同一连续段的 5 次观测，不挑掉中间的负例。匹配不到时在封片前有限补查，允许门口刚建完档再命中。始终未命中则按未知人物处理，event.human_id=null，标注“未知”，不得用查档失败否决候选。身份不明、交互存疑和层数未知独立表达。后端判是否交互和复核层位，板端不下偷拿结论。

### 货架证据按时间点配对

只上传通过上述状态机筛选的会话。每个通过筛选的会话都上报，包括事后不能确定是否真正碰到包裹的会话。每次交互最多 5 个关键帧。每帧输出 **一张原图 + 一张标注图**。同一帧只写一条明细。两张图必须来自同一个真实解码帧，具有相同分辨率、裁剪、视角和 captured_at。原图保留原始画面。标注图只在原画幅上绘制对应人物框、ID 或“未知”、可信的肘腕及货架区域轮廓，遮挡时不猜测关键点。**禁止右侧文字说明栏、画布扩边、拼接、说明卡、图外标题和五图合成大图。** 禁止把旧项目报告页或模型拼图当作单帧附件。ID 和框不要挡住手与包裹。标注前复制原帧，原图及视频不得被原地绘制污染。

- action_detail.images 是 0–5 项时间点数组，按 captured_at 严格递增。每项只用 file_name 和 captured_at。两组同名，同一时刻共用一条记录。两张图共用一项，不能用相同时间写两条。不同时间点必须来自不同源帧，去重后不足 5 帧即按实报。某张标注失败先从同一原帧重绘，仍失败则不发孤立文件，保留本地并记缺帧原因。
- 提议 action_detail.review_reasons 为去重字符串数组。层数不清传 levels=-1 和 level_unknown。已过动作筛选但交互真实性存疑用 interaction_uncertain。货架本身不清提议传 shelf_id=null、levels=-1 和 shelf_unknown、level_unknown。缺帧用 insufficient_frames。原因可叠加。常规会话传 []。非空触发后端重点复核，身份未知单独用 human_id=null，不能用 -1 代表人物。无可靠动作锚点、跨层冲突或中途失去配准应明确标记相关原因。
- N 为关键帧数，范围 0–5。每个版本各存 1 段录像和 N 张图片。N=0 时仅两段视频，images=[]，仍保留货架和复核原因。manifest 不计入文件数。服务端用原图复核，标注图用于解释对象和回看，零图时从原片补抽或进入人工核查。两段视频时间轴一致，禁止遮盖原始证据。

### B 机位最小验收

| 测试 | 应看到的结果 |
| --- | --- |
| 人路过、仅两帧命中、静止手腕 | 三种各 0 事件 |
| 同一人短暂移手又继续操作 | 一条 interaction，非每次伸手各报一条 |
| 两人并行操作 | 按轨迹分包，不能共用身份或拿错对方手腕 |
| 有档案 H1，层 3，五帧齐 | 1 清单、2 视频、5 帧各含两版，后端 1 录像、1 事件、5 行图片明细 |
| 未命中、层数不清、交互存疑、仅两帧 | 0 建档，仍上报，human_id=null、levels=-1、6 个文件，多项重点复核原因 |
| 无可用图片 | 2 视频、0 图、事件可回读，不能因无明细丢失层号或复核原因 |
| 配对文件缺失、时间错序、标注图画幅扩宽 | 本地校验失败，重建或按真实可用对数重新封包，禁止发送残缺附件清单 |

**回归基线**　比赛仓库 vision/outputs/anker_core_validation_20261016_01_B/observations.jsonl 旧观测重放，非本板实测。768 帧全量得到 5.80–8.63 秒、17.33–22.83 秒两段，均为 3 层。每 3 帧抽 1 帧的 3 个起点均得两段，其中一次首段层数未知。每 6 帧抽 1 帧时旧 150 ms 起始容差全部漏掉。仅把 max_start_gap_ms 改为 300 后，6 个起点均得两段，层数均未知，出站必须映射 -1。不要把 300 ms 直接替换所有时间门槛。低帧率建议在候选窗口补跑原帧，复核 reach 的 150 ms 连续性和 ±120 ms 投票窗口是否仍可满足，不能靠复制帧增加票数。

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

**一个事件按原始版和标注版分组，每组内录像与关键帧分目录。** 板端先按本地任务号隔离，后端按返回的 event_id 建私有目录。下面用 event-22 举例。original/ 放原始资料，annotated/ 放同时间、同名的标注资料。各自的 videos/ 只存 MP4，keyframes/ 只存图片。无图时不创建 keyframes/。manifest.json 只放一次。

```text
event-22/
├── manifest.json
├── original/
│   ├── videos/
│   │   └── 20261219T021500000Z_20261219T021510000Z.mp4
│   └── keyframes/
│       ├── 20261219T021502000Z.jpg
│       ├── 20261219T021503000Z.jpg
│       ├── 20261219T021505000Z.jpg
│       ├── 20261219T021507000Z.jpg
│       └── 20261219T021508000Z.jpg
└── annotated/
    ├── videos/
    │   └── 20261219T021500000Z_20261219T021510000Z.mp4
    └── keyframes/
        ├── 20261219T021502000Z.jpg
        ├── 20261219T021503000Z.jpg
        ├── 20261219T021505000Z.jpg
        ├── 20261219T021507000Z.jpg
        └── 20261219T021508000Z.jpg
```

- 视频文件名为 `{片段首帧UTC}_{片段末帧UTC}.mp4`，取 recording 的真实首末帧，包含动作前后预留。时间格式 YYYYMMDDTHHmmssfffZ，精确到毫秒。图片名为 `{该帧UTC}.jpg` 或真实 PNG 对应的 .png，时间取 captured_at。例中 02、03、05、07、08 秒依次是操作前、起手、峰值、收手、操作后。它们是选帧时机，不建五个子目录，不给文件名加动作名、编号或版本后缀。不足 5 帧时只保留真实时间点。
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

### interaction-5 · 每组 1 段录像，5 个关键帧

```json
{
  "recording": {
    "started_at": "2026-12-19T02:15:00.000Z",
    "ended_at": "2026-12-19T02:15:10.000Z",
    "file_name": "20261219T021500000Z_20261219T021510000Z.mp4"
  },
  "event": {
    "human_id": "H1",
    "action": "interaction",
    "camera_id": "shelf-demo",
    "started_at": "2026-12-19T02:15:03.000Z",
    "ended_at": "2026-12-19T02:15:07.000Z"
  },
  "action_detail": {
    "shelf_id": "E3",
    "levels": 3,
    "review_reasons": [],
    "images": [
      {
        "file_name": "20261219T021502000Z.jpg",
        "captured_at": "2026-12-19T02:15:02.000Z"
      },
      {
        "file_name": "20261219T021503000Z.jpg",
        "captured_at": "2026-12-19T02:15:03.000Z"
      },
      {
        "file_name": "20261219T021505000Z.jpg",
        "captured_at": "2026-12-19T02:15:05.000Z"
      },
      {
        "file_name": "20261219T021507000Z.jpg",
        "captured_at": "2026-12-19T02:15:07.000Z"
      },
      {
        "file_name": "20261219T021508000Z.jpg",
        "captured_at": "2026-12-19T02:15:08.000Z"
      }
    ]
  }
}
```

### interaction-2 · 每组 1 段录像，2 个关键帧

```json
{
  "recording": {
    "started_at": "2026-12-19T02:15:00.000Z",
    "ended_at": "2026-12-19T02:15:10.000Z",
    "file_name": "20261219T021500000Z_20261219T021510000Z.mp4"
  },
  "event": {
    "human_id": null,
    "action": "interaction",
    "camera_id": "shelf-demo",
    "started_at": "2026-12-19T02:15:03.000Z",
    "ended_at": "2026-12-19T02:15:07.000Z"
  },
  "action_detail": {
    "shelf_id": "E3",
    "levels": -1,
    "review_reasons": [
      "level_unknown",
      "interaction_uncertain",
      "insufficient_frames"
    ],
    "images": [
      {
        "file_name": "20261219T021504000Z.jpg",
        "captured_at": "2026-12-19T02:15:04.000Z"
      },
      {
        "file_name": "20261219T021506000Z.jpg",
        "captured_at": "2026-12-19T02:15:06.000Z"
      }
    ]
  }
}
```

### interaction-0 · 每组 1 段录像，0 个关键帧

```json
{
  "recording": {
    "started_at": "2026-12-19T02:15:00.000Z",
    "ended_at": "2026-12-19T02:15:10.000Z",
    "file_name": "20261219T021500000Z_20261219T021510000Z.mp4"
  },
  "event": {
    "human_id": null,
    "action": "interaction",
    "camera_id": "shelf-demo",
    "started_at": "2026-12-19T02:15:03.000Z",
    "ended_at": "2026-12-19T02:15:07.000Z"
  },
  "action_detail": {
    "shelf_id": null,
    "levels": -1,
    "review_reasons": [
      "shelf_unknown",
      "level_unknown",
      "interaction_uncertain",
      "insufficient_frames"
    ],
    "images": []
  }
}
```

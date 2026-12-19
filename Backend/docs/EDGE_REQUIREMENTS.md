# 边缘设备接入与快递丢失追踪需求规格

> 当前项目落地说明（覆盖下文旧草案中与复核冲突的内容）
> 上报以 [EDGE_API.md](EDGE_API.md) 为准，由服务器分配 ID，重复 POST 不去重。开启后每个新事件建一条 `video_analyses` 记录。出入只生成描述，交互另核对动作、时间、货架与层号。输入来自视频，5 帧用于定位。模型独立观察，后端比较声明。结果由事件详情的 `video_analysis` 读取。无单独复核端点，不改变包裹候选排序。见 [视频分析](VIDEO_ANALYSIS.md)。

> 文档版本：0.1（草案，待联调参数冻结）
> 日期：2026-12-18
> 受众：目标项目实现团队（栈无关规格；本项目文件落位仅作参考映射）
> 来源方案：`EDGE_BACKEND_PLAN.md`（边缘直连后端，含第 13 节丢失收敛复现规格）
> 字段与算法基线：本文件第 7–9 节为目标项目必须实现的契约；第 13 节列出的待联调参数冻结前不得视为已确认实现细节。

## 1. 目的与阅读方式

> **v0.5 落地覆盖说明（2026-12-19，以 `docs/EDGE_API.md` 为准）**：本规格为早期目标草案，下述条款已被 v0.5 实现取代，冲突时以 `EDGE_API.md`/`API_DESIGN.md`/`openapi.yaml` 为准——① D-02「后端导出特征、边缘本地比对」**作废**：改为服务端多模板比对（1–5 行探针 × 每档案 1–5 条模板，`decision` 枚举），特征不导出，无导出接口；② 关键帧由「恰好 5 张」改为 **0–5 张双版**（`original_files`+`annotated_files` 同名配对），不足 5 张须在 `review_reasons` 声明 `insufficient_frames`；③ `human_id` 不再由边缘生成唯一随机串，建档由**服务端发号 `H{id}`**；④ 幂等：本期不做 `Idempotency-Key`（10.1/FR-E 相关条款暂不生效），响应丢失先对账、禁止盲重传；⑤ 货架层：`shelf_id` 可空、`levels=-1` 为未知层，事件级 `shelf_id/levels/review_reasons` 为权威值（动作详情双写），须与 `review_reasons` 交叉校验；⑥ 文件名与时间强校验（视频/图片时间戳须等于清单声明时间），仅 MP4、双视频时长容差默认 1000ms；⑦ 查人/建档阈值可由请求 `thresholds` 按动作覆盖，缺省为服务端配置；同机位占用为进程内 600s 状态（单进程部署）；⑧ `camera_id` 仅格式校验（1–100 字符），后端随机发号、不校验台账、未配置机位不拒收。D-06 中「导出接口风险」随 ① 一并失效；10.3 的其余安全口径（不鉴权仅限受信网络等）仍有效。

本规格定义目标项目需要实现的四组能力：人物档案与特征导出、边缘录像上报、多模态复核、快递丢失收敛查询。前三组把边缘设备产生的事实安全地落到后端，后一组在快递丢失时按单号定位货架与层数，并收敛出可能错取的人。

阅读约定：

- “必须/不得”表示验收时逐条核对的强制要求；“可选”表示目标项目可裁剪但裁剪时须给出等价口径。
- 本项目现有实现细节（如 FastAPI 文件组织、迁移脚本编号）只出现在“参考映射”小节，不构成目标项目的实现约束。
- 文中“候选人”仅表示“在目标货架/层数/时段内有过交互且已识别的人物”，不得表述为偷取人、责任人或已确认取走目标包裹。

## 2. 已确认决策（2026-12-18）

| 编号 | 事项 | 决策 | 对实现的影响 |
| --- | --- | --- | --- |
| D-01 | 文档与实现口径 | 栈无关的目标项目实现规格 | 只约束表、接口、算法、错误与验收，不约束语言/框架/目录 |
| D-02 | 特征比对方式 | 后端导出人物特征到边缘，边缘本地比对 | v0.5 已作废（见文首覆盖说明）：改为服务端多模板比对，特征不导出、比对结果由后端判定；原导出方案仅作历史草案 | |
| D-03 | 复核不一致处置 | 仅记录结论，不改原始事件、不降级候选资格 | 复核表独立落库；收敛分层只用结论排序，不自动排除 |
| D-04 | 丢失查询留痕 | 纯只读查询，不落库、不建追踪单、不导出报告 | 查询事务内不得写入任何业务表；留痕走既有人工核查逐事件保存 |
| D-05 | 本期范围 | 四模块全量：人物档案、边缘上报、多模态复核、包裹层数与丢失收敛 | 按第 11 节里程碑分期，但四组需求均在本规格内 |
| D-06 | 设备鉴权 | 目标态为全局共享服务账号；MVP 版本暂不做鉴权 | MVP 接口不校验凭据，但必须预留鉴权接入点；正式暴露特征导出前必须启用共享服务账号校验（见 3.3、10.3） |
| D-07 | 时间采信 | 信任边缘 UTC，后端强校验 | `started_at` 与帧时间可由边缘绝对时间换算；后端校验单调性与窗口包含关系（见 FR-C-03） |
| D-08 | 复核模型 | 只定输入/输出接口契约，不绑定厂商/model | 目标项目用配置注入端点、模型名与密钥；结构化输出校验由后端强制 |

已确认的业务口径（沿用来源方案）：层数自下而上从 1 起、单个整数；每个交互动作 0–5 张关键帧且以时间戳命名可排序（v0.5 修订，见覆盖说明）；人物 ID 由服务端建档生成 `H{id}`（v0.5 修订）；一段录像至多一个动作（`in/out/interaction`），是否同一个人由边缘策略确定；`in/out` 无货架层数与图片，`interaction` 不含停留且必须带货架（可空）、层数（可为 -1 未知层）与复核原因声明，关键帧 0–5 张（v0.5 修订）。

## 3. 范围

### 3.1 范围内

1. 人物档案：建档、单查、增量列表导出、代表截图读取；特征精确重复兜底。
2. 边缘上报：一次提交 1 段录像 + 1 个事件 + 0–5 张关键帧（原始版与标注版双组文件），转换为统一事实表；本期无幂等键，响应丢失先对账禁止盲重传。
3. 多模态复核：交互事件异步复核（领取、调用、结构化校验、终态落库、可重试），可选描述语义编码。
4. 包裹与丢失追踪：入库流水新增层数；按 `parcel_no` 定位货架/层数，在时间窗内收敛可能错取人。

### 3.2 范围外

- App 上传原片、原片异步解析管线、App/Agent 客户端改造（接入项目已有时才消费读取字段）。
- 服务端人脸/外观比对、跨镜追踪、自然人身份认定。
- 包裹—事件自动归属绑定、责任认定、报告导出、追踪单建单（D-04）。
- 移库、入出库离线补录、历史无层数流水回填猜测值。

### 3.3 MVP 与鉴权演进

MVP 阶段按 D-06 不做鉴权，接口可匿名调用；实现时仍须满足：

- 所有接口在代码结构上经过统一的“准入校验”拦截点，MVP 直通，但不得把校验逻辑散落删除；启用共享服务账号时只改该拦截点。
- 特征导出在 MVP 仅允许部署于受信网络/本地环境；文档与部署说明必须标注“禁止在未启用鉴权时暴露到公网”。
- 目标态：全局共享服务账号（一个服务账号 + 一个密钥，多台边缘共用），校验通过后才可建档、上报与导出特征；按机位授权如未来需要，另行评审。

## 4. 角色、系统与边界

| 角色/系统 | 职责 | 不负责 |
| --- | --- | --- |
| 边缘设备 | 采集、动作分类、层数初判、5 帧抽取、特征生成与本地比对、建档与上报、断网补传 | 不直接写数据库；不做多模态复核 |
| 后端 | 校验、转换、持久化、多模板比对、媒体存储、复核调度、丢失收敛查询 | 不改写原始事件 |
| 管理端/调用方 | 扫码/输单号、人工指定时间窗、查看候选与关键帧、逐事件人工核查留痕 | 不自动确认候选人责任 |
| 多模态服务 | 按契约接收图片与声明，返回结构化判定 | 不持久化业务数据；其结论不覆盖边缘原始声明 |

参考流程（建档与上报合并视角）：

```text
边缘设备 --查档案/导出特征--> 后端 --本地比对--> 同一人: 不建档 / 不同: 建档(特征+截图)
边缘设备 --上传录像+事件+5帧--> 后端 --校验转换落库--> interaction 时生成 pending 复核
复核 worker --调用多模态--> 后端落复核结论(独立于原始事件)
管理端 --按单号丢失查询--> 后端 --锚点定位+跨录像收敛--> 候选人列表(只读)
```

## 5. 业务流程

### 5.1 人物建档与比对

1. 边缘设备识别到新人候选时，先查询后端档案（单查或增量导出后本地缓存）。
2. 已有档案：边缘导出特征在本地与探针比对。结论为同一人时不重复建档，后续事件直接使用已有 `person_id`；不同时生成新随机 `person_id` 并调用建档接口。
3. 未建档：边缘生成 512 维特征与代表截图，调用建档接口。后端校验向量、模型空间并计算特征摘要；精确摘要重复（不同 ID、相同模型空间、向量逐值相同）时不新建，返回已有 `person_id`。
4. 未识别到人物时事件 `person_id=null`，不得编造档案。

### 5.2 边缘录像上报

1. 边缘完成一段录像的动作判定后，一次提交视频、事件与关键帧（断网时落盘，恢复后以同一 ID 与同一字节补传）。
2. `interaction`：事件必须含货架编号（可空，置空须声明 `shelf_unknown` 且层数为 -1）、自下而上的层数（-1 为未知层）或未知声明、动作起止绝对时间与 0–5 张帧；每张帧给出可排序时间存入 `captured_at` 列，后端换算为相对录像起点的偏移。
3. `in/out`：事件不含货架、层数与图片；后端落事件但不生成关键帧行。
4. 后端转换后单事务发布录像、事件、帧；`interaction` 同时生成一条待复核记录。失败整包回滚，不留半包事实。

### 5.3 多模态复核

1. 复核 worker 领取 `pending` 行，组装该事件关键帧（0–5 张，按偏移顺序；v0.5 修订）与边缘声明（货架、层数、动作窗口）调用多模态服务。
2. 服务返回结构化结果后，后端严格校验枚举与数值范围，通过则落 `completed` 与结论（`consistent/inconsistent/inconclusive`）、观察到的货架/层数、描述与模型标识；校验失败或调用失败落 `failed` 与受控错误码，可人工/自动重试重置为 `pending`。
3. 复核不修改原始事件任何字段（D-03）；描述可选编码为文本向量供语义检索，编码未配置不阻塞复核完成（可选后置）。

### 5.4 包裹入出库与层数

1. 管理员确认入库时必须同时登记货架编号与层数（1–20，自下而上）；出库不传层数，后端保留最近入库位置供历史回看。
2. 包裹当前状态与位置始终从流水派生：无流水 `pending`、最新入库 `in_stock`（含位置）、最新出库 `outbound`（当前位置为空）。
3. 历史无层数流水保留未知，不回填估计值。

### 5.5 快递丢失收敛

1. 调用方提交 `parcel_no`（与可选 `as_of`/人工时间窗）。后端按单号精确查包裹，取最近一次入库为锚点（货架、层数、入库时间）。
2. 默认时间窗为 `[锚点入库时间, as_of)`（半开）；锚点后已有合法出库时右界截断到出库时间并在响应标注。人工窗优先，须合法且不晚于 `as_of`。
3. 在窗内跨录像检索：已发布、起点可换算绝对时间、目标货架与层数一致的 `shelf_interaction` 事件，并关联多模态复核结论。
4. 按 `person_id` 分组输出候选：复核为 `consistent` 优先（Tier A），已知人物其次（Tier B）；未知人物事件单列（Tier C，不与候选人混合）。层内按末次交互时间倒序、`person_id` 升序。禁止输出未经校准的概率分数。
5. 全程只读（D-04）：不写业务表；无覆盖、未建档、未入库、位置不完整等情形分别返回明确状态（第 9 节）。

## 6. 功能需求

### 6.1 人物档案（FR-P）

| 编号 | 需求 | 验收要点 |
| --- | --- | --- |
| FR-P-01 | 建档接口 MUST 接受稳定 `person_id`、特征数组与维度、`model_name/model_version`、`first_seen_at`、可选 `source_camera_id` 与可选代表截图（PNG/JPEG） | 缺必填 422；维度与数组长度不一致 422 |
| FR-P-02 | 后端 MUST 校验向量有限且非零并计算 `feature_sha256`；存储类型用无定长向量 + 维度列，当前模型空间为 512 维 | 全零/NaN/Inf 向量 422；不把 512 写死在类型上 |
| FR-P-03 | 同 `person_id` + 同特征摘要 + 同截图重放 MUST 返回 200 原结果；同 ID 异特征 MUST 409 | 重放不新增行 |
| FR-P-04 | 不同 `person_id` 但同模型空间下特征摘要精确相同 MUST 不新建，返回已有 `person_id` 并标 `duplicate_detected=true`（200） | 近似重复不由后端判断，仍归边缘策略 |
| FR-P-05 | 单查与增量列表导出 MUST 返回元数据与特征数组及模型空间；列表支持 `model_name/model_version/since_created_at/limit`，`limit` 默认 100、上限 500 | 超限钳制或 422 按目标项目统一口径（须在接口文档注明） |
| FR-P-06 | 代表截图 MUST 经真实图片解码校验后存私有媒体存储，库内只存存储键与 `available/missing`；读取接口返回真实字节，缺失 404 `media_missing` | 坏图建档整单失败；字节回读一致 |
| FR-P-07 | 档案 MUST 只追加（一期无更新/删除接口）；日志 MUST NOT 记录向量值 | 代码审查确认无 UPDATE/DELETE 路径 |

### 6.2 边缘上报（FR-E）

| 编号 | 需求 | 验收要点 |
| --- | --- | --- |
| FR-E-01 | 上报接口 MUST 接受一份清单 + 原始版与标注版两组文件（各 1 段视频 + 仅 interaction 时 0–5 张同名帧文件）；清单含录像 ID、摄像头、配置版本、起止绝对时间、事件 ID、动作、事件起止、人物 ID（可空）、货架/层数（条件必填）、每帧 ID/文件名/绝对时间 | 缺文件、多文件、帧数不符 422 |
| FR-E-02 | 映射 MUST 为：`in→enter_zone`、`out→leave_zone`、`interaction→shelf_interaction`；层数直落单整数（自下而上 1–20）；货架落区域字段且须在该摄像头配置版本内 | `in/out` 带货架/层数/帧 422 |
| FR-E-03 | 时间换算 MUST 为：`duration = ended_at − started_at`；事件与帧偏移 = 绝对时间 − `started_at`；各时间须单调且在录像窗口内，帧时间严格递增 | 越界/倒置/不递增 422 |
| FR-E-04 | `person_id` 非空 MUST 已建档，否则整包 422 `person_not_enrolled`；为空传 `null` | 不自动建档 |
| FR-E-05 | 发布 MUST 单事务写录像/事件/帧（与生成复核 pending 同事务）；同录像 ID 同清单+同字节重放 200 异内容 409；媒体校验失败整包回滚并清理暂存文件 | 无半包行；重启可回读 |
| FR-E-06 | 视频 MUST 经探测校验与声明时长一致（容差见第 13 节）；帧与视频只接受真实字节与安全 basename，不接受客户端路径/URL/存储键 | 坏媒体 422/415 按目标项目口径并注明 |

### 6.3 多模态复核（FR-R）

| 编号 | 需求 | 验收要点 |
| --- | --- | --- |
| FR-R-01 | 仅 `interaction` 事件 MUST 生成一条复核行（`pending`）；`in/out` 不生成；一事件至多一行 | 重放上报不重复生成 |
| FR-R-02 | worker MUST 租约领取防重复执行，执行在事务外，重计算不阻塞上报请求；过期 `running` 可重置 `pending` | 并发领取同一行仅一个成功 |
| FR-R-03 | 调用输入 MUST 为按序 5 帧 + 边缘声明（货架、层数、窗口）；提示 MUST 要求“不一致或看不清如实给 `inconclusive`，不得猜测” | 不得把声明当结论预置给模型 |
| FR-R-04 | 输出 MUST 为结构化对象 `{verdict, observed_shelf_id, observed_shelf_level, description}`；后端 MUST 严格校验枚举、层数 1–20、类型，校验不过按失败落库 | 半截/越界输出不得写 `completed` |
| FR-R-05 | 成功/失败终态 MUST 记录模型标识、尝试次数、受控 `error_code`（失败时）、起止时间；失败行可重置重试 | 重置后可再次领取 |
| FR-R-06 | 复核 MUST NOT 修改原始事件字段；描述语义编码为可选后置，启用时回填向量关联，未启用不影响复核终态 | 复核前后事件逐值比对一致 |

### 6.4 包裹与丢失收敛（FR-L）

| 编号 | 需求 | 验收要点 |
| --- | --- | --- |
| FR-L-01 | 入库确认 MUST 新增必填 `shelf_level`（整数 1–20、自下而上），与货架一并校验归属；出库 MUST 禁止传层数（传了 422） | 历史无层数流水读回为 `null` |
| FR-L-02 | 状态与当前位置 MUST 从流水派生且包含当前层数；同 `record_id` 幂等比较 MUST 包含层数 | 重放 200、异层数 409 |
| FR-L-03 | 丢失查询 MUST 按 `parcel_no` 文本精确匹配（保留前导零/大小写，不转数值）定位包裹，未建档 404 `parcel_not_registered` | 去零查询不应误命中 |
| FR-L-04 | 锚点 MUST 为 `as_of` 前 `sequence_no` 最大的一条入库；无入库 422 `parcel_never_inbound`；锚点层数为 `null` 返回 `location_incomplete` 且不做层级收敛 | 见第 12 节分支样例 |
| FR-L-05 | 时间窗 MUST 支持默认推导与人工指定；人工窗起止倒置或晚于 `as_of` 422 `invalid_window`；锚点后合法出库须截断右界并回显 `anchor_outbound_at` | 响应回显最终窗与 `window_source` |
| FR-L-06 | 收敛 MUST 跨录像聚合已发布且起点可换算的交互事件（目标货架+层数、半开窗相交即纳入），并输出覆盖计数：已纳入录像数、未纳入（起点空/未授权）数、命中事件数 | 未纳入不得计作“无事件” |
| FR-L-07 | 候选 MUST 按人分组并分层 A/B/C 排序（5.5）；未知人物单列；MUST NOT 输出概率分数 MUST NOT 认定责任 | 排序与分组见固定样例断言 |
| FR-L-08 | 查询 MUST 只读：执行前后业务表行数不变，结果不写事件、不建核查记录 | 测试断言无副作用 |

### 6.5 通用（FR-C）

| 编号 | 需求 |
| --- | --- |
| FR-C-01 | 所有时间对外用 ISO 8601 UTC（`Z`、最多毫秒）；库内绝对时间用带时区类型，偏移用整数毫秒 |
| FR-C-02 | ID 均为调用方生成的稳定字符串（1–100 字符），网络重试复用原 ID 与原字节；重新分析必须新 ID |
| FR-C-03 | 信任边缘 UTC（D-07）但强校验：起止有序、帧递增、事件在录像内、`ended_at > started_at`；未校准/无法换算的录像 `started_at=null` 并计入覆盖缺口 |
| FR-C-04 | 未知保留未知：无人物、层数、货架、检测框分别用 `null`，不得默认值填充伪装已知 |
| FR-C-05 | 已发布事实不可覆盖；纠正只能追加新事实/新结果并保留旧记录 |
| FR-C-06 | 错误响应 MUST 含稳定 `code` 与可读消息；日志只记受控错误码，不记向量、密钥、完整提示词 |

## 7. 数据模型

目标项目按自身栈建表，但表名、字段、约束语义须与下表一致；向量列用 pgvector 风格无定长 `vector` + 维度列，不写死 512。

### 7.1 `person_profiles`（新增）

| 字段 | 类型/约束 | 说明 |
| --- | --- | --- |
| `person_id` | TEXT PK | 边缘稳定随机串 |
| `feature` | VECTOR NOT NULL | 512 维外观向量，有限且非零 |
| `dimensions` | INTEGER NOT NULL | 等于 `vector_dims(feature)`，当前 512 |
| `model_name` / `model_version` | TEXT NOT NULL | 模型空间标识，不同空间禁止混用比对 |
| `feature_sha256` | TEXT NOT NULL | `(model_name, model_version, feature_sha256)` 唯一 |
| `cover_storage_key` / `cover_media_status` | TEXT NULL / `available\|missing` | 非空当且仅当 available |
| `first_seen_at` | TIMESTAMPTZ NOT NULL | 边缘上报首次建档时间 |
| `source_camera_id` | TEXT NULL | 可选，审计用 |
| `created_at` | TIMESTAMPTZ NOT NULL | 后端写入时间 |

不建向量 ANN 索引（一期边缘本地比对）；未来改服务端比对须先固定模型空间并评测召回/延迟。

### 7.2 事实三表映射（复用既有语义，不照搬边缘四表）

| 目标表 | 关键字段 | 边缘来源/规则 |
| --- | --- | --- |
| `recordings` | `recording_id, camera_id, config_version, source_mode='sdk', started_at, duration_ms, manifest_sha256, storage_key, media_status, publication_status='published'` | 时长由起止派生；`ended_at` 不落库 |
| `events` | `event_id, recording_id, zone_id（货架）, shelf_level, person_id, track_key=null, event_type, observation_status='candidate', start/end_offset_ms, detection_source='automatic', summary=null` | `person_id` 约束须放宽为通用匿名编号（非空、≤100、无控制字符），兼容既有 `G` 编号命名空间 |
| `evidence` | `evidence_id, event_id, offset_ms, bbox_json=null, storage_key, media_status` | 仅 interaction 每帧一行；`in/out` 无行 |

### 7.3 `edge_interaction_reviews`（新增）

`edge_review_id` PK（服务端确定性，如 `edge-review:{recording_id}`）、`event_id` FK+UNIQUE、`status(pending/running/completed/failed)`、`verdict(consistent/inconsistent/inconclusive，可空)`、`observed_shelf_id`、`observed_shelf_level(1–20，可空)`、`description`、`model_key/model_version`、`embedding_id`（可空，FK 向量表）、`error_code`（仅失败）、`attempts≥0`、`worker_id/lease_expires_at`（running 当且仅当租约非空）、`created/started/finished/updated_at`。终态一致性规则参照任务表模式：终态必有完成时间，`completed` 必有结论且无错误码，`failed` 必有错误码。

### 7.4 包裹扩展（迁移）

`parcel_records` 新增可空 `shelf_level INTEGER`，约束：`inbound` 时 1–20，`outbound` 时必须 `null`。既有行迁移后为 `null`。`parcels` 本体不变（状态/位置/层数全部从流水派生，不复制存储）。参考映射：本项目迁移编号 `005`（档案+放宽 `person_id`）、`006`（复核）、`007`（包裹层数），既有库只走增量迁移不重建整库。

## 8. API 契约（统一前缀 `/api/v1`，MVP 鉴权直通见 3.3）

| 接口 | 调用方 | 权限（目标态） | 关键语义 |
| --- | --- | --- | --- |
| `POST /person-profiles` | 边缘建档 | 共享服务账号 | multipart（`profile` JSON + 可选 `cover`）；201 新建 / 200 重放或精确重复；同 ID 异特征 409 |
| `GET /person-profiles/{person_id}` | 边缘比对 | 共享服务账号 | 返回元数据 + 特征 + 模型空间；不存在 404 |
| `GET /person-profiles` | 边缘增量拉取 | 共享服务账号 | `model_name/model_version/since_created_at/limit` 过滤 |
| `GET /person-profiles/{person_id}/cover/media` | 边缘 | 共享服务账号 | 真实字节；缺失 404 `media_missing` |
| `POST /edge/recordings` | 边缘上报 | 共享服务账号 | multipart（`manifest` + `files`）；201 发布 / 200 重放 / 409 异内容 |
| `GET /events/{event_id}` | 只读调用方 | 共享服务账号（目标态） | 既有事件详情 + 可选 `interaction_review` 摘要 |
| `GET /events/{event_id}/interaction-review` | 只读/排障 | 同上 | 完整复核行 |
| `POST /parcels/{parcel_id}/records` | 管理端 | 管理端凭据（项目既有） | 入库新增必填 `shelf_level`；出库禁传 |
| `POST /parcels/lost-search` | 管理端 | 只读凭据 | 纯查询；8 种 `conclusion` 口径（第 9 节） |

请求示例（边缘上报 `manifest` 节略，其余字段见 FR-E-01）：

```json
{
  "schema_version": "edge-0.1",
  "recording": {"recording_id": "rec-1", "camera_id": "door-cam-1", "config_version": "v1", "started_at": "2026-12-18T09:05:00.000Z", "ended_at": "2026-12-18T09:15:00.000Z", "file_name": "source.mp4"},
  "event": {"event_id": "evt-1", "person_id": "person-a-001", "action": "interaction", "start_at": "2026-12-18T09:10:00.000Z", "end_at": "2026-12-18T09:12:00.000Z", "shelf_id": "E3", "shelf_level": 3, "frames": [{"evidence_id": "ev-1", "file_name": "20261218T091000000.jpg", "captured_at": "2026-12-18T09:10:00.000Z"}]}
}
```

丢失查询请求：`{"parcel_no": "000123456789", "as_of": "2026-12-18T12:00:00.000Z", "window_start": null, "window_end": null, "include_unknown_events": true}`（`as_of` 缺省服务端当前 UTC）。

参考映射（仅本项目）：`backend/core/models.py` 模式、`backend/api/edge.py` 路由、`backend/services/edge.py` 转换与发布、`backend/services/multimodal_review.py` + `backend/ai/providers.py` 适配器、`backend/manage.py` 迁移命令。目标项目按自身分层实现同名职责即可。

## 9. 状态与错误口径

通用：校验失败 422、同 ID 异内容 409、超限 413、未找到 404、媒体缺失 404 `media_missing`；依赖/模型故障不得伪装为空结果。

丢失查询 `conclusion`（HTTP）：

| conclusion | HTTP | 含义 |
| --- | --- | --- |
| `candidates_found` | 200 | 已知人物候选非空 |
| `no_candidates_in_coverage` | 200 | 覆盖内无命中；覆盖不完整时 `note` 须提示 |
| `only_unknown_events` | 200 | 仅未知人物事件命中 |
| `location_incomplete` | 200 | 锚点缺层数（历史数据），候选为空 |
| `parcel_not_registered` | 404 | 单号未建档 |
| `parcel_never_inbound` | 422 | 无入库流水无法定位 |
| `invalid_window` | 422 | 人工窗不合法 |
| `forbidden` | 403 | 目标态鉴权启用后无权限（MVP 直通，不产生此码） |

## 10. 非功能需求

### 10.1 一致性与幂等

发布事务原子性、清单摘要幂等、文件先校验后落盘、失败清理半成品；网络重试不产生重复事实。复核与原始事实最终一致（异步），读取接口须如实暴露 `pending/running` 而非等待。

### 10.2 可观测与运维

结构化日志含请求关联 ID；复核失败有受控错误码与尝试次数；提供失败复核重置命令与迁移命令；媒体缺失、覆盖缺口、未建档人物等计数可观测。

### 10.3 安全（MVP 例外与目标态）

MVP 按 D-06 不做鉴权，风险须在部署文档明示：特征导出接口无鉴权时只允许受信网络，且禁止公网暴露。目标态启用全局共享服务账号后：密钥只走环境变量/密钥管理，不得入仓或入日志；导出接口校验账号有效；向量值不得写日志与错误响应；媒体走私有存储不发临时公网链接。共享账号不区分机位，审计以请求来源与时间追溯，如未来需要按机位隔离另行评审。

### 10.4 性能与限额（参数化，联调冻结见第 13 节）

清单体积、媒体合计、单次事件/帧数量须有可配置上限并明确报错（参考本项目：清单 2 MiB、媒体 64 MiB、事件/帧各 5000/包）；复核 worker 并发、单次调用超时可配置；丢失查询须在授权录像范围内做索引化过滤（货架/层数/时间），禁止全表扫描式实现表述为验收依据为空结果。

## 11. 里程碑与交付顺序

| 里程碑 | 内容 | 完成判据 |
| --- | --- | --- |
| M1 人物档案 | 建表迁移、建档/单查/列表/封面、精确重复兜底 | FR-P 用例通过；真实建档→导出比对→不重复建档留痕 |
| M2 边缘上报 | 清单模式、转换、发布事务、幂等 | interaction/in/out 真实片段入库回读；重放/冲突/回滚通过 |
| M3 多模态复核 | 复核表、worker、契约适配器、读取接口 | 假适配器状态机通过 + 真实端点至少 1 例 `completed`（无端点时如实记未验证） |
| M4 包裹层数 | 入库层数迁移与接口、派生与幂等回归 | 存量流水不变断言通过；历史 `null` 读回正确 |
| M5 丢失收敛 | `lost-search` 服务与接口（纯只读断言） | 第 12 节固定样例逐项命中 |

## 12. 验收标准

### 12.1 通用门槛

每里程碑须附实际命令与输出（测试套件、接口调用、回读比对）；重启后档案、事实、复核、包裹流水可回读；设计文档通过不得代替业务验收。未验证项（真实模型、真实边缘片段）须显式标注。

### 12.2 固定验收样例（丢失收敛，复现必须逐项命中）

时间均为 UTC；调用方本应在目标态授权 `door-cam-1`（MVP 直通时结果相同）。种子：包裹 `p-1`/单号 `000123456789`，锚点入库 `r-in-1`（E3、层 3、2026-12-18T09:00:00Z、`admin-1`）；录像 rec-0（08:50 起、10 分钟）、rec-1（09:05 起、10 分钟）、rec-2（09:20 起、20 分钟）、rec-null（起点空）；人物 `person-a-001`（封面 available）、`person-b-002`、`person-c-003`、`person-d-004`、`person-e-005`、`person-f-006`。交互事件：`evt-5`（rec-0，08:55，A，E3/3，锚点前）、`evt-4`（rec-1，09:08，B，E3/2，层不符）、`evt-1`（rec-1，09:10，A，E3/3，consistent）、`evt-7`（rec-1，09:15，E，E4/3，货架不符）、`evt-8`（rec-1，09:18，F，E3/3 但 `enter_zone`，类型不符）、`evt-2`（rec-2，09:30，A，E3/3，inconsistent）、`evt-3`（rec-2，09:35，`null`，E3/3，pending）、`evt-6`（rec-null，D，E3/3，无法换算）。

请求 `{"parcel_no":"000123456789","as_of":"2026-12-18T12:00:00.000Z"}` 预期：`conclusion=candidates_found`；锚点与窗口 `[09:00,12:00)`、`source=derived`；`coverage={published_recording_count:2, uncovered_recording_count:1, matched_event_count:3}`；`candidates` 仅 `person-a-001`（Tier A，`[evt-1,evt-2]`，09:10–09:30，`verdicts=[consistent,inconsistent]`，`cover_available=true`）；`unknown_events` 仅 `evt-3`、计数 1；`note` 含“不证明…目标包裹”语义。分支：单号不存在→404 `parcel_not_registered`；仅建档无流水→422 `parcel_never_inbound`；锚点层数空→200 `location_incomplete`；人工窗 09:34–09:40→`only_unknown_events` 且 `source=manual`；合法入库无命中→`no_candidates_in_coverage`；窗倒置/晚于 `as_of`→422 `invalid_window`；目标态无授权→403。

### 12.3 其余模块验收要点

建档：201/200 重放/409 冲突/精确重复返回已有 ID/封面字节一致/坏向量拒绝。上报：三类动作发布与回读、帧偏移与绝对时间互推、重放 200 与异内容 409、坏媒体整包回滚无残留、未建档人物 422。复核：状态机、非法输出落失败、重试可达终态、原始事件逐值不变。

## 13. 待联调确认参数（未决项，冻结前不得假设）

| 编号 | 参数 | 影响 | 获取方式 |
| --- | --- | --- | --- |
| T-01 | 图片文件名时间戳格式、时区与毫秒精度（真实样例 2–3 个） | `captured_at` 解析（FR-E-01/03） | 边缘提供真实文件名 |
| T-02 | 向量模型名/版本（固定 512 维）与数值范围 | 模型空间与导出兼容 | 边缘提供模型标识 |
| T-03 | 各机位 `camera_id`、生效 `config_version`、货架清单 | 配置校验与锚点层数归属 | 逐机位建配置 |
| T-04 | 视频容器/编码与时长容差、典型时长/帧数 | ffprobe 校验阈值（FR-E-06） | 真实片段联调 |
| T-05 | 代表截图尺寸/格式与必传规则 | 封面媒体规则（FR-P-06） | 真实样本确认 |
| T-06 | 多模态端点、模型名、计费/延迟/超时预算 | FR-R 配置与失败率 | 选型后配置注入 |
| T-07 | 接口限额（清单/媒体/件数）与列表 `limit` 超限口径 | 10.4、FR-P-05 | 联调压测后冻结 |
| T-08 | MVP 无鉴权部署边界与启用共享服务账号的切换条件 | 10.3 安全验收 | 部署评审确认 |

## 14. 追溯矩阵

| 需求组 | 来源方案 | 验收 |
| --- | --- | --- |
| FR-P 人物档案 | 方案 3.1、4.1–4.2、10 | 本文件 12.3 建档用例；安全见 10.3 |
| FR-E 边缘上报 | 方案 3.4、4.3 | 12.3 上报用例 |
| FR-R 多模态复核 | 方案 3.3、第 6 节 | 12.3 复核用例（D-03/D-08） |
| FR-L 包裹与丢失 | 方案 13.2–13.7 | 12.2 固定样例逐项断言（D-04） |
| FR-C 通用 | 方案第 2、7 节 | 各模块用例 + 重启回读 |

## 附录 A：枚举汇总

动作 `in/out/interaction`；事件类型 `enter_zone/leave_zone/shelf_interaction`（本规格不产生 `dwell`）；复核状态 `pending/running/completed/failed`；判定 `consistent/inconsistent/inconclusive`；包裹状态 `pending/in_stock/outbound`；丢失结论见第 9 节；层数均为自下而上 1–20，未知 `null`。

## 附录 B：参考映射（本项目，非目标项目约束）

本项目落地文件：`backend/core/models.py`、`backend/services/edge.py`（新建）、`backend/services/multimodal_review.py`（新建）、`backend/ai/providers.py`（新增适配器）、`backend/api/edge.py`（新建）、`backend/core/settings.py`（`multimodal_*` 配置）、`backend/manage.py`（迁移/重试命令）、`docs/database/migrations/005|006|007` 与 OpenAPI/样例/模块文档同步。目标项目仅需实现等价职责与契约。




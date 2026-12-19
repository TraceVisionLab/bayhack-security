# person-reid-matching Specification

## Purpose

服务端多行探针与多模板人物档案的余弦比对规则：门口（in/out）行分聚合与占用防重、货架（interaction）单请求整段一对一判定，输出 matched/no_match/ambiguous/insufficient_support 四态决策，阈值可按请求覆盖。

## Requirements

### Requirement: Door scoring aggregates probe rows per profile

系统 SHALL 在 `action` 为 `in`/`out` 时，对每个探针行与每个档案计算行分：该行向量对档案全部当前 `model_version` 模板的余弦相似度取最高至多 3 个的均值（模板少于 3 个时用全部）；档案总分取各行行分的中间值（偶数行取中间两值均值）。所有向量在计算前逐行 L2 归一化，零向量已在入参校验层拒绝。

#### Scenario: Best profile chosen by median row score

- **WHEN** 探针共 3 行，两名档案的中位行分分别为 0.81 与 0.62
- **THEN** 最佳档案为中位行分 0.81 的人物

#### Scenario: Few templates use all of them

- **WHEN** 某档案只有 1 个模板
- **THEN** 其行分等于探针行与该唯一模板的余弦相似度，不与缺失模板凑数

### Requirement: Door decision distinguishes matched, ambiguous and insufficient support

系统 SHALL 按以下顺序判定门口结果（阈值缺省值：最佳分线 0.75、疑似重复线 0.60、领先边距 0.10、支持行分线 0.70、最少支持行数 3）：档案库为空或最佳中位分低于疑似重复线时返回 `no_match`；最佳中位分达疑似重复线但探针行数或达到支持行分线的行数不足最少支持行数时返回 `insufficient_support`；满足支持行数时若最佳中位分达最佳分线且领先第二名中位分至少边距（库中仅一份档案时第二名取 -1）则判定 `matched`，否则返回 `ambiguous`。`similarity` 为最佳档案中位分，空库时为 null；仅 `matched` 时 `exists=true` 且给出 `human_id`。

#### Scenario: Supported best profile matches

- **WHEN** 探针 4 行中 3 行对最佳档案的行分均不低于 0.70，最佳中位分为 0.80 且领先第二名 0.15
- **THEN** 返回 `exists=true`、`decision=matched` 与最佳档案的 `human_id`、`similarity=0.80`

#### Scenario: Weak lead is ambiguous

- **WHEN** 最佳中位分为 0.80、支持行数达标，但仅领先第二名 0.03
- **THEN** 返回 `exists=false`、`decision=ambiguous`、`human_id=null`，不得据此建档

#### Scenario: Too few supporting rows

- **WHEN** 探针只有 2 行，或 4 行中只有 2 行达到支持行分线，而最佳中位分不低于 0.60
- **THEN** 返回 `exists=false`、`decision=insufficient_support`

#### Scenario: Low score is no match

- **WHEN** 最佳中位分低于 0.60
- **THEN** 返回 `exists=false`、`decision=no_match`，`similarity` 仍为该最佳中位分

### Requirement: Door occupancy prevents simultaneous reuse of one identity

系统 SHALL 在进程内按 `camera_id` 记录已判定 `matched` 的窗口（开始、结束、`human_id`，自判定时刻保留 600 秒，时长可由配置调整）：新的门口请求若与未过期窗口重叠超过 100ms 且最佳档案与已绑定人物不同，则判定降级为 `ambiguous`；重叠窗口为同一人物时不影响判定。占用状态不落库，进程重启即清空。

#### Scenario: Overlapping different person downgraded

- **WHEN** 同机位在重叠超过 100ms 的窗口内已绑定人物 A，新请求最佳档案为人物 B
- **THEN** 返回 `decision=ambiguous`、`human_id=null`

#### Scenario: Same person overlap unaffected

- **WHEN** 新请求最佳档案与未过期占用窗口的人物相同
- **THEN** 正常按门口判定规则返回

### Requirement: Shelf scoring assigns target and peers one-to-one per timestamp

系统 SHALL 在 `action=interaction` 时按 `captured_at` 升序逐时刻评分：将目标行与每个非 `null` 的同行 `peers` 特征分别对每个档案计算与门口相同的行分（最高至多 3 个模板余弦均值）；仅当某轨迹的最高分档案达到匹配分线（缺省 0.65）、且该轨迹领先其第二名档案、且任一竞争轨迹对同一档案的分差均不低于边距（缺省 0.08）时，该轨迹—档案对进入候选；按分数从高到低贪心分配，一名档案与一条轨迹在同一时刻至多分配一次。未达线或冲突落空的轨迹在该时刻无分配。

#### Scenario: Target wins uncontested assignment

- **WHEN** 某时刻目标对档案 A 行分为 0.80、对档案 B 行分为 0.60，且竞争者对 A 的行分不超过 0.70
- **THEN** 目标在该时刻分配到档案 A

#### Scenario: Contested assignment leaves target unassigned

- **WHEN** 目标与竞争者对同一档案的最高分差不足 0.08
- **THEN** 该时刻至多一条轨迹分配到该档案，另一轨迹无分配，不强行同时认领

### Requirement: Shelf session binding requires streak and coverage

系统 SHALL 在同一请求内按时刻顺序维护绑定：目标连续分配到同一档案达到连续次数（缺省 3 次、相邻支持间隔不超过 1000ms）时建立绑定；绑定后同一档案的分配计入已绑定观测，目标连续 3 次明确分配到其他档案解除绑定。最终某档案已绑定观测次数不少于最少绑定观测数（缺省 3）且占有效观测（目标行数）比例不低于缺省 0.60 时，判定 `matched` 并以该档案为会话身份，`similarity` 为已绑定观测行分的中间值。本请求只做整段时间判定，不跨多次请求保留追踪状态。

#### Scenario: Cold start binds on third support

- **WHEN** 目标在前 5 个时刻连续分配到同一档案且间隔均不超过 1000ms
- **THEN** 第 3 次起建立绑定，会话判定为该档案（覆盖 5/5）

#### Scenario: Insufficient coverage is not matched

- **WHEN** 某档案仅有 3 次已绑定观测但占有效观测低于 0.60
- **THEN** 返回 `exists=false`，不绑定该档案为会话身份

### Requirement: Shelf decision mapping keeps similarity diagnostic only

系统 SHALL 在货架判定中：无候选档案时返回 `no_match`；存在可分配支持但连续性或覆盖不足以绑定时返回 `insufficient_support`；竞争冲突使目标无法唯一分配且不满足绑定时返回 `ambiguous`。未命中（`no_match/ambiguous/insufficient_support`）时 `similarity` 恒为 null、`exists=false`、`human_id=null`；仅 `matched` 时给出已绑定档案与其中位分数。分数只作诊断，不得由板端凭单个分数改写结论。

#### Scenario: Shelf miss has null similarity

- **WHEN** 货架请求没有任何档案达到匹配分线
- **THEN** 返回 `decision=no_match`、`similarity=null`

#### Scenario: Shelf conflict is ambiguous

- **WHEN** 目标与竞争者多时刻互相争夺同一档案且无档案满足覆盖绑定
- **THEN** 返回 `decision=ambiguous`、`human_id=null`、`similarity=null`

### Requirement: Thresholds may be overridden per request

系统 SHALL 允许 `POST /person-profiles/exists` 以可选 `thresholds` 对象按当前 `action` 覆盖判定参数：门口只允许 `best_score/no_match_below/margin/support_score/min_support_frames`，货架只允许 `match_score/margin/hold_score/min_bound_observations/min_coverage`；分数与边距须在 [-1, 1]（边距 0–2）、覆盖比例须在 [0, 1]、行数类须为 1–5 的整数（拒绝布尔）。未指定字段使用服务端配置默认值，响应不回显阈值；出现其它动作的字段、未知字段或越界值返回 422 `validation_error`。

#### Scenario: Override changes the decision

- **WHEN** 调用方在货架请求中把 `match_score` 提高到 0.90 且目标最高行分只有 0.80
- **THEN** 不产生分配，该请求按无候选或证据不足判定，而不是按默认线命中

#### Scenario: Foreign threshold field rejected

- **WHEN** 货架请求携带门口字段 `best_score`
- **THEN** 返回 422 `validation_error`，不执行比对

# person-profile-registry Specification

## MODIFIED Requirements

### Requirement: Create person profile

系统 SHALL 通过 `POST /person-profiles` 接受 `profile`（含 `camera_id`、`action`（固定 `in`）、`started_at`、`ended_at`、`captured_at`、`features`、`first_seen_at`）与可选单张图片附件 `cover`（PNG/JPEG），服务端生成唯一 `human_id` 后创建档案并返回 201 与 `{id, human_id, first_seen_at, cover_available}`。`first_seen_at` 须落在 `[started_at, ended_at]` 内。服务端不按配置台账校验 `camera_id`（仅做 1–100 字符格式校验），也不复查调用方上一次查人结论：何时建档由调用方决定，`action` 不是 `in` 时返回 422。`features` 的 1–5 行向量在同一事务内整批写入模板（槽位按数组顺序 1 起、逐行 L2 归一化后存储），任一行不合法整单回滚；响应不得回显特征向量。

#### Scenario: Successful creation with cover

- **WHEN** 调用方提交合法的门口 `in` 批次（1–5 个向量、时刻递增、`first_seen_at` 在窗口内）与可解码的图片截图
- **THEN** 系统返回 201，响应包含服务端生成的 `id`、`human_id`、`first_seen_at` 与 `cover_available=true`

#### Scenario: Successful creation without cover

- **WHEN** 调用方提交合法档案但未上传代表截图
- **THEN** 系统返回 201 且 `cover_available=false`

#### Scenario: Server issues human id and stores templates

- **WHEN** 调用方以合法门口 `in` 批次提交建档（3 个向量、时刻递增、可选封面）
- **THEN** 系统返回 201 与服务端生成的 `human_id`，该人物在模板表有 3 行，封面可用性如实回显

#### Scenario: Non-in action rejected

- **WHEN** 调用方以 `action=interaction` 提交建档
- **THEN** 返回 422 `validation_error`，不创建档案

#### Scenario: Unconfigured camera still enrolls

- **WHEN** 调用方以配置台账之外的 `camera_id` 字符串提交合法 `in` 建档
- **THEN** 系统完成建档，不因机位未配置而拒绝

### Requirement: Validate feature vector

系统 SHALL 逐行拒绝长度不是 512、含 NaN/Inf 或全零的特征向量，建档与存在性判断均适用，返回 422 `invalid_vector`；向量的整批还要满足：行数 1–5、与 `captured_at` 等长、逐值按 float32 校验有限性，并在评分前逐行 L2 归一化。未知字段、缺失字段、行数与时刻数不一致返回 422 `validation_error`。

#### Scenario: Invalid vector rejected

- **WHEN** 调用方提交的任一行向量长度不是 512、含 NaN/Inf 或全为零
- **THEN** 系统返回 422 `invalid_vector` 且不写入档案

#### Scenario: One bad row rejects the batch

- **WHEN** `features` 共 3 行且第 2 行全零
- **THEN** 返回 422 `invalid_vector`，整单不落库

#### Scenario: Row count must match sampled times

- **WHEN** `features` 有 3 行而 `captured_at` 只有 2 个时刻
- **THEN** 返回 422 `validation_error`

### Requirement: Check existence by similarity

系统 SHALL 通过 `POST /person-profiles/exists` 接受新契约请求：`camera_id`、`action`、`started_at`、`ended_at`、等长对应的 `captured_at` 与 `features`（各 1–5 项）、可选 `thresholds`；`interaction` 必须携带 `peers`，`in`/`out` 不得携带。系统按 `person-reid-matching` 能力整段判定并返回 `{exists, human_id, similarity, metric, decision}`，`metric` 固定 `cosine`，不回显阈值；请求体上限独立 1 MiB，超限 413。

#### Scenario: Similar profile exists

- **WHEN** 门口探针的最佳中位分达到最佳分线、领先边距与支持行数要求
- **THEN** 系统返回 200，`exists=true`、`decision=matched`，`human_id` 为最佳档案编号，`similarity` 为其最佳中位分，`metric="cosine"`

#### Scenario: No similar profile

- **WHEN** 全部档案的最佳中位分低于疑似重复线
- **THEN** 系统返回 200，`exists=false`、`human_id=null`、`decision=no_match`，且 `similarity` 等于已算出的最佳中位分

#### Scenario: Empty registry

- **WHEN** 人物档案表为空
- **THEN** 系统返回 200，`exists=false`、`human_id=null`、`similarity=null`、`decision=no_match`

#### Scenario: Door miss returns no_match decision

- **WHEN** 门口探针的最佳中位分低于疑似重复线
- **THEN** 返回 200，`exists=false`、`human_id=null`、`decision=no_match`，`similarity` 为最佳中位分

#### Scenario: Shelf request requires peers

- **WHEN** `action=interaction` 的请求未携带 `peers`
- **THEN** 返回 422 `validation_error`

#### Scenario: Door request forbids peers

- **WHEN** `action=in` 的请求携带 `peers`
- **THEN** 返回 422 `validation_error`

#### Scenario: Sampled times must be ordered inside the window

- **WHEN** `captured_at` 未严格递增或落在窗口之外
- **THEN** 返回 422 `validation_error`，不执行比对

## REMOVED Requirements

### Requirement: Reject duplicate human_id

**Reason:** 新契约由服务端生成 `human_id`，客户端不再提交编号，故不存在「同编号重复建档」的拒绝分支；重复人风险改由调用方遵循查人 `decision` 负责。

**Migration:** 调用方删除建档请求中的 `human_id`，改为读取 201 回执中的服务端编号；旧载荷（含客户端 `human_id`）按未知字段返回 422。

### Requirement: Validate similarity threshold

**Reason:** 设备传入单阈值的口径被多参数阈值组取代：请求用可选 `thresholds` 按动作覆盖，缺省取服务端配置。

**Migration:** 调用方删除 `similarity_threshold`；需自定义判定线时按动作在 `thresholds` 中传对应字段，规则见 `person-reid-matching` 的「Thresholds may be overridden per request」。

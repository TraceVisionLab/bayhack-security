# person-profile-registry Specification

## Purpose

人物档案注册表：负责人物档案的建档存储，以及用探针特征向量与阈值在已有档案中判断是否存在相似人物，是边缘设备比对与建档决策的后端依据。

## Requirements

### Requirement: Create person profile

系统 SHALL 通过 `POST /person-profiles` 接受 `human_id`、512 维 `feature`、`first_seen_at` 与可选代表截图，校验通过后创建人物档案并返回 201 与自增 `id`。响应不得回显特征向量。

#### Scenario: Successful creation with cover

- **WHEN** 调用方提交未使用过的 `human_id`、合法的 512 维特征、合法的 `first_seen_at` 与可解码的图片截图
- **THEN** 系统返回 201，响应包含该档案的 `id`、`human_id`、`first_seen_at` 与 `cover_available=true`

#### Scenario: Successful creation without cover

- **WHEN** 调用方提交合法档案但未上传代表截图
- **THEN** 系统返回 201 且 `cover_available=false`

### Requirement: Reject duplicate human_id

系统 SHALL 在 `human_id` 已存在时拒绝建档并返回 409 与错误码 `person_conflict`，且不新建第二条档案。不同 `human_id` 的相同特征仍可各自建档。

#### Scenario: Duplicate human_id rejected

- **WHEN** 调用方以已存在的 `human_id` 再次建档
- **THEN** 系统返回 409 `person_conflict`，档案总数不变

### Requirement: Validate feature vector

系统 SHALL 拒绝长度不是 512、含 NaN/Inf 或全零的特征向量，建档与存在性判断均适用，返回 422 `invalid_vector`。向量逐值按 float32 校验有限性。

#### Scenario: Invalid vector rejected

- **WHEN** 调用方提交长度不是 512、含 NaN/Inf 或全为零的特征
- **THEN** 系统返回 422 `invalid_vector` 且不写入档案

### Requirement: Check existence by similarity

系统 SHALL 通过 `POST /person-profiles/exists` 接受 512 维探针特征与 `similarity_threshold`，按余弦相似度与全部档案计算并取最大值；最大值达到阈值（含等号）时返回 `exists=true` 与命中的 `human_id`。未达阈值时 `exists=false`、`human_id=null`，但仍返回最高相似度。

#### Scenario: Similar profile exists

- **WHEN** 档案中存在余弦相似度不低于阈值的向量
- **THEN** 系统返回 200，`exists=true`，`human_id` 为最高分档案的编号，`similarity` 为该最高分，`metric="cosine"`

#### Scenario: No similar profile

- **WHEN** 全部档案的最高余弦相似度低于阈值
- **THEN** 系统返回 200，`exists=false`、`human_id=null`，且 `similarity` 等于已算出的最高分

#### Scenario: Empty registry

- **WHEN** 人物档案表为空
- **THEN** 系统返回 200，`exists=false`、`human_id=null`、`similarity=null`

### Requirement: Validate similarity threshold

系统 SHALL 要求 `similarity_threshold` 为数字且在 -1 到 1 之间（含两端），违反时返回 422 `validation_error`。请求出现未声明字段或缺失必填字段同样返回 422。

#### Scenario: Threshold out of range

- **WHEN** 调用方提交小于 -1 或大于 1 的阈值
- **THEN** 系统返回 422 `validation_error` 且不执行判断

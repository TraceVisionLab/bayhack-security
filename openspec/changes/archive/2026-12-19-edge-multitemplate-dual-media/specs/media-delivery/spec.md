# media-delivery Specification

## MODIFIED Requirements

### Requirement: Stream recording media

系统 SHALL 通过 `GET /recordings/{recording_id}/media` 提供录像字节，并以可选查询参数 `variant` 选择版本：缺省或 `variant=original` 返回原始版（无参数 URL 与既有链接保持一致），`variant=annotated` 返回标注版；其余值返回 422 `validation_error`。响应行为不变：不带 `Range` 时返回 200 全量并带 `Accept-Ranges: bytes`；单段 `Range: bytes=<start>-<end>`（end 可省）返回 206 与 `Content-Range: bytes <start>-<end>/<size>`；响应带 `Cache-Control: private, max-age=0`，`Content-Type` 以入库时探测到的容器类型为准。

#### Scenario: Full response without Range

- **WHEN** 调用方不带 `Range` 请求已有文件的录像
- **THEN** 系统返回 200、完整字节、`Accept-Ranges: bytes` 与 `Content-Length`

#### Scenario: Single range returns partial content

- **WHEN** 调用方带 `Range: bytes=0-99` 请求一段 1000 字节的录像
- **THEN** 系统返回 206、前 100 字节与 `Content-Range: bytes 0-99/1000`

#### Scenario: Open-ended range

- **WHEN** 调用方带 `Range: bytes=900-` 请求一段 1000 字节的录像
- **THEN** 系统返回 206、最后 100 字节与 `Content-Range: bytes 900-999/1000`

#### Scenario: Annotated variant selected

- **WHEN** 调用方以 `variant=annotated` 请求一段已保存标注版的录像
- **THEN** 系统返回标注版字节，Range/HEAD 行为与原始版一致

#### Scenario: Invalid variant rejected

- **WHEN** 调用方以非 `original`/`annotated` 的 `variant` 请求录像
- **THEN** 系统返回 422 `validation_error`

### Requirement: Serve keyframe image

系统 SHALL 通过 `GET /events/{event_id}/action-details/{action_detail_id}/media` 返回关键帧图片字节，`Content-Type` 为图片格式（PNG 或 JPEG），`Cache-Control: private, max-age=300`；可选查询参数 `variant` 按与录像相同的规则选择原始版/标注版，缺省为原始版，非法值返回 422；`action_detail_id` 不属于该 `event_id` 时返回 404 `not_found`。

#### Scenario: Keyframe returned

- **WHEN** 调用方请求某事件下已有的关键帧
- **THEN** 系统返回 200、图片字节与对应图片类型的 `Content-Type`

#### Scenario: Detail id not under event

- **WHEN** 调用方以另一事件的 `action_detail_id` 请求本事件
- **THEN** 系统返回 404 `not_found`

#### Scenario: Annotated frame variant

- **WHEN** 调用方以 `variant=annotated` 请求已有标注图的关键帧
- **THEN** 系统返回同一帧的标注版字节

### Requirement: Distinguish missing row from missing bytes

媒体请求 SHALL 严格区分两类 404：行级资源不存在返回 `not_found`；行存在但所选版本（原始版或标注版）的存储键为空、文件不在私有存储中或不是普通文件时返回 `media_missing`；旧记录没有标注版时以 `variant=annotated` 请求同样按 `media_missing` 处理，不回退到原始版冒充。两者不得合并，错误体沿用统一的 `{code, message, request_id, details?}`。

#### Scenario: Row exists but file absent

- **WHEN** 录像行存在且存储键非空，但私有存储中没有对应文件
- **THEN** 系统返回 404 `media_missing`

#### Scenario: Row does not exist

- **WHEN** 调用方请求不存在的录像、动作详情或人物
- **THEN** 系统返回 404 `not_found`

#### Scenario: Empty storage key

- **WHEN** 行存在但所选版本存储键为空（含旧记录请求标注版）
- **THEN** 系统返回 404 `media_missing`

### Requirement: Never expose storage keys

媒体响应、错误体与日志 SHALL 不包含 `file_path`、`annotated_file_path`、`image_path`、`annotated_image_path`、`cover_path` 的值；媒体路径只由应用按行主键与百分号编码后的 `human_id` 拼装，标注版通过 `variant` 查询参数区分，不出现目录、组名或文件名。

#### Scenario: Response carries no storage key

- **WHEN** 调用方请求任意录像、关键帧或封面
- **THEN** 响应头、响应体与错误体中都不出现存储键

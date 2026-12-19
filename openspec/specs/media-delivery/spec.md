# media-delivery Specification

## Purpose

私有媒体分发能力：按行主键与 `human_id` 向调用方提供录像、关键帧与人物封面的字节，录像支持单段 Range 播放；严格区分行不存在与存储字节缺失，存储键永不外泄，文件只在媒体根目录内解析。

## Requirements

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

### Requirement: Reject invalid range

Range 不合法时系统 SHALL 返回 416 `range_not_satisfiable` 并带 `Content-Range: bytes */<size>`；不合法包括起点或终点为负、起点大于终点、起点超出文件大小、多段 Range 与无法按单段语法解析的 Range。

#### Scenario: Start beyond file size

- **WHEN** 调用方带 `Range: bytes=1000-` 请求一段 1000 字节的录像
- **THEN** 系统返回 416 `range_not_satisfiable`

#### Scenario: Reversed range

- **WHEN** 调用方带 `Range: bytes=50-10`
- **THEN** 系统返回 416 `range_not_satisfiable`

#### Scenario: Multi-range rejected

- **WHEN** 调用方带 `Range: bytes=0-1,5-6`
- **THEN** 系统返回 416 `range_not_satisfiable`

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

### Requirement: Serve person cover image

系统 SHALL 通过 `GET /person-profiles/{human_id}/cover/media` 返回人物封面图片字节，`Content-Type` 为图片格式（PNG 或 JPEG），`Cache-Control: private, max-age=300`；人物不存在返回 404 `not_found`。

#### Scenario: Cover returned

- **WHEN** 调用方请求已有封面的人物
- **THEN** 系统返回 200、封面字节与对应图片类型的 `Content-Type`

#### Scenario: Unknown person returns not_found

- **WHEN** 调用方请求未建档人物的封面
- **THEN** 系统返回 404 `not_found`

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

### Requirement: Resolve files only inside media root

存储键 SHALL 只在配置的媒体根目录内解析：解析后的路径越出根目录、指向目录或不是普通文件时按 `media_missing` 处理，不读取也不返回任何字节。媒体请求 SHALL 只读，不改变任何表与文件。

#### Scenario: Key escaping the root is treated as missing

- **WHEN** 某行的存储键经解析后越出媒体根目录
- **THEN** 系统返回 404 `media_missing`，不读取根目录外的文件

#### Scenario: No writes during media requests

- **WHEN** 调用方依次请求录像、关键帧与封面
- **THEN** 四张核心表的行数与媒体文件均不变

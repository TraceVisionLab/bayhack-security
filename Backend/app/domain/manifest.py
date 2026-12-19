from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from ..core.errors import ApiError
from .media import validate_safe_basename
from .validation import (
    ACTIONS,
    forbid_unknown_fields,
    parse_timestamp,
    require_fields,
    require_object,
    validate_id_text,
)


@dataclass(frozen=True)
class FrameSpec:
    file_name: str
    captured_at: datetime


@dataclass(frozen=True)
class ActionDetailSpec:
    shelf_id: str
    levels: int
    images: list[FrameSpec]


@dataclass(frozen=True)
class ManifestSpec:
    recording_started_at: datetime
    recording_ended_at: datetime
    recording_file_name: str
    human_id: str | None
    action: str
    camera_id: str
    event_started_at: datetime
    event_ended_at: datetime
    action_detail: ActionDetailSpec | None


def _invalid_time_range(message: str) -> ApiError:
    return ApiError(422, "invalid_time_range", message)


def parse_manifest(raw: object) -> ManifestSpec:
    root = require_object(raw, "manifest")
    forbid_unknown_fields(root, {"recording", "event", "action_detail"}, "")
    require_fields(root, ["recording", "event"], "")

    recording = require_object(root.get("recording"), "recording")
    forbid_unknown_fields(
        recording, {"started_at", "ended_at", "file_name"}, "recording"
    )
    require_fields(recording, ["started_at", "ended_at", "file_name"], "recording")
    rec_started = parse_timestamp(recording["started_at"], "recording.started_at")
    rec_ended = parse_timestamp(recording["ended_at"], "recording.ended_at")
    rec_file = validate_safe_basename(recording["file_name"], "recording.file_name")
    if rec_ended <= rec_started:
        raise _invalid_time_range("recording.ended_at must be after recording.started_at")

    event = require_object(root.get("event"), "event")
    forbid_unknown_fields(
        event,
        {"human_id", "action", "camera_id", "started_at", "ended_at"},
        "event",
    )
    require_fields(
        event,
        ["human_id", "action", "camera_id", "started_at", "ended_at"],
        "event",
    )
    human_raw = event["human_id"]
    human_id = None if human_raw is None else validate_id_text(human_raw, "event.human_id")
    action = event["action"]
    if action not in ACTIONS:
        raise ApiError(
            422,
            "validation_error",
            "event.action must be one of in, out, interaction",
            details=[{"field": "event.action", "reason": "invalid_action"}],
        )
    camera_id = validate_id_text(event["camera_id"], "event.camera_id")
    evt_started = parse_timestamp(event["started_at"], "event.started_at")
    evt_ended = parse_timestamp(event["ended_at"], "event.ended_at")
    if evt_ended < evt_started:
        raise _invalid_time_range("event.ended_at must not be before event.started_at")
    if evt_started < rec_started or evt_ended > rec_ended:
        raise _invalid_time_range("event time range must be within the recording window")

    detail_raw = root.get("action_detail")
    if action != "interaction":
        if detail_raw is not None:
            raise ApiError(
                422,
                "unexpected_field_for_action",
                "action_detail is only allowed for interaction",
                details=[{"field": "action_detail", "reason": "unexpected_field"}],
            )
        return ManifestSpec(
            rec_started, rec_ended, rec_file, human_id, action, camera_id,
            evt_started, evt_ended, None,
        )

    if detail_raw is None:
        raise ApiError(
            422,
            "action_detail_image_count_invalid",
            "interaction requires action_detail",
            details=[{"field": "action_detail", "reason": "required"}],
        )
    detail = require_object(detail_raw, "action_detail")
    forbid_unknown_fields(
        detail, {"shelf_id", "levels", "images"}, "action_detail"
    )
    require_fields(detail, ["shelf_id", "levels", "images"], "action_detail")
    shelf_id = validate_id_text(detail["shelf_id"], "action_detail.shelf_id")
    levels = detail["levels"]
    if isinstance(levels, bool) or not isinstance(levels, int) or not (1 <= levels <= 20):
        raise ApiError(
            422,
            "validation_error",
            "action_detail.levels must be an integer between 1 and 20",
            details=[{"field": "action_detail.levels", "reason": "out_of_range"}],
        )
    images_raw = detail["images"]
    if not isinstance(images_raw, list) or len(images_raw) != 5:
        raise ApiError(
            422,
            "action_detail_image_count_invalid",
            "action_detail.images must contain exactly 5 items",
            details=[{"field": "action_detail.images", "reason": "count_not_5"}],
        )
    images: list[FrameSpec] = []
    for index, item in enumerate(images_raw):
        prefix = f"action_detail.images[{index}]"
        obj = require_object(item, prefix)
        forbid_unknown_fields(obj, {"file_name", "captured_at"}, prefix)
        require_fields(obj, ["file_name", "captured_at"], prefix)
        file_name = validate_safe_basename(obj["file_name"], f"{prefix}.file_name")
        captured_at = parse_timestamp(obj["captured_at"], f"{prefix}.captured_at")
        if captured_at < rec_started or captured_at > rec_ended:
            raise _invalid_time_range(
                "frame captured_at must be within the recording window"
            )
        images.append(FrameSpec(file_name=file_name, captured_at=captured_at))
    for prev, cur in zip(images, images[1:]):
        if cur.captured_at <= prev.captured_at:
            raise ApiError(
                422,
                "frame_order_invalid",
                "frame captured_at values must be strictly increasing",
                details=[
                    {"field": "action_detail.images", "reason": "not_strictly_increasing"}
                ],
            )
    return ManifestSpec(
        rec_started,
        rec_ended,
        rec_file,
        human_id,
        action,
        camera_id,
        evt_started,
        evt_ended,
        ActionDetailSpec(shelf_id=shelf_id, levels=levels, images=images),
    )

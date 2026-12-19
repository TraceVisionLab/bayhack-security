from __future__ import annotations

import re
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
    timestamp_file_stem,
    validate_id_text,
    validate_shelf_id,
)

VIDEO_FILE_RE = re.compile(r"^(\d{8}T\d{9}Z)_(\d{8}T\d{9}Z)\.mp4$")
IMAGE_FILE_RE = re.compile(r"^(\d{8}T\d{9}Z)\.(jpg|png)$")
REVIEW_REASONS = {
    "level_unknown",
    "shelf_unknown",
    "interaction_uncertain",
    "insufficient_frames",
}


@dataclass(frozen=True)
class FrameSpec:
    file_name: str
    captured_at: datetime


@dataclass(frozen=True)
class ActionDetailSpec:
    shelf_id: int | None
    levels: int
    review_reasons: list[str]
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


def _filename_time_mismatch(field: str) -> ApiError:
    return ApiError(
        422,
        "validation_error",
        f"{field} does not match the declared timestamp",
        details=[{"field": field, "reason": "filename_time_mismatch"}],
    )


def _check_video_file_name(file_name: str, started: datetime, ended: datetime, field: str) -> None:
    match = VIDEO_FILE_RE.match(file_name)
    if (
        match is None
        or match.group(1) != timestamp_file_stem(started)
        or match.group(2) != timestamp_file_stem(ended)
    ):
        raise _filename_time_mismatch(field)


def _check_image_file_name(file_name: str, captured_at: datetime, field: str) -> None:
    match = IMAGE_FILE_RE.match(file_name)
    if match is None or match.group(1) != timestamp_file_stem(captured_at):
        raise _filename_time_mismatch(field)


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
    _check_video_file_name(rec_file, rec_started, rec_ended, "recording.file_name")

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
        detail, {"shelf_id", "levels", "review_reasons", "images"}, "action_detail"
    )
    require_fields(
        detail, ["shelf_id", "levels", "review_reasons", "images"], "action_detail"
    )
    shelf_raw = detail["shelf_id"]
    shelf_id = (
        None
        if shelf_raw is None
        else validate_shelf_id(shelf_raw, "action_detail.shelf_id")
    )
    levels = detail["levels"]
    if (
        isinstance(levels, bool)
        or not isinstance(levels, int)
        or not (levels == -1 or 1 <= levels <= 20)
    ):
        raise ApiError(
            422,
            "validation_error",
            "action_detail.levels must be -1 or an integer between 1 and 20",
            details=[{"field": "action_detail.levels", "reason": "out_of_range"}],
        )
    reasons_raw = detail["review_reasons"]
    if not isinstance(reasons_raw, list):
        raise ApiError(
            422,
            "validation_error",
            "action_detail.review_reasons must be an array",
            details=[{"field": "action_detail.review_reasons", "reason": "invalid_type"}],
        )
    review_reasons: list[str] = []
    for reason in reasons_raw:
        if not isinstance(reason, str) or reason not in REVIEW_REASONS:
            raise ApiError(
                422,
                "validation_error",
                f"unknown review reason: {reason!r}",
                details=[
                    {"field": "action_detail.review_reasons", "reason": "invalid_review_reason"}
                ],
            )
        if reason in review_reasons:
            raise ApiError(
                422,
                "validation_error",
                f"duplicate review reason: {reason}",
                details=[
                    {"field": "action_detail.review_reasons", "reason": "duplicate_review_reason"}
                ],
            )
        review_reasons.append(reason)

    images_raw = detail["images"]
    if not isinstance(images_raw, list) or len(images_raw) > 5:
        raise ApiError(
            422,
            "action_detail_image_count_invalid",
            "action_detail.images must contain between 0 and 5 items",
            details=[{"field": "action_detail.images", "reason": "count_out_of_range"}],
        )
    images: list[FrameSpec] = []
    for index, item in enumerate(images_raw):
        prefix = f"action_detail.images[{index}]"
        obj = require_object(item, prefix)
        forbid_unknown_fields(obj, {"file_name", "captured_at"}, prefix)
        require_fields(obj, ["file_name", "captured_at"], prefix)
        file_name = validate_safe_basename(obj["file_name"], f"{prefix}.file_name")
        captured_at = parse_timestamp(obj["captured_at"], f"{prefix}.captured_at")
        _check_image_file_name(file_name, captured_at, f"{prefix}.file_name")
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

    reason_set = set(review_reasons)

    def _inconsistent(message: str, field: str) -> ApiError:
        return ApiError(
            422,
            "validation_error",
            message,
            details=[{"field": field, "reason": "inconsistent_review_reasons"}],
        )

    if shelf_id is None and "shelf_unknown" not in reason_set:
        raise _inconsistent(
            "shelf_id null requires shelf_unknown in review_reasons",
            "action_detail.review_reasons",
        )
    if shelf_id is None and levels != -1:
        raise _inconsistent(
            "shelf_id null requires levels -1", "action_detail.levels"
        )
    if levels == -1 and "level_unknown" not in reason_set:
        raise _inconsistent(
            "levels -1 requires level_unknown in review_reasons",
            "action_detail.review_reasons",
        )
    if len(images) < 5 and "insufficient_frames" not in reason_set:
        raise _inconsistent(
            "fewer than 5 images requires insufficient_frames in review_reasons",
            "action_detail.review_reasons",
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
        ActionDetailSpec(
            shelf_id=shelf_id,
            levels=levels,
            review_reasons=review_reasons,
            images=images,
        ),
    )

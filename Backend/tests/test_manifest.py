import copy

import pytest

from app.core.errors import ApiError
from app.domain.manifest import parse_manifest


def _base_interaction():
    return {
        "recording": {
            "started_at": "2026-12-18T09:05:00.000Z",
            "ended_at": "2026-12-18T09:15:00.000Z",
            "file_name": "source.mp4",
        },
        "event": {
            "human_id": "person-a-001",
            "action": "interaction",
            "camera_id": "door-cam-1",
            "started_at": "2026-12-18T09:10:00.000Z",
            "ended_at": "2026-12-18T09:12:00.000Z",
        },
        "action_detail": {
            "shelf_id": "E3",
            "levels": 3,
            "images": [
                {"file_name": f"f{i}.jpg", "captured_at": f"2026-12-18T09:10:0{i}.000Z"}
                for i in range(5)
            ],
        },
    }


def test_parse_interaction_manifest_ok():
    spec = parse_manifest(_base_interaction())
    assert spec.action == "interaction"
    assert spec.action_detail is not None
    assert spec.action_detail.levels == 3
    assert len(spec.action_detail.images) == 5


def test_parse_in_without_detail_ok():
    raw = _base_interaction()
    raw["event"]["action"] = "in"
    del raw["action_detail"]
    spec = parse_manifest(raw)
    assert spec.action_detail is None


def test_in_with_detail_rejected():
    raw = _base_interaction()
    raw["event"]["action"] = "in"
    with pytest.raises(ApiError) as exc:
        parse_manifest(raw)
    assert exc.value.code == "unexpected_field_for_action"


def test_interaction_missing_detail_rejected():
    raw = _base_interaction()
    del raw["action_detail"]
    with pytest.raises(ApiError) as exc:
        parse_manifest(raw)
    assert exc.value.code == "action_detail_image_count_invalid"


def test_interaction_wrong_image_count_rejected():
    raw = _base_interaction()
    raw["action_detail"]["images"] = raw["action_detail"]["images"][:4]
    with pytest.raises(ApiError) as exc:
        parse_manifest(raw)
    assert exc.value.code == "action_detail_image_count_invalid"


def test_frame_order_rejected():
    raw = _base_interaction()
    raw["action_detail"]["images"][2]["captured_at"] = "2026-12-18T09:10:01.000Z"
    with pytest.raises(ApiError) as exc:
        parse_manifest(raw)
    assert exc.value.code == "frame_order_invalid"


def test_event_outside_recording_window_rejected():
    raw = _base_interaction()
    raw["event"]["ended_at"] = "2026-12-18T09:16:00.000Z"
    with pytest.raises(ApiError) as exc:
        parse_manifest(raw)
    assert exc.value.code == "invalid_time_range"


def test_unenrolled_shape_null_human_allowed():
    raw = _base_interaction()
    raw["event"]["human_id"] = None
    spec = parse_manifest(raw)
    assert spec.human_id is None


def test_unknown_fields_rejected():
    raw = copy.deepcopy(_base_interaction())
    raw["event"]["extra"] = 1
    with pytest.raises(ApiError) as exc:
        parse_manifest(raw)
    assert exc.value.code == "validation_error"

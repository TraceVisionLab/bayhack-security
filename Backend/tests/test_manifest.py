import copy

import pytest

from app.core.errors import ApiError
from app.domain.manifest import parse_manifest

REC_FILE = "20261218T090500000Z_20261218T091500000Z.mp4"


def _frame(index):
    return {
        "file_name": f"20261218T09100{index}000Z.jpg",
        "captured_at": f"2026-12-18T09:10:0{index}.000Z",
    }


def _base_interaction(frames=5, reasons=None, shelf_id=3, levels=3):
    if reasons is None:
        reasons = [] if frames == 5 else ["insufficient_frames"]
    return {
        "recording": {
            "started_at": "2026-12-18T09:05:00.000Z",
            "ended_at": "2026-12-18T09:15:00.000Z",
            "file_name": REC_FILE,
        },
        "event": {
            "human_id": "person-a-001",
            "action": "interaction",
            "camera_id": "door-cam-1",
            "started_at": "2026-12-18T09:10:00.000Z",
            "ended_at": "2026-12-18T09:12:00.000Z",
        },
        "action_detail": {
            "shelf_id": shelf_id,
            "levels": levels,
            "review_reasons": reasons,
            "images": [_frame(i) for i in range(frames)],
        },
    }


def test_parse_interaction_manifest_ok():
    spec = parse_manifest(_base_interaction())
    assert spec.action == "interaction"
    assert spec.action_detail is not None
    assert spec.action_detail.levels == 3
    assert spec.action_detail.shelf_id == 3
    assert spec.action_detail.review_reasons == []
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


def test_two_frames_ok_with_reason_without_reason_rejected():
    spec = parse_manifest(_base_interaction(frames=2))
    assert len(spec.action_detail.images) == 2
    raw = _base_interaction(frames=2, reasons=[])
    with pytest.raises(ApiError) as exc:
        parse_manifest(raw)
    assert exc.value.code == "validation_error"


def test_zero_frames_unknown_shelf_ok():
    raw = _base_interaction(
        frames=0, shelf_id=None, levels=-1,
        reasons=["shelf_unknown", "level_unknown", "insufficient_frames"],
    )
    spec = parse_manifest(raw)
    assert spec.action_detail.shelf_id is None
    assert spec.action_detail.levels == -1
    assert spec.action_detail.images == []


def test_shelf_unknown_requires_reason_and_level_unknown():
    raw = _base_interaction(frames=5, shelf_id=None, levels=-1, reasons=["level_unknown"])
    with pytest.raises(ApiError) as exc:
        parse_manifest(raw)
    assert exc.value.code == "validation_error"
    raw = _base_interaction(frames=5, shelf_id=None, levels=3, reasons=["shelf_unknown"])
    with pytest.raises(ApiError) as exc:
        parse_manifest(raw)
    assert exc.value.code == "validation_error"


def test_level_unknown_requires_reason():
    raw = _base_interaction(frames=5, levels=-1, reasons=[])
    with pytest.raises(ApiError) as exc:
        parse_manifest(raw)
    assert exc.value.code == "validation_error"
    spec = parse_manifest(_base_interaction(frames=5, levels=-1, reasons=["level_unknown"]))
    assert spec.action_detail.levels == -1


def test_levels_domain():
    for bad in (0, 21, True, "3", None):
        raw = _base_interaction(frames=5)
        raw["action_detail"]["levels"] = bad
        with pytest.raises(ApiError) as exc:
            parse_manifest(raw)
        assert exc.value.status_code == 422, bad


def test_review_reasons_domain():
    raw = _base_interaction(frames=5, reasons=["bogus"])
    with pytest.raises(ApiError):
        parse_manifest(raw)
    raw = _base_interaction(frames=5, reasons=["interaction_uncertain", "interaction_uncertain"])
    with pytest.raises(ApiError):
        parse_manifest(raw)
    raw = _base_interaction(frames=5)
    del raw["action_detail"]["review_reasons"]
    with pytest.raises(ApiError):
        parse_manifest(raw)
    spec = parse_manifest(_base_interaction(frames=5, reasons=["interaction_uncertain"]))
    assert spec.action_detail.review_reasons == ["interaction_uncertain"]


def test_six_frames_rejected():
    raw = _base_interaction(frames=5)
    raw["action_detail"]["images"].append(_frame(5))
    raw["action_detail"]["images"][5]["captured_at"] = "2026-12-18T09:10:05.000Z"
    raw["action_detail"]["images"][5]["file_name"] = "20261218T091005000Z.jpg"
    with pytest.raises(ApiError) as exc:
        parse_manifest(raw)
    assert exc.value.code == "action_detail_image_count_invalid"


def test_video_filename_time_must_match():
    raw = _base_interaction()
    raw["recording"]["file_name"] = "20261218T090500000Z_20261218T091600000Z.mp4"
    with pytest.raises(ApiError) as exc:
        parse_manifest(raw)
    assert exc.value.details[0]["reason"] == "filename_time_mismatch"
    raw = _base_interaction()
    raw["recording"]["file_name"] = "source.mp4"
    with pytest.raises(ApiError):
        parse_manifest(raw)


def test_image_filename_time_must_match():
    raw = _base_interaction()
    raw["action_detail"]["images"][0]["file_name"] = "20261218T091001000Z.jpg"
    with pytest.raises(ApiError) as exc:
        parse_manifest(raw)
    assert exc.value.details[0]["reason"] == "filename_time_mismatch"
    raw = _base_interaction()
    raw["action_detail"]["images"][0]["file_name"] = "20261218T091000000Z.gif"
    with pytest.raises(ApiError):
        parse_manifest(raw)


def test_frame_order_rejected():
    raw = _base_interaction()
    raw["action_detail"]["images"][2] = {
        "file_name": "20261218T091001000Z.jpg",
        "captured_at": "2026-12-18T09:10:01.000Z",
    }
    with pytest.raises(ApiError) as exc:
        parse_manifest(raw)
    assert exc.value.code == "frame_order_invalid"


def test_frame_before_event_window_allowed():
    raw = _base_interaction(frames=1)
    raw["action_detail"]["images"][0] = {
        "file_name": "20261218T090600000Z.jpg",
        "captured_at": "2026-12-18T09:06:00.000Z",
    }
    spec = parse_manifest(raw)
    assert len(spec.action_detail.images) == 1


def test_frame_outside_recording_window_rejected():
    raw = _base_interaction(frames=1)
    raw["action_detail"]["images"][0] = {
        "file_name": "20261218T090400000Z.jpg",
        "captured_at": "2026-12-18T09:04:00.000Z",
    }
    with pytest.raises(ApiError) as exc:
        parse_manifest(raw)
    assert exc.value.code == "invalid_time_range"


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


@pytest.mark.parametrize("bad", ["3", "E3", True, 1.0, 0, -1, 2147483648])
def test_bad_shelf_id(bad):
    with pytest.raises(ApiError) as error:
        parse_manifest(_base_interaction(shelf_id=bad))
    assert error.value.details[0]["field"] == "action_detail.shelf_id"

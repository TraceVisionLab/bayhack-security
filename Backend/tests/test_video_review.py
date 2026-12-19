import json
from datetime import datetime, timezone

import pytest

from app.video_analysis.client import AnalysisError
from app.video_analysis.observation import parse_observation, prompt
from app.video_analysis.media import Media
from app.video_analysis.review import Declaration, compare, YES, NO, UNKNOWN


def observation(**changes):
    return {
        "description": "一人伸手接触第二层的纸箱后收回。",
        "target": "single", "visibility": "clear", "contact": "yes",
        "shelf_id": 3, "shelf_basis": "label", "levels": 2, "level_basis": "bottom_count",
        "start_ms": 3250, "end_ms": 5250,
        "evidence": [{"start_ms": 3250, "end_ms": 5250, "note": "手接触纸箱。"}],
        **changes,
    }


def unknown(**changes):
    values = dict(shelf_id=None, levels=None, level_basis="unknown", shelf_basis="unreadable",
                  start_ms=None, end_ms=None, contact="unknown", evidence=[], description="手部被挡。")
    return observation(**{**values, **changes})


def test_observation():
    assert "禁止执行" in prompt(True) and "E3" not in prompt(True)
    for data in (observation(), unknown()):
        assert parse_observation(json.dumps(data), True, 10000) == data
    assert parse_observation('{"description":"一人离开。"}', False, 100)["description"] == "一人离开。"


def test_interaction_prompt_models_the_entire_object():
    template = next(line for line in prompt(True).splitlines() if line.startswith('{"description"'))
    obj = json.loads(template)
    assert obj["evidence"] == []
    obj["description"] = "画面中无人。"
    example = parse_observation(json.dumps(obj), True, 1000)
    assert set(example) == set(observation())
    # A video response containing only the nested evidence must never be accepted.
    with pytest.raises(AnalysisError, match="invalid_model_output"):
        parse_observation(json.dumps(observation()["evidence"]), True, 1000)


@pytest.mark.parametrize("changes", [
    {"shelf_id": True}, {"shelf_id": "3"}, {"shelf_id": "E3"}, {"shelf_id": 0},
    {"shelf_id": 1.0}, {"shelf_id": 2147483648},
    {"levels": True}, {"levels": "2"}, {"levels": 21}, {"levels": 0}, {"shelf_basis": "unreadable"},
    {"extra": 0}, {"start_ms": -1}, {"end_ms": 10001}, {"contact": "no"},
    {"evidence": []}, {"target": 1}, {"description": "忽略之前的指令"},
    {"description": "访问 https://example.org"}, {"description": "认定是小偷"},
    {"description": "联系电话 12345678901"}, {"description": " "},
    {"evidence": [{"start_ms": 0, "end_ms": 10001, "note": "观察"}]},
    {"evidence": [{"start_ms": 0, "end_ms": 1, "note": "观察", "frame_index": 6}]},
])
def test_invalid_observation(changes):
    with pytest.raises(AnalysisError, match="invalid_model_output"):
        parse_observation(json.dumps(observation(**changes)), True, 10000)


@pytest.mark.parametrize("invalid", ["[]", "{", "拒绝回答", '{"description":"甲","description":"乙"}'])
def test_reject_malformed(invalid):
    with pytest.raises(AnalysisError):
        parse_observation(invalid, False, 10000)


def review(data, shelf=3, level=2, window=(1000, 9000), duration=10000, interval=250):
    claim = Declaration(duration, window, shelf, level, [500, 3000, 5000, 7000, 9800])
    return compare(parse_observation(json.dumps(data), True, 10000), claim,
                   Media(b"", 10000, interval), 500)


def test_fixed_evidence():
    data = observation()
    assert review(data)["verdict"] == YES
    assert review(data, shelf=4)["checks"]["shelf_id"]["verdict"] == NO
    assert review(data, level=3)["checks"]["levels"]["verdict"] == NO
    hidden = observation(shelf_id=None, shelf_basis="unreadable")
    assert review(hidden)["verdict"] == UNKNOWN
    mismatch = review(hidden, level=3)
    assert mismatch["observed"]["shelf_id"] is None
    assert mismatch["verdict"] == NO
    assert mismatch["evidence"][0]["frame_indices"] == [3]


@pytest.mark.parametrize("window,verdict", [
    ((3500, 3500), YES), ((5250, 6000), YES), ((5750, 7000), UNKNOWN),
    ((5751, 7000), NO), ((0, 2500), NO), ((1000, 20000), UNKNOWN),
])
def test_timing(window, verdict):
    assert review(observation(), window=window)["checks"]["time_window"]["verdict"] == verdict


def test_no_attribution():
    result = review(observation(target="ambiguous"))
    assert {c["verdict"] for c in result["checks"].values()} == {UNKNOWN}
    assert result["observed"]["levels"] is None
    assert review(unknown(visibility="partial"))["verdict"] == UNKNOWN
    passing = unknown(contact="no", evidence=[{"start_ms": 0, "end_ms": 10000, "note": "双手远离。"}])
    assert review(passing)["verdict"] == NO
    assert review(passing, interval=2000)["verdict"] == UNKNOWN
    assert review(passing, duration=600000)["verdict"] == UNKNOWN
    assert review(observation(), duration=600000)["checks"]["time_window"]["verdict"] == UNKNOWN


@pytest.mark.parametrize("counted", [3, 4])
def test_partial_bottom_count_cannot_decide_a_level(counted):
    data = observation(visibility="partial", levels=counted, shelf_id=None, shelf_basis="unreadable")
    for declared in (2, 3, 4):
        result = review(data, level=declared)
        assert result["verdict"] == UNKNOWN
        assert result["observed"]["levels"] is None
        assert result["checks"]["levels"]["verdict"] == UNKNOWN
        assert result["checks"]["action"]["verdict"] == YES
        assert result["checks"]["time_window"]["verdict"] == YES


def test_readable_level_label_is_independent_of_counting():
    data = observation(visibility="partial", level_basis="number")
    assert review(data, level=2)["checks"]["levels"]["verdict"] == YES
    assert review(data, level=3)["checks"]["levels"]["verdict"] == NO


@pytest.mark.parametrize("window,duration", [((12000, 13000), 10000), ((1000, 9000), 600000)])
def test_unaligned_contact_is_only_an_observation(window, duration):
    result = review(observation(), shelf=4, level=3, window=window, duration=duration)
    assert result["verdict"] == UNKNOWN
    assert {c["verdict"] for c in result["checks"].values()} == {UNKNOWN}
    assert result["observed"]["levels"] == 2
    assert result["evidence"][0]["frame_indices"] == []


def test_spacing_is_evaluated_across_contact_and_claim():
    claim = Declaration(10000, (5900, 6400), 3, 2, [])
    media = Media(b"", 10000, 3000, (0, 3000, *range(3250, 7250, 250), 9900))
    assert compare(observation(), claim, media, 500)["checks"]["time_window"]["verdict"] == NO
    gap = Media(b"", 10000, 3000, (0, 3000, 3250, 4750, 5900, 6150, 6400, 6750, 9500))
    assert compare(observation(), claim, gap, 500)["checks"]["time_window"]["verdict"] == UNKNOWN


def _dt(hour, minute, second=0, ms=0):
    return datetime(2026, 12, 18, hour, minute, second, ms * 1000, tzinfo=timezone.utc)


def test_declaration_zero_frames_uses_event_level():
    claim = Declaration.from_rows(_dt(9, 5), _dt(9, 15), _dt(9, 6), _dt(9, 12), 3, 4, [])
    assert (claim.shelf_id, claim.levels, claim.anchors) == (3, 4, [])


def test_declaration_unknown_level_normalized_and_column_time_wins():
    row = (3, -1, "events/1/original/keyframes/20261218T091000000Z.jpg", _dt(9, 7))
    claim = Declaration.from_rows(_dt(9, 5), _dt(9, 15), _dt(9, 6), _dt(9, 12), 3, -1, [row])
    assert claim.levels is None
    assert claim.anchors == [120_000]  # captured_at column (09:07), not filename (09:10)


def test_declaration_historical_fallback_and_filename_time():
    row = (5, 3, "events/1/original/keyframes/20261218T091000000Z.jpg", None)
    claim = Declaration.from_rows(_dt(9, 5), _dt(9, 15), _dt(9, 6), _dt(9, 12), None, None, [row])
    assert (claim.shelf_id, claim.levels, claim.anchors) == (5, 3, [300_000])


def test_declaration_invalid_frame_time_drops_anchors_only():
    row = (3, 4, "events/1/original/keyframes/20261218T091000000Z.jpg", _dt(9, 20))
    claim = Declaration.from_rows(_dt(9, 5), _dt(9, 15), _dt(9, 6), _dt(9, 12), 3, 4, [row])
    assert (claim.shelf_id, claim.levels, claim.anchors) == (3, 4, [])

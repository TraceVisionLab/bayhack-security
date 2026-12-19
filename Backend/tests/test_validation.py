import math

import pytest

from app.core.errors import ApiError
from app.domain.validation import (
    extract_query_params,
    parse_action_filter,
    parse_ascii_int,
    parse_levels_filter,
    parse_limit,
    parse_pagination,
    parse_reid_probe,
    parse_threshold_overrides,
    validate_captured_times,
    validate_feature_rows,
    parse_positive_id,
    parse_time_window,
    parse_timestamp,
    timestamp_file_stem,
    validate_feature,
    validate_id_text,
)
from starlette.datastructures import QueryParams


def test_parse_timestamp_accepts_millisecond_z():
    dt = parse_timestamp("2026-12-18T09:10:00.000Z", "t")
    assert dt.tzinfo is not None
    assert dt.hour == 9


def test_parse_timestamp_rejects_offset_and_missing_z():
    for bad in ("2026-12-18T09:10:00+08:00", "2026-12-18T09:10:00", "2026-12-18 09:10:00Z"):
        with pytest.raises(ApiError) as exc:
            parse_timestamp(bad, "t")
        assert exc.value.status_code == 422


def test_validate_id_text_rules():
    assert validate_id_text("person-a-001", "human_id") == "person-a-001"
    for bad in ("", "x" * 101, "a\nb", 123):
        with pytest.raises(ApiError):
            validate_id_text(bad, "human_id")


def _basis(index=0):
    vec = [0.0] * 512
    vec[index] = 1.0
    return vec


def test_validate_feature_accepts_basis_vector():
    out = validate_feature(_basis(3))
    assert len(out) == 512
    assert out[3] == 1.0


def test_validate_feature_rejects_bad_vectors():
    bad_cases = [
        [0.0] * 511,
        [0.0] * 512,
        [float("nan")] + [0.0] * 511,
        [float("inf")] + [0.0] * 511,
        [True] + [0.0] * 511,
        ["1.0"] * 512,
        "not-a-list",
    ]
    for bad in bad_cases:
        with pytest.raises(ApiError) as exc:
            validate_feature(bad)
        assert exc.value.code == "invalid_vector"


def test_timestamp_file_stem_format():
    dt = parse_timestamp("2026-12-18T09:10:00.000Z", "t")
    assert timestamp_file_stem(dt) == "20261218T091000000Z"
    dt2 = parse_timestamp("2026-12-18T09:10:03.042Z", "t")
    assert timestamp_file_stem(dt2) == "20261218T091003042Z"


def test_feature_values_must_fit_float32():
    vec = _basis()
    vec[1] = 1e100  # overflows float32 -> inf path via OverflowError/inf check
    with pytest.raises(ApiError):
        validate_feature(vec)
    assert math.isfinite(validate_feature(_basis())[0])


def _field_of(exc):
    assert exc.value.status_code == 422
    assert exc.value.code == "validation_error"
    return exc.value.details[0]["field"]


def test_extract_query_params_unknown_and_duplicate():
    params = QueryParams("limit=2&cursor=5")
    assert extract_query_params(params, {"limit", "cursor"}) == {
        "limit": "2",
        "cursor": "5",
    }
    with pytest.raises(ApiError) as exc:
        extract_query_params(QueryParams("bogus=1"), {"limit"})
    assert _field_of(exc) == "bogus"
    with pytest.raises(ApiError) as exc:
        extract_query_params(QueryParams("limit=1&limit=2"), {"limit"})
    assert _field_of(exc) == "limit"


def test_parse_ascii_int_rules():
    assert parse_ascii_int("0", "cursor") == 0
    assert parse_ascii_int("007", "cursor") == 7
    assert parse_ascii_int(str(2**63 - 1), "cursor") == 2**63 - 1
    for bad in ("", "-1", "+1", " 1", "1 ", "1.0", "١٢٣", "１２", "abc", str(2**63)):
        with pytest.raises(ApiError) as exc:
            parse_ascii_int(bad, "cursor")
        assert _field_of(exc) == "cursor"
    with pytest.raises(ApiError):
        parse_positive_id("0", "event_id")


def test_parse_pagination_and_limit_bounds():
    assert parse_pagination({}) == (None, 20)
    assert parse_pagination({"cursor": "0", "limit": "1"}) == (0, 1)
    assert parse_limit({"limit": "100"}) == 100
    for query in ({"limit": "0"}, {"limit": "101"}, {"cursor": "-1"}, {"cursor": "x"}):
        with pytest.raises(ApiError) as exc:
            parse_pagination(query)
        assert exc.value.status_code == 422


def test_parse_action_and_levels_filters():
    assert parse_action_filter({}) is None
    assert parse_action_filter({"action": "interaction"}) == "interaction"
    with pytest.raises(ApiError) as exc:
        parse_action_filter({"action": "enter"})
    assert _field_of(exc) == "action"
    assert parse_levels_filter({"levels": "20"}) == 20
    assert parse_levels_filter({"levels": "-1"}) == -1
    for bad in ("0", "21", "-2", "x"):
        with pytest.raises(ApiError) as exc:
            parse_levels_filter({"levels": bad})
        assert _field_of(exc) == "levels"


def test_parse_time_window_rules():
    assert parse_time_window({}) == (None, None)
    start, end = parse_time_window(
        {"time_from": "2026-12-18T00:00:00Z", "time_to": "2026-12-19T00:00:00Z"}
    )
    assert start is not None and end is not None and end > start
    with pytest.raises(ApiError) as exc:
        parse_time_window(
            {"time_from": "2026-12-19T00:00:00Z", "time_to": "2026-12-18T00:00:00Z"}
        )
    assert _field_of(exc) == "time_to"
    with pytest.raises(ApiError) as exc:
        parse_time_window({"time_from": "2026-12-18T00:00:00Z"}, require_both=True)
    assert _field_of(exc) == "time_to"
    with pytest.raises(ApiError):
        parse_time_window({"time_from": "2026-12-18"}, require_both=True)



def _vec(index=0, value=1.0):
    vec = [0.0] * 512
    vec[index] = value
    return vec


def _probe(**override):
    body = {
        "camera_id": "cam-1",
        "action": "in",
        "started_at": "2026-12-19T09:00:00.000Z",
        "ended_at": "2026-12-19T09:00:05.000Z",
        "captured_at": ["2026-12-19T09:00:01.000Z", "2026-12-19T09:00:02.000Z"],
        "features": [_vec(0, 3.0), _vec(1, 2.0)],
    }
    body.update(override)
    return body


def test_feature_rows_normalized_and_bounded():
    rows = validate_feature_rows([_vec(0, 3.0)])
    assert math.isclose(sum(v * v for v in rows[0]), 1.0, rel_tol=1e-6)
    for bad in ([], [_vec()] * 6, "x", [[0.0] * 512], [[1.0] * 511]):
        with pytest.raises(ApiError) as exc:
            validate_feature_rows(bad)
        assert exc.value.status_code == 422


def test_captured_times_rules():
    assert len(validate_captured_times(["2026-12-19T09:00:01.000Z"])) == 1
    for bad in (
        [],
        ["2026-12-19T09:00:02.000Z", "2026-12-19T09:00:01.000Z"],
        ["2026-12-19T09:00:01.000Z", "2026-12-19T09:00:01.000Z"],
        ["2026-12-19T09:00:01.000Z"] * 6,
    ):
        with pytest.raises(ApiError):
            validate_captured_times(bad)


def test_probe_happy_path_and_normalization():
    probe = parse_reid_probe(_probe())
    assert probe["action"] == "in"
    assert len(probe["features"]) == 2 and probe["peers"] == []
    assert math.isclose(max(probe["features"][0]), 1.0, rel_tol=1e-6)


def test_probe_rejections():
    cases = {
        "length_mismatch": _probe(features=[_vec()]),
        "out_of_window": _probe(captured_at=["2026-12-19T09:00:06.000Z", "2026-12-19T09:00:07.000Z"]),
        "invalid_window": _probe(ended_at="2026-12-19T09:00:00.000Z"),
        "invalid_action": _probe(action="enter"),
        "unexpected_field": _probe(peers=[]),
        "unknown_field": _probe(extra=1),
        "required": {k: v for k, v in _probe().items() if k != "camera_id"},
    }
    for code, body in cases.items():
        with pytest.raises(ApiError) as exc:
            parse_reid_probe(body)
        assert exc.value.status_code == 422, code
        assert exc.value.details[0]["reason"] == code, code


def test_probe_interaction_peers_rules():
    base = _probe(action="interaction")
    with pytest.raises(ApiError):
        parse_reid_probe(base)  # peers required
    ok = parse_reid_probe(dict(base, peers=[[_vec(2), None]]))
    assert ok["peers"][0][1] is None
    with pytest.raises(ApiError):
        parse_reid_probe(dict(base, peers=[[_vec(2)]]))  # misaligned
    with pytest.raises(ApiError):
        parse_reid_probe(dict(base, peers=[[None, None]] * 8))  # >7 tracks


DOOR_DEFAULTS = {"best_score": 0.75, "no_match_below": 0.6, "margin": 0.1, "support_score": 0.7, "min_support_frames": 3}
SHELF_DEFAULTS = {"match_score": 0.65, "margin": 0.08, "hold_score": 0.55, "min_bound_observations": 3, "min_coverage": 0.6}


def test_threshold_overrides_merge_and_reject():
    merged = parse_threshold_overrides({"best_score": 0.8}, "in", DOOR_DEFAULTS)
    assert merged["best_score"] == 0.8 and merged["margin"] == 0.1
    assert parse_threshold_overrides(None, "interaction", SHELF_DEFAULTS) == SHELF_DEFAULTS
    bad_cases = [
        ({"match_score": 0.7}, "in"),
        ({"best_score": 0.7}, "interaction"),
        ({"best_score": 1.5}, "in"),
        ({"margin": 2.5}, "in"),
        ({"min_support_frames": 0}, "in"),
        ({"min_support_frames": 6}, "in"),
        ({"min_support_frames": True}, "in"),
        ({"min_support_frames": 2.5}, "in"),
        ({"min_coverage": 1.2}, "interaction"),
        ("x", "in"),
    ]
    for value, action in bad_cases:
        defaults = DOOR_DEFAULTS if action != "interaction" else SHELF_DEFAULTS
        with pytest.raises(ApiError) as exc:
            parse_threshold_overrides(value, action, defaults)
        assert exc.value.status_code == 422, (value, action)

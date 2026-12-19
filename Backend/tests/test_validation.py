import math

import pytest

from app.errors import ApiError
from app.validation import (
    parse_timestamp,
    timestamp_file_stem,
    validate_feature,
    validate_id_text,
    validate_threshold,
)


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


def test_validate_threshold_bounds():
    assert validate_threshold(-1) == -1.0
    assert validate_threshold(1) == 1.0
    assert validate_threshold(0.85) == 0.85
    for bad in (-1.0001, 1.5, float("nan"), "0.8", True):
        with pytest.raises(ApiError) as exc:
            validate_threshold(bad)
        assert exc.value.status_code == 422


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

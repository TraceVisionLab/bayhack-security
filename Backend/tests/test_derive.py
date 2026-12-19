from datetime import datetime, timedelta, timezone

import pytest

from app.domain.derive import (
    availability,
    content_type_for_key,
    cover_url,
    duration_ms,
    frame_media_url,
    offset_seconds,
    parse_captured_at,
    parse_range,
    recording_media_url,
)
from app.core.errors import ApiError


def _dt(hour=9, minute=5, second=0, ms=0):
    return datetime(2026, 12, 18, hour, minute, second, ms * 1000, tzinfo=timezone.utc)


def test_duration_ms_null_propagation_and_value():
    assert duration_ms(None, _dt()) is None
    assert duration_ms(_dt(), None) is None
    assert duration_ms(None, None) is None
    assert duration_ms(_dt(9, 10), _dt(9, 12)) == 120000
    assert duration_ms(_dt(), _dt() + timedelta(milliseconds=1500)) == 1500


def test_offset_seconds_null_propagation_and_value():
    assert offset_seconds(None, _dt()) is None
    assert offset_seconds(_dt(), None) is None
    assert offset_seconds(_dt(9, 10), _dt(9, 5)) == 300
    assert offset_seconds(_dt(9, 5, 1, 500), _dt(9, 5)) == 1.5


def test_parse_captured_at_valid_and_invalid():
    assert parse_captured_at("action-details/21/20261218T091000000Z.jpg") == _dt(9, 10)
    parsed = parse_captured_at("a/b/20261218T091003042Z.png")
    assert parsed is not None and parsed.microsecond == 42000
    for bad in (None, "", "action-details/21/x.jpg", "20261340T091000000Z.jpg", "20261218T091000Z.jpg", 123):
        assert parse_captured_at(bad) is None


def test_availability_and_url_builders():
    assert availability("x/y.jpg") is True
    assert availability("") is False
    assert availability(None) is False
    assert recording_media_url(11, "recordings/1/source.mp4") == "/api/v1/recordings/11/media"
    assert recording_media_url(11, "") is None
    assert recording_media_url(11, None) is None
    assert (
        frame_media_url(21, 31, "action-details/21/x.jpg")
        == "/api/v1/events/21/action-details/31/media"
    )
    assert frame_media_url(21, 31, None) is None
    assert (
        cover_url("person/a b", "person-covers/x.jpg")
        == "/api/v1/person-profiles/person%2Fa%20b/cover/media"
    )
    assert cover_url("person-a", None) is None


def test_content_type_mapping():
    assert content_type_for_key("a/b.mp4") == "video/mp4"
    assert content_type_for_key("a/b.MKV") == "video/x-matroska"
    assert content_type_for_key("a/b.jpg") == "image/jpeg"
    assert content_type_for_key("a/b.bin") == "application/octet-stream"
    assert content_type_for_key("noext") == "application/octet-stream"


def test_parse_range_full_and_valid():
    assert parse_range(None, 1000) is None
    assert parse_range("bytes=0-99", 1000) == (0, 99)
    assert parse_range("bytes=900-", 1000) == (900, 999)
    assert parse_range("bytes=0-", 1000) == (0, 999)
    assert parse_range("bytes=0-9999", 1000) == (0, 999)
    assert parse_range("bytes=999-999", 1000) == (999, 999)


@pytest.mark.parametrize(
    "header",
    [
        "bytes=1000-",
        "bytes=1000-1001",
        "bytes=50-10",
        "bytes=0-1,5-6",
        "bytes=-100",
        "bytes=-1-5",
        "bytes=abc-def",
        "items=0-1",
        "bytes=0-1,",
        "",
    ],
)
def test_parse_range_rejects_invalid(header):
    with pytest.raises(ApiError) as exc:
        parse_range(header, 1000)
    assert exc.value.status_code == 416
    assert exc.value.code == "range_not_satisfiable"
    assert exc.value.headers.get("Content-Range") == "bytes */1000"


def test_parse_range_empty_file():
    with pytest.raises(ApiError) as exc:
        parse_range("bytes=0-", 0)
    assert exc.value.headers.get("Content-Range") == "bytes */0"

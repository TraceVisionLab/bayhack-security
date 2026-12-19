from __future__ import annotations

import re
from datetime import datetime, timezone
from urllib.parse import quote

from ..core.errors import ApiError

_CAPTURED_RE = re.compile(r"^(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})(\d{3})Z$")
_RANGE_RE = re.compile(r"^bytes=([0-9]+)-([0-9]*)$")

CONTENT_TYPES = {
    "mp4": "video/mp4",
    "mkv": "video/x-matroska",
    "webm": "video/webm",
    "ts": "video/mp2t",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
}


def _total_microseconds(delta) -> int:
    return (delta.days * 86400 + delta.seconds) * 1_000_000 + delta.microseconds


def duration_ms(started_at: datetime | None, ended_at: datetime | None) -> int | None:
    if started_at is None or ended_at is None:
        return None
    return _total_microseconds(ended_at - started_at) // 1000


def offset_seconds(
    later: datetime | None, earlier: datetime | None
) -> int | float | None:
    if later is None or earlier is None:
        return None
    ms = _total_microseconds(later - earlier) // 1000
    if ms % 1000 == 0:
        return ms // 1000
    return ms / 1000


def parse_captured_at(image_path: object) -> datetime | None:
    if not isinstance(image_path, str) or not image_path:
        return None
    segment = image_path.rsplit("/", 1)[-1]
    stamp = segment.split(".", 1)[0]
    match = _CAPTURED_RE.match(stamp)
    if not match:
        return None
    year, month, day, hour, minute, second, ms = (int(p) for p in match.groups())
    try:
        return datetime(
            year, month, day, hour, minute, second, ms * 1000, tzinfo=timezone.utc
        )
    except ValueError:
        return None


def availability(key: object) -> bool:
    return isinstance(key, str) and key != ""


def content_type_for_key(key: object) -> str:
    if not isinstance(key, str):
        return "application/octet-stream"
    segment = key.rsplit("/", 1)[-1]
    if "." not in segment:
        return "application/octet-stream"
    ext = segment.rsplit(".", 1)[-1].lower()
    return CONTENT_TYPES.get(ext, "application/octet-stream")


def recording_media_url(
    recording_id: int, file_path: object, variant: str | None = None
) -> str | None:
    if not availability(file_path):
        return None
    url = f"/api/v1/recordings/{recording_id}/media"
    if variant == "annotated":
        url += "?variant=annotated"
    return url


def frame_media_url(
    event_id: int,
    action_detail_id: int,
    image_path: object,
    variant: str | None = None,
) -> str | None:
    if not availability(image_path):
        return None
    url = f"/api/v1/events/{event_id}/action-details/{action_detail_id}/media"
    if variant == "annotated":
        url += "?variant=annotated"
    return url


def cover_url(human_id: str, cover_path: object) -> str | None:
    if not availability(cover_path):
        return None
    return f"/api/v1/person-profiles/{quote(human_id, safe='')}/cover/media"


def _range_error(size: int) -> ApiError:
    return ApiError(
        416,
        "range_not_satisfiable",
        "range is not satisfiable",
        headers={"Content-Range": f"bytes */{size}"},
    )


def parse_range(header: str | None, size: int) -> tuple[int, int] | None:
    """Parse a single-segment Range header.

    Returns None when no Range header is present (full response), otherwise
    the inclusive (start, end) byte range clamped to the file size.
    Invalid ranges raise 416 with a ``Content-Range: bytes */<size>`` header.
    """
    if header is None:
        return None
    text = header.strip()
    match = _RANGE_RE.match(text)
    if not match:
        raise _range_error(size)
    start = int(match.group(1))
    end_text = match.group(2)
    if start >= size:
        raise _range_error(size)
    end = size - 1 if end_text == "" else int(end_text)
    if end < start:
        raise _range_error(size)
    if end > size - 1:
        end = size - 1
    return start, end

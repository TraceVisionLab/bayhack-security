"""UTC timestamps for the wire: ISO-8601 with Z, max 3 fractional digits,
and compact file stems YYYYMMDDTHHmmssfffZ. All comparisons in the pipeline
use these strings only at the edges; internally floats (ms) and aware
datetimes are used."""
from datetime import datetime, timezone


def now_utc():
    return datetime.now(timezone.utc)


def fmt_ts(dt):
    dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def file_stem(dt):
    dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y%m%dT%H%M%S") + f"{dt.microsecond // 1000:03d}Z"


def video_name(start_dt, end_dt):
    return f"{file_stem(start_dt)}_{file_stem(end_dt)}.mp4"


def image_name(dt, ext="jpg"):
    return f"{file_stem(dt)}.{ext}"

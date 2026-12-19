from __future__ import annotations

import math
import re
import struct
from datetime import datetime, timezone

from .errors import ApiError

FEATURE_DIMENSIONS = 512
ACTIONS = ("in", "out", "interaction")

_TIMESTAMP_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,3})?Z$"
)


def _validation(message: str, field: str, reason: str) -> ApiError:
    return ApiError(
        422,
        "validation_error",
        message,
        details=[{"field": field, "reason": reason}],
    )


def _invalid_vector(message: str, field: str = "feature") -> ApiError:
    return ApiError(
        422,
        "invalid_vector",
        message,
        details=[{"field": field, "reason": "invalid_vector"}],
    )


def parse_timestamp(value: object, field: str) -> datetime:
    if not isinstance(value, str) or not _TIMESTAMP_RE.match(value):
        raise _validation(
            f"{field} must be ISO 8601 UTC ending with Z (max millisecond precision)",
            field,
            "invalid_timestamp",
        )
    text = value[:-1]  # strip Z
    fmt = "%Y-%m-%dT%H:%M:%S.%f" if "." in text else "%Y-%m-%dT%H:%M:%S"
    try:
        parsed = datetime.strptime(text, fmt)
    except ValueError:
        raise _validation(
            f"{field} must be a valid date/time", field, "invalid_timestamp"
        ) from None
    return parsed.replace(tzinfo=timezone.utc)


def format_timestamp(value: datetime) -> str:
    utc = value.astimezone(timezone.utc)
    return utc.strftime("%Y-%m-%dT%H:%M:%S.") + f"{utc.microsecond // 1000:03d}Z"


def timestamp_file_stem(value: datetime) -> str:
    utc = value.astimezone(timezone.utc)
    return utc.strftime("%Y%m%dT%H%M%S") + f"{utc.microsecond // 1000:03d}Z"


def validate_id_text(value: object, field: str) -> str:
    if not isinstance(value, str) or not (1 <= len(value) <= 100):
        raise _validation(
            f"{field} must be a string of 1-100 characters", field, "invalid_id"
        )
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise _validation(f"{field} must not contain control characters", field, "invalid_id")
    return value


def validate_feature(value: object, field: str = "feature") -> list[float]:
    if not isinstance(value, list):
        raise _invalid_vector(f"{field} must be an array", field)
    if len(value) != FEATURE_DIMENSIONS:
        raise _invalid_vector(
            f"{field} must contain exactly {FEATURE_DIMENSIONS} numbers", field
        )
    rounded: list[float] = []
    for item in value:
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            raise _invalid_vector(f"{field} values must be numbers", field)
        number = float(item)
        if not math.isfinite(number):
            raise _invalid_vector(f"{field} values must be finite", field)
        try:
            as_float32 = struct.unpack("<f", struct.pack("<f", number))[0]
        except (OverflowError, struct.error):
            raise _invalid_vector(f"{field} values must be finite", field) from None
        if not math.isfinite(as_float32):
            raise _invalid_vector(f"{field} values must be finite", field)
        rounded.append(as_float32)
    if all(item == 0.0 for item in rounded):
        raise _invalid_vector(f"{field} must not be all zeros", field)
    return rounded


def feature_to_pgvector(values: list[float]) -> str:
    return "[" + ",".join(repr(v) for v in values) + "]"


def validate_threshold(value: object, field: str = "similarity_threshold") -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _validation(f"{field} must be a number", field, "invalid_type")
    threshold = float(value)
    if not math.isfinite(threshold) or threshold < -1 or threshold > 1:
        raise _validation(f"{field} must be between -1 and 1", field, "out_of_range")
    return threshold


def require_object(value: object, field: str) -> dict:
    if not isinstance(value, dict):
        raise _validation(f"{field} must be an object", field, "invalid_type")
    return value


def forbid_unknown_fields(obj: dict, allowed: set[str], prefix: str) -> None:
    unknown = sorted(set(obj.keys()) - allowed)
    if unknown:
        field = f"{prefix}.{unknown[0]}" if prefix else unknown[0]
        raise _validation(f"unknown field: {field}", field, "unknown_field")


def require_fields(obj: dict, required: list[str], prefix: str) -> None:
    for name in required:
        if name not in obj:
            field = f"{prefix}.{name}" if prefix else name
            raise _validation(f"missing required field: {field}", field, "required")

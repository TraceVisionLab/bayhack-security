from __future__ import annotations

import math
import re
import struct
from datetime import datetime, timezone

from ..core.errors import ApiError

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


# --- Query/path parameter helpers for the frontend read APIs ---
INT64_MAX = 9223372036854775807
_ASCII_DIGITS_RE = re.compile(r"^[0-9]+$")


def extract_query_params(query_params, allowed: set[str]) -> dict[str, str]:
    """Return declared query params; unknown or repeated params are 422."""
    if hasattr(query_params, "multi_items"):
        items = list(query_params.multi_items())
    else:
        items = list(query_params.items())
    seen: dict[str, str] = {}
    for key, value in items:
        if key not in allowed:
            raise _validation(
                f"unknown query parameter: {key}", key, "unknown_field"
            )
        if key in seen:
            raise _validation(
                f"duplicate query parameter: {key}", key, "duplicate_field"
            )
        seen[key] = value
    return seen


def parse_ascii_int(
    value: object,
    field: str,
    *,
    minimum: int = 0,
    maximum: int = INT64_MAX,
) -> int:
    if not isinstance(value, str) or not _ASCII_DIGITS_RE.match(value):
        raise _validation(
            f"{field} must be a non-negative integer", field, "invalid_integer"
        )
    try:
        number = int(value)
    except ValueError:
        raise _validation(
            f"{field} must be a non-negative integer", field, "invalid_integer"
        ) from None
    if number < minimum or number > maximum:
        raise _validation(
            f"{field} must be between {minimum} and {maximum}",
            field,
            "out_of_range",
        )
    return number


def parse_positive_id(value: object, field: str) -> int:
    return parse_ascii_int(value, field, minimum=1)


def parse_cursor(query: dict[str, str]) -> int | None:
    if "cursor" not in query:
        return None
    return parse_ascii_int(query["cursor"], "cursor", minimum=0)


def parse_limit(query: dict[str, str], default: int = 20) -> int:
    if "limit" not in query:
        return default
    return parse_ascii_int(query["limit"], "limit", minimum=1, maximum=100)


def parse_pagination(query: dict[str, str]) -> tuple[int | None, int]:
    return parse_cursor(query), parse_limit(query)


def parse_action_filter(query: dict[str, str]) -> str | None:
    if "action" not in query:
        return None
    value = query["action"]
    if value not in ACTIONS:
        raise _validation(
            "action must be one of in, out, interaction", "action", "invalid_action"
        )
    return value


def parse_levels_filter(query: dict[str, str]) -> int | None:
    if "levels" not in query:
        return None
    return parse_ascii_int(query["levels"], "levels", minimum=1, maximum=20)


def parse_optional_id_text(query: dict[str, str], field: str) -> str | None:
    if field not in query:
        return None
    return validate_id_text(query[field], field)


def parse_time_window(
    query: dict[str, str], *, require_both: bool = False
) -> tuple[datetime | None, datetime | None]:
    """Parse time_from/time_to. Both optional unless require_both.

    When both are present, time_to must be strictly after time_from.
    """
    has_from = "time_from" in query
    has_to = "time_to" in query
    if require_both:
        if has_from and not has_to:
            raise _validation("time_to is required with time_from", "time_to", "required")
        if has_to and not has_from:
            raise _validation("time_from is required with time_to", "time_from", "required")
    time_from = parse_timestamp(query["time_from"], "time_from") if has_from else None
    time_to = parse_timestamp(query["time_to"], "time_to") if has_to else None
    if time_from is not None and time_to is not None and time_to <= time_from:
        raise _validation(
            "time_to must be greater than time_from", "time_to", "invalid_window"
        )
    return time_from, time_to


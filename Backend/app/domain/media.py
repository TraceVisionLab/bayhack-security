from __future__ import annotations

import io
import json
import os
import subprocess
import tempfile

from PIL import Image, UnidentifiedImageError

from ..core.errors import ApiError


def _invalid_media(message: str) -> ApiError:
    return ApiError(422, "invalid_media", message)


def validate_image_info(data: bytes) -> tuple[str, int, int]:
    """Return (extension, width, height) after real decode validation."""
    try:
        with Image.open(io.BytesIO(data)) as image:
            detected = image.format
            if detected not in ("PNG", "JPEG"):
                raise ApiError(
                    415,
                    "unsupported_media_type",
                    "only PNG and JPEG images are supported",
                )
            image.verify()
    except ApiError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError):
        raise _invalid_media("image cannot be decoded") from None
    try:
        with Image.open(io.BytesIO(data)) as image:
            width, height = image.size
            detected = image.format
            image.load()
    except Exception:
        raise _invalid_media("image cannot be decoded") from None
    if width <= 0 or height <= 0:
        raise _invalid_media("image dimensions must be positive")
    return ("jpg" if detected == "JPEG" else "png"), width, height


def validate_image(data: bytes) -> str:
    """Return file extension (jpg/png) after real decode validation."""
    return validate_image_info(data)[0]


def probe_video_info(data: bytes, original_name: str = "") -> tuple[str, float]:
    """Return (safe extension, duration seconds) for a probeable video."""
    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=".bin") as tmp:
            tmp.write(data)
            tmp_path = tmp.name
        result = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=format_name,duration",
                "-of",
                "json",
                tmp_path,
            ],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        if result.returncode != 0:
            raise _invalid_media("video cannot be probed")
        info = json.loads(result.stdout or "{}")
        fmt = info.get("format") or {}
        duration_raw = fmt.get("duration")
        try:
            duration = float(duration_raw)
        except (TypeError, ValueError):
            raise _invalid_media("video duration cannot be determined") from None
        if duration <= 0:
            raise _invalid_media("video duration must be positive")
        format_name = str(fmt.get("format_name") or "").lower()
        if "matroska" in format_name or "webm" in format_name:
            ext = "mkv" if "matroska" in format_name else "webm"
        elif "mpegts" in format_name:
            ext = "ts"
        elif "mov" in format_name or "mp4" in format_name:
            ext = "mp4"
        else:
            suffix = os.path.splitext(original_name)[1].lower().lstrip(".")
            ext = suffix if suffix.isalnum() and 1 <= len(suffix) <= 10 else "bin"
        return ext, duration
    except ApiError:
        raise
    except FileNotFoundError:
        raise ApiError(503, "dependency_unavailable", "ffprobe is unavailable") from None
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        raise _invalid_media("video cannot be probed") from None
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def probe_video(data: bytes, original_name: str = "") -> str:
    """Return a safe file extension for a probeable video."""
    return probe_video_info(data, original_name)[0]


def validate_safe_basename(name: object, field: str = "file_name") -> str:
    if not isinstance(name, str) or not name or len(name) > 255:
        raise ApiError(
            422,
            "invalid_filename",
            f"{field} must be a safe basename of at most 255 characters",
            details=[{"field": field, "reason": "invalid_filename"}],
        )
    if (
        "/" in name
        or "\\" in name
        or ".." in name
        or name in (".", "..")
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in name)
    ):
        raise ApiError(
            422,
            "invalid_filename",
            f"{field} must be a safe basename",
            details=[{"field": field, "reason": "invalid_filename"}],
        )
    return name

import io

import pytest
from PIL import Image

from app.core.errors import ApiError
from app.domain.media import validate_image, validate_image_info, validate_safe_basename


def _image_bytes(fmt: str) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), color=(10, 20, 30)).save(buf, format=fmt)
    return buf.getvalue()


def test_validate_png_and_jpeg():
    assert validate_image(_image_bytes("PNG")) == "png"
    assert validate_image(_image_bytes("JPEG")) == "jpg"


def test_validate_garbage_rejected_422():
    with pytest.raises(ApiError) as exc:
        validate_image(b"this is not an image")
    assert exc.value.status_code == 422
    assert exc.value.code == "invalid_media"


def test_validate_gif_rejected_415():
    with pytest.raises(ApiError) as exc:
        validate_image(_image_bytes("GIF"))
    assert exc.value.status_code == 415
    assert exc.value.code == "unsupported_media_type"


def test_safe_basename_rules():
    assert validate_safe_basename("source.mp4") == "source.mp4"
    for bad in ("../etc/passwd", "a/b.jpg", "a\\b.jpg", "a..b.jpg", "", "x" * 256, "a\nb.jpg"):
        with pytest.raises(ApiError) as exc:
            validate_safe_basename(bad)
        assert exc.value.code == "invalid_filename"


def test_validate_image_info_returns_dimensions():
    buf = io.BytesIO()
    Image.new("RGB", (12, 7)).save(buf, format="PNG")
    assert validate_image_info(buf.getvalue()) == ("png", 12, 7)

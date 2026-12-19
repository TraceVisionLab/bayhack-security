import base64
import json
import subprocess
from pathlib import Path

import pytest

from app.core.config import VideoConfig
from app.video_analysis.client import AnalysisError
from app.video_analysis.media import prepare


def video(path: Path, seconds=3):
    subprocess.run([
        "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=160x120:rate=10",
        "-f", "lavfi", "-i", "sine=frequency=220", "-t", str(seconds),
        "-c:v", "libx264", "-c:a", "aac", "-metadata", "title=secret", path,
    ], check=True)
    return path.read_bytes()


def media(tmp_path, name, **kwargs):
    return prepare(VideoConfig(**kwargs), str(tmp_path), name, "JSON", interaction=True,
                   window=(5000, 8000), anchors=[1000, 5500, 6020, 7200, 8200])


@pytest.mark.parametrize("name", ["input.mp4", "input.mkv"])
def test_silent(tmp_path, name, monkeypatch):
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    source = video(tmp_path / name)
    item = media(tmp_path, name)
    assert item.interval_ms == 250 and not item.sparse
    assert list(tmp_path.iterdir()) == [tmp_path / name]
    assert (tmp_path / name).read_bytes() == source
    content = json.loads(item.body)["messages"][0]["content"]
    assert "evidence" in json.loads(item.body)["response_format"]["json_schema"]["schema"]["required"]
    assert content[0]["fps"] == 4 and b"secret" not in item.body
    out = tmp_path / "probe.mp4"
    out.write_bytes(base64.b64decode(content[0]["video_url"]["url"].split(",")[1]))
    info = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-of", "json", "-show_streams", "-show_format", out,
    ]))
    assert [s["codec_name"] for s in info["streams"]] == ["h264"]
    assert "secret" not in str(info) and item.duration_ms == 3000


@pytest.mark.parametrize("seconds", [1, 45, 65])
def test_timed_frames(tmp_path, seconds):
    video(tmp_path / "input.mp4", seconds)
    item = media(tmp_path, "input.mp4")
    times = item.timestamps
    assert 2 <= len(times) <= 96 and times[0] == 0 and times[-1] >= seconds*1000-200
    assert list(times) == sorted(set(times)) and all(t % 100 == 0 for t in times)
    assert item.sparse == (seconds == 65)
    if seconds > 1:
        assert 6100 in times
    assert b"data:image/jpeg;base64," in item.body and len(item.body) <= 9000000
    assert "evidence" in json.loads(item.body)["response_format"]["json_schema"]["schema"]["required"]


def test_budget_missing_and_corrupt(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    video(tmp_path / "secret.mp4", 1)
    (root / "link").symlink_to(tmp_path / "secret.mp4")
    for key in ("missing", "link", "../secret.mp4", "https://example.org"):
        with pytest.raises(AnalysisError, match="media_missing"):
            media(root, key)
    (root / "broken").write_bytes(b"broken")
    with pytest.raises(AnalysisError, match="invalid_video"):
        media(root, "broken")
    with pytest.raises(AnalysisError, match="media_budget_exceeded"):
        media(tmp_path, "secret.mp4", request_bytes=512)

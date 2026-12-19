from __future__ import annotations

import base64
import json
import math
import re
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path

from ..core.config import VideoConfig
from ..domain.storage import resolve_media
from .client import AnalysisError, request_body

_INPUT = ["-protocol_whitelist", "file", "-format_whitelist", "mov,matroska,webm,mpegts,avi,flv"]
_LIMIT = ["prlimit", "--as=1073741824", "--fsize=16000000", "--"]


@dataclass(frozen=True)
class Media:
    body: bytes = field(repr=False)
    duration_ms: int
    interval_ms: int
    timestamps: tuple[int, ...] = ()

    @property
    def sparse(self) -> bool:
        return self.interval_ms > 1000

    def interval_at(self, window: tuple[int, int] | None) -> int:
        """Use actual frame spacing near the event, even when the overview is sparse."""
        if not self.timestamps or window is None:
            return self.interval_ms
        left, right = window
        return max((b - a for a, b in zip(self.timestamps, (*self.timestamps[1:], self.duration_ms))
                    if a <= right and b >= left), default=self.interval_ms)


def _run(args: list, deadline: float, *, read_times: bool = False) -> bytes:
    try:
        # Only showinfo is needed from stderr. A regular file keeps even a
        # noisy decoder subject to the child process's file size limit.
        with tempfile.TemporaryFile() as log:
            result = subprocess.run(
                _LIMIT + args, check=True, stdout=subprocess.PIPE,
                stderr=log if read_times else subprocess.DEVNULL,
                timeout=deadline - time.monotonic(), stdin=subprocess.DEVNULL,
            )
            if read_times:
                log.seek(0)
                return log.read()
            return result.stdout
    except subprocess.TimeoutExpired:
        raise AnalysisError("media_timeout") from None
    except (subprocess.CalledProcessError, OSError):
        raise AnalysisError("invalid_video") from None


def _probe(path: Path, deadline: float) -> tuple[int, int]:
    result = _run([
        "ffprobe", "-v", "error", *_INPUT, "-select_streams", "V:0",
        "-show_entries", "stream=duration,width,height,avg_frame_rate,start_time:format=duration,start_time",
        "-of", "json", path,
    ], deadline)
    try:
        info = json.loads(result)
        stream = info["streams"][0]
        if "duration" in stream:
            seconds = float(stream["duration"])
        else:
            container = info["format"]
            # Matroska may have only a container duration, including audio preroll.
            origin = float(container.get("start_time", 0))
            seconds = float(container["duration"]) - (float(stream.get("start_time", origin)) - origin)
        duration = round(1000 * seconds)
        rate = Fraction(stream["avg_frame_rate"]) if stream["avg_frame_rate"] != "0/0" else 0
        if duration <= 0 or not 0 < stream["width"] * stream["height"] <= 4096 * 2160:
            raise ValueError
        return duration, math.ceil(1000 / rate) if rate > 0 else 1001
    except (IndexError, KeyError, TypeError, ValueError, ZeroDivisionError, OverflowError):
        raise AnalysisError("invalid_video") from None


def _targets(duration: int, interval: int, window: tuple[int, int] | None,
             anchors: list[int]) -> list[int]:
    # Reserve half the budget for additional observations in the event window.
    end = max(0, duration - interval)
    points = {round(end * i / 47) for i in range(48)}
    if window and 0 <= window[0] <= window[1] <= duration:
        start, stop = window
        points.update(round(start + (stop - start) * i / 31) for i in range(32))
    for t in anchors[:5]:
        points.update((t - 250, t, t + 250))
    return sorted(t for t in points if 0 <= t <= end)


def _sample(cmd: list, tmp: Path, duration: int, interval: int, window, anchors,
            deadline: float, cfg: VideoConfig, prompt: str, *, interaction: bool) -> Media:
    targets = _targets(duration, min(interval, max(1, duration // 2)), window, anchors)
    # Keep the first decoded frame crossing each target. Record its actual PTS
    # instead of assigning planned offsets to variable-rate or dropped frames.
    select = "+".join(
        f"(gte(t,{t/1000})*lt(prev_selected_t,{t/1000}))" for t in targets
    )
    for size, quality in [(768, 5), (480, 10)]:
        filters = (
            f"setpts=PTS-STARTPTS,select='isnan(prev_selected_t)+{select}',"
            f"scale='min({size},iw)':'min({size},ih)':force_original_aspect_ratio=decrease,showinfo"
        )
        log = _run(cmd + [
            "-loglevel", "info", "-vf", filters, "-threads", "1", "-fps_mode", "vfr",
            "-frames:v", "96", "-q:v", str(quality), tmp / f"{size}-%03d.jpg",
        ], deadline, read_times=True)
        times = tuple(round(float(t)*1000) for t in re.findall(
            rb"Parsed_showinfo[^\n]*\bn:\s*\d+\s+pts:\s*-?\d+\s+pts_time:(\S+)", log,
        ))
        files = sorted(tmp.glob(f"{size}-*.jpg"))
        if (len(files) != len(times) or len(times) < 2 or times[0] != 0
                or times[-1] > duration or times[-1] < duration - max(2*interval, 100)
                or any(a >= b for a, b in zip(times, times[1:]))):
            raise AnalysisError("insufficient_media")
        if sum(p.stat().st_size for p in files) * 4 // 3 > cfg.request_bytes:
            continue
        visual = []
        for at, path in zip(times, files):
            url = "data:image/jpeg;base64," + base64.b64encode(path.read_bytes()).decode()
            visual.extend([{"type": "text", "text": f"{at} ms"},
                           {"type": "image_url", "image_url": {"url": url}}])
        gap = max(b - a for a, b in zip(times, (*times[1:], duration)))
        try:
            body = request_body(cfg, prompt, visual, interaction=interaction)
            return Media(body, duration, gap, times)
        except AnalysisError as exc:
            if exc.code != "media_budget_exceeded":
                raise
    raise AnalysisError("media_budget_exceeded")


def prepare(cfg: VideoConfig, root: str, key: str, prompt: str, *,
            interaction: bool, window: tuple[int, int] | None, anchors: list[int]) -> Media:
    path = resolve_media(root, key)
    if not path:
        raise AnalysisError("media_missing")
    deadline = time.monotonic() + cfg.prep_seconds
    duration, interval = _probe(path, deadline)
    prompt += f"\n画面总时长 {duration} ms，所有偏移均相对录像起点。"
    cmd = [
        "ffmpeg", "-nostdin", "-v", "error", "-xerror", "-filter_threads", "1",
        "-threads", "2", *_INPUT, "-i", path, "-map", "0:V:0", "-an", "-sn", "-dn",
        "-map_metadata", "-1", "-map_chapters", "-1",
    ]
    with tempfile.TemporaryDirectory(prefix="video-analysis-") as folder:
        tmp = Path(folder)
        if 2000 <= duration <= 40000:
            out = tmp / "silent.mp4"
            bitrate = min(2500000, int(cfg.request_bytes * 5000 / duration))
            if bitrate >= 100000:
                _run(cmd + [
                    "-vf", "scale='min(1280,iw)':'min(1280,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2",
                    "-threads", "2", "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
                    "-crf", "22", "-maxrate", str(bitrate), "-bufsize", str(bitrate), out,
                ], deadline)
                actual, _ = _probe(out, deadline)
                if abs(actual - duration) > min(500, interval + 10):
                    raise AnalysisError("insufficient_media")
                if out.stat().st_size * 4 // 3 < cfg.request_bytes:
                    url = "data:video/mp4;base64," + base64.b64encode(out.read_bytes()).decode()
                    fps = cfg.fps if interaction else cfg.description_fps
                    visual = [{"type": "video_url", "video_url": {"url": url}, "fps": fps}]
                    try:
                        body = request_body(cfg, prompt, visual, interaction=interaction)
                    except AnalysisError as exc:
                        if exc.code != "media_budget_exceeded":
                            raise
                    else:
                        return Media(body, duration, max(interval, math.ceil(1000 / fps)))
        return _sample(cmd, tmp, duration, interval, window, anchors, deadline, cfg, prompt,
                       interaction=interaction)

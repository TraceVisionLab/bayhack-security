"""OpenCV file source that preserves every decoded frame and source timing.

The source is deliberately independent of inference. A caller can pass each
FramePacket to its recorder and to a LatestFrameQueue. The source never drops
decoded frames. Inference queue pressure is handled by frame_queue.py.

OpenCV does not expose container PTS consistently across all backends. This
reader uses CAP_PROP_POS_MSEC when it advances for each frame and falls back
to frame_index / FPS for constant-frame-rate files. Use a backend that exposes
PTS for variable-frame-rate input.
"""
from datetime import datetime, timedelta, timezone
import math
import re
import threading
import time

import cv2


_UTC = timezone.utc
_UTC_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}:\d{2})"
    r"(?:\.(\d{1,6}))?(Z|[+-]\d{2}:\d{2})$"
)


def _monotonic_ns():
    """Nanosecond-scaled monotonic time with Python 3.6 compatibility."""
    clock_ns = getattr(time, "monotonic_ns", None)
    if clock_ns is not None:
        return clock_ns()
    return int(time.monotonic() * 1000000000.0)


def parse_utc(value):
    """Return an aware UTC datetime from an aware datetime or ISO-8601 string.

    Naive datetimes are rejected so a host's local timezone cannot silently
    shift replay event times.
    """
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("start_utc must include a timezone")
        return value.astimezone(_UTC)
    if not isinstance(value, str):
        raise TypeError("start_utc must be an aware datetime or ISO-8601 string")
    match = _UTC_RE.match(value)
    if match is None:
        raise ValueError("start_utc must use ISO-8601 with Z or a UTC offset")
    date_part, clock_part, fraction, zone_part = match.groups()
    result = datetime.strptime(
        date_part + "T" + clock_part, "%Y-%m-%dT%H:%M:%S"
    )
    if fraction:
        result = result.replace(microsecond=int(fraction.ljust(6, "0")))
    if zone_part == "Z":
        source_zone = _UTC
    else:
        sign = 1 if zone_part[0] == "+" else -1
        hours = int(zone_part[1:3])
        minutes = int(zone_part[4:6])
        if hours > 23 or minutes > 59:
            raise ValueError("invalid UTC offset in start_utc")
        source_zone = timezone(sign * timedelta(hours=hours, minutes=minutes))
    return result.replace(tzinfo=source_zone).astimezone(_UTC)


class FramePacket(object):
    """One decoded BGR frame and its source and processing timestamps.

    pts_ms is milliseconds from the first decoded frame. utc_timestamp is
    start_utc + pts_ms. monotonic_ns records when this packet was yielded by
    the source, which is useful for measuring queue and processing delay.
    """

    __slots__ = (
        "sequence", "pts_ms", "utc_timestamp", "monotonic_ns", "image"
    )

    def __init__(self, sequence, pts_ms, utc_timestamp, monotonic_ns, image):
        self.sequence = int(sequence)
        self.pts_ms = float(pts_ms)
        self.utc_timestamp = utc_timestamp
        self.monotonic_ns = int(monotonic_ns)
        self.image = image

    @property
    def utc(self):
        return self.utc_timestamp

    @property
    def utc_iso(self):
        return self.utc_timestamp.isoformat(timespec="milliseconds").replace(
            "+00:00", "Z"
        )


class VideoFileSource(object):
    """Read every frame from a video file.

    Args:
        path: Video file path.
        start_utc: UTC timestamp assigned to the first decoded frame.
        realtime: Pace output by source PTS. Enabled by default to make a file
            behave like a live source. Set false for accelerated offline replay.
        playback_rate: Positive rate used when realtime is enabled.
        capture_factory: Optional test hook. Defaults to cv2.VideoCapture.
    """

    def __init__(self, path, start_utc, realtime=True, playback_rate=1.0,
                 capture_factory=None):
        if isinstance(playback_rate, bool) or not isinstance(
                playback_rate, (int, float)):
            raise TypeError("playback_rate must be a positive number")
        if not math.isfinite(float(playback_rate)) or playback_rate <= 0:
            raise ValueError("playback_rate must be a positive finite number")
        self.path = path
        self.start_utc = parse_utc(start_utc)
        self.realtime = bool(realtime)
        self.playback_rate = float(playback_rate)
        self._capture_factory = capture_factory or cv2.VideoCapture
        self._capture = None
        self._fps = None
        self._sequence = 0
        self._first_raw_pos_ms = None
        self._last_raw_pos_ms = None
        self._last_pts_ms = -1.0
        self._pts_mode = None
        self._clock_origin_ns = None
        self._closed = False
        self.frames_read = 0

    def open(self):
        if self._capture is not None:
            return self
        if self._closed:
            raise RuntimeError("a closed VideoFileSource cannot be reopened")
        capture = self._capture_factory(self.path)
        if capture is None or not capture.isOpened():
            if capture is not None:
                capture.release()
            raise IOError("could not open video file: {}".format(self.path))
        fps = float(capture.get(cv2.CAP_PROP_FPS))
        if not math.isfinite(fps) or fps <= 0 or fps > 240:
            capture.release()
            raise ValueError("video must report a valid constant frame rate")
        self._capture = capture
        self._fps = fps
        return self

    def read(self, stop_event=None):
        """Read one frame, returning FramePacket or None at EOF/stop."""
        if self._closed:
            return None
        self.open()
        if stop_event is not None and stop_event.is_set():
            return None

        raw_pos_ms = float(self._capture.get(cv2.CAP_PROP_POS_MSEC))
        ok, image = self._capture.read()
        if not ok:
            self.close()
            return None

        pts_ms = self._resolve_pts(raw_pos_ms)
        if self._clock_origin_ns is None:
            self._clock_origin_ns = _monotonic_ns()
        if self.realtime and pts_ms > 0:
            due_ns = self._clock_origin_ns + int(
                pts_ms * 1000000.0 / self.playback_rate
            )
            while True:
                remaining_ns = due_ns - _monotonic_ns()
                if remaining_ns <= 0:
                    break
                wait_s = remaining_ns / 1000000000.0
                if stop_event is not None:
                    if stop_event.wait(wait_s):
                        # The frame has already been decoded. Deliver it once
                        # before honoring stop on the next read iteration.
                        break
                else:
                    time.sleep(wait_s)

        utc_timestamp = self.start_utc + timedelta(milliseconds=pts_ms)
        packet = FramePacket(
            sequence=self._sequence,
            pts_ms=pts_ms,
            utc_timestamp=utc_timestamp,
            monotonic_ns=_monotonic_ns(),
            image=image,
        )
        self._sequence += 1
        self.frames_read += 1
        return packet

    def _resolve_pts(self, raw_pos_ms):
        """Use advancing OpenCV PTS, then fall back to CFR frame timing."""
        valid = math.isfinite(raw_pos_ms) and raw_pos_ms >= 0
        if self._sequence == 0:
            if valid:
                self._first_raw_pos_ms = raw_pos_ms
                self._last_raw_pos_ms = raw_pos_ms
                self._pts_mode = "opencv"
                self._last_pts_ms = 0.0
                return 0.0
            self._pts_mode = "cfr"
            self._last_pts_ms = 0.0
            return 0.0

        if self._pts_mode == "opencv" and valid and raw_pos_ms > self._last_raw_pos_ms:
            self._last_raw_pos_ms = raw_pos_ms
            pts_ms = raw_pos_ms - self._first_raw_pos_ms
            if pts_ms > self._last_pts_ms:
                self._last_pts_ms = pts_ms
                return pts_ms

        # Some OpenCV backends return 0 or the previous timestamp for every
        # frame. Use a stable CFR timeline rather than inventing repeated PTS.
        self._pts_mode = "cfr"
        pts_ms = self._sequence * 1000.0 / self._fps
        if pts_ms <= self._last_pts_ms:
            pts_ms = self._last_pts_ms + 1000.0 / self._fps
        self._last_pts_ms = pts_ms
        return pts_ms

    def iter_frames(self, stop_event=None):
        try:
            while stop_event is None or not stop_event.is_set():
                packet = self.read(stop_event=stop_event)
                if packet is None:
                    break
                yield packet
        finally:
            self.close()

    def run(self, record_callback, inference_queue, stop_event=None):
        """Fan out every source frame to recording and a lossy inference queue.

        record_callback is called once per decoded frame before the inference
        queue receives that frame. The callback must preserve source PTS when
        writing. Inference queue overflow never removes frames from this
        source or skips calls to record_callback.
        """
        if not callable(record_callback):
            raise TypeError("record_callback must be callable")
        if inference_queue is None or not callable(
                getattr(inference_queue, "put_latest", None)):
            raise TypeError("inference_queue must provide put_latest")
        try:
            while stop_event is None or not stop_event.is_set():
                packet = self.read(stop_event=stop_event)
                if packet is None:
                    break
                record_callback(packet)
                inference_queue.put_latest(packet)
        finally:
            self.close()
        return self.frames_read

    def close(self):
        if self._capture is not None:
            self._capture.release()
            self._capture = None
        self._closed = True

    def __enter__(self):
        return self.open()

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()
        return False


def replay_video(path, start_utc, realtime=True, playback_rate=1.0,
                 capture_factory=None):
    """Construct a VideoFileSource with an explicit UTC origin."""
    return VideoFileSource(
        path=path,
        start_utc=start_utc,
        realtime=realtime,
        playback_rate=playback_rate,
        capture_factory=capture_factory,
    )

"""Local-file frame source: simulates the live stream for debugging while
the backend (and camera) are not ready.

Semantics (project decisions):
- pace='realtime': frames are yielded at the file's own frame rate.
- pace='asap': frames are yielded as fast as decoding allows.
- drop_rate: deterministic fraction of frames silently not yielded
  (simulates dropped inference frames / gaps). Uses a seeded RNG.
- loop: restart the file; the source timeline keeps advancing so UTC
  mapping stays monotonic.
- path may be a directory: files are played in name order as one stream.

UTC mapping: utc = replay_start_wall + source_offset. For a directory or
looping, the offset accumulates across segments. replay_path is set only
for a single file, so the evidence packager can re-decode that file at full
rate; for directories/loops the packager falls back to stored frames.
"""
import random
import time
from datetime import timedelta
from pathlib import Path

import cv2

from ..clock import now_utc
from .base import Frame, FrameSource


class FileSource(FrameSource):
    def __init__(self, path, pace="realtime", loop=False, drop_rate=0.0, drop_seed=42):
        self.files = self._collect(Path(path))
        self.pace = pace
        self.loop = loop
        self.drop_rate = float(drop_rate)
        self._rng = random.Random(drop_seed)
        self.replay_path = str(self.files[0]) if len(self.files) == 1 and not loop else None
        self._cap = None
        self._close()

    @staticmethod
    def _collect(path):
        if path.is_dir():
            files = sorted(p for p in path.iterdir()
                           if p.suffix.lower() in (".mp4", ".mov", ".mkv", ".avi"))
            if not files:
                raise FileNotFoundError(f"no video files in directory {path}")
            return files
        if not path.is_file():
            raise FileNotFoundError(f"video path not found: {path}")
        return [path]

    def _open(self, path):
        cap = cv2.VideoCapture(str(path))
        if not cap.isOpened():
            raise RuntimeError(f"cannot open video file: {path}")
        fps = cap.get(cv2.CAP_PROP_FPS)
        if not (0 < fps <= 240):
            fps = 25.0
        self.fps = float(fps)
        self.width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        self.height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        if self.width <= 0 or self.height <= 0:
            ok, frame = cap.read()
            if not ok:
                raise RuntimeError(f"empty video file: {path}")
            self.height, self.width = frame.shape[:2]
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
        return cap

    def _close(self):
        if self._cap is not None:
            self._cap.release()
            self._cap = None

    def __iter__(self):
        start_wall = now_utc()
        start_mono = time.monotonic()
        base_offset_ms = 0.0  # accumulated duration of finished segments
        index = 0
        while True:
            for path in self.files:
                cap = self._open(path)
                self._cap = cap
                seg_index = 0
                while True:
                    ok, frame = cap.read()
                    if not ok:
                        break
                    seg_index += 1
                    index += 1
                    offset_ms = base_offset_ms + (seg_index - 1) * 1000.0 / self.fps
                    if self.pace == "realtime":
                        due = start_mono + offset_ms / 1000.0
                        delay = due - time.monotonic()
                        if delay > 0:
                            time.sleep(delay)
                    if self.drop_rate > 0 and self._rng.random() < self.drop_rate:
                        continue
                    yield Frame(index=index, image=frame, time_ms=offset_ms,
                                utc=start_wall + timedelta(milliseconds=offset_ms))
                base_offset_ms += seg_index * 1000.0 / self.fps
                cap.release()
                self._cap = None
            if not self.loop:
                return

    def close(self):
        self._close()


def iter_file_window(path, fps, start_idx, end_idx, max_frames=None):
    """Re-decode source frames [start_idx, end_idx) (0-based) from one file.

    Used by the evidence packager to build original video at full source
    rate. Yields (source_frame_index, BGR image)."""
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise RuntimeError(f"cannot open video file: {path}")
    try:
        cap.set(cv2.CAP_PROP_POS_FRAMES, start_idx)
        idx = start_idx
        produced = 0
        while idx < end_idx:
            ok, frame = cap.read()
            if not ok:
                break
            yield idx, frame
            idx += 1
            produced += 1
            if max_frames and produced >= max_frames:
                break
    finally:
        cap.release()

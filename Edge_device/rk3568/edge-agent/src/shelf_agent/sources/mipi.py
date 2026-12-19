"""Live MIPI camera source (OV8858 via RKISP, /dev/video-camera0).

Board finding (2026-12-19): OpenCV's V4L2 backend cannot open the RKISP
mainpath node here, while GStreamer v4l2src (mplane) and v4l2-ctl stream
fine. Frames are therefore pulled through a gst-launch-1.0 pipeline that
negotiates NV12 at the sensor and converts to BGR rawvideo on stdout:

  v4l2src device=... io-mode=mmap ! video/x-raw,format=NV12,WxH,FPS/1
  ! videoconvert ! video/x-raw,format=BGR ! fdsink fd=1

Black frames (exposure settling) are skipped: the first `settle_frames`
frames are always discarded, later frames below `black_mean` likewise.
Timeline is monotonic-based; gaps stay visible as wall-clock gaps.
"""
import os
import subprocess
import tempfile
import time

import numpy as np

from ..clock import now_utc
from .base import Frame, FrameSource


class MipiSource(FrameSource):
    def __init__(self, device="/dev/video-camera0", width=1632, height=1224,
                 fps=30, settle_frames=20, black_mean=4.0):
        self.device = device
        self.width = int(width)
        self.height = int(height)
        self.fps = float(fps)
        self.settle_frames = settle_frames
        self.black_mean = black_mean
        self._proc = None
        self._err = None

    def _cmd(self):
        caps_in = (f"video/x-raw,format=NV12,width={self.width},"
                   f"height={self.height},framerate={int(self.fps)}/1")
        return ["gst-launch-1.0", "-q",
                "v4l2src", f"device={self.device}", "io-mode=mmap", "!",
                caps_in, "!", "videoconvert", "!",
                "video/x-raw,format=BGR", "!", "fdsink", "fd=1"]

    def _open(self):
        self._err = tempfile.TemporaryFile()
        proc = subprocess.Popen(self._cmd(), stdout=subprocess.PIPE,
                                stderr=self._err)
        self._proc = proc
        return proc

    def _read_exact(self, stream, n):
        buf = bytearray()
        while len(buf) < n:
            chunk = os.read(stream.fileno(), n - len(buf))
            if not chunk:
                break
            buf.extend(chunk)
        return bytes(buf)

    def _err_tail(self):
        try:
            self._err.seek(0)
            return self._err.read().decode("utf-8", "replace")[-500:]
        except Exception:
            return ""

    def __iter__(self):
        proc = self._open()
        frame_bytes = self.width * self.height * 3
        start_mono = time.monotonic()
        index = 0
        last_yield_mono = None
        ema_fps = self.fps
        settled = 0
        got_any = False
        while True:
            data = self._read_exact(proc.stdout, frame_bytes)
            if len(data) < frame_bytes:
                if not got_any:
                    raise RuntimeError(
                        f"MIPI/GStreamer produced no frames for "
                        f"{self.device} at {self.width}x{self.height}; "
                        f"gst stderr tail: {self._err_tail()!r}")
                return
            got_any = True
            img = np.frombuffer(data, np.uint8).reshape(
                self.height, self.width, 3).copy()
            if settled < self.settle_frames:
                settled += 1
                continue
            if float(img.mean()) < self.black_mean:
                continue
            now_mono = time.monotonic()
            if last_yield_mono is not None:
                dt = now_mono - last_yield_mono
                if dt > 1e-6:
                    ema_fps = 0.9 * ema_fps + 0.1 * (1.0 / dt)
                    self.fps = ema_fps
            last_yield_mono = now_mono
            index += 1
            yield Frame(index=index, image=img,
                        time_ms=(now_mono - start_mono) * 1000.0,
                        utc=now_utc())

    def close(self):
        if self._proc is not None:
            try:
                self._proc.terminate()
                self._proc.wait(timeout=3)
            except Exception:
                self._proc.kill()
            self._proc = None
        if self._err is not None:
            try:
                self._err.close()
            except Exception:
                pass
            self._err = None

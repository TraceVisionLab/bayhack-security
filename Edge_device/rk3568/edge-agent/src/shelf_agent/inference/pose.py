"""Pose model backends.

Two implementations share one detect() contract:
- RknnPose: pose/shelf.rknn via RKNN Lite2. Input RGB NHWC uint8 640x640
  (letterbox fill 114, /255 built into the graph). Output squeezed to
  (8400, 56); [l,t,l,t] inverse-letterbox then /s, exactly as devkit
  pose/run.py detect().
- OnnxPose: pose/yolo26n-pose.onnx via ONNX Runtime CPU. Input NCHW
  float32 /255. Used when the RKNN file is missing or will not load on the
  board runtime; same post-processing.

The missing shelf.rknn in the supplied package is handled by the caller:
it may convert yolo26n-pose.onnx on a host, or fall back to OnnxPose.
Logger records which backend actually ran.
"""
import logging

import cv2
import numpy as np

log = logging.getLogger(__name__)


def letterbox(frame, size=640):
    h, w = frame.shape[:2]
    s = min(size / w, size / h)
    a, b = round(w * s), round(h * s)
    l, t = (size - a) // 2, (size - b) // 2
    rgb = np.full((size, size, 3), 114, np.uint8)
    rgb[t:t + b, l:l + a] = cv2.resize(frame, (a, b))[:, :, ::-1]
    return rgb, s, l, t


def decode(raw, s, l, t, conf=0.15, nms_iou=0.5):
    p = np.asarray(raw, dtype=np.float32).squeeze()
    if p.shape == (56, 8400):
        p = p.T
    if p.shape != (8400, 56) or not np.isfinite(p).all():
        raise ValueError(f"unexpected pose output shape {p.shape}")
    p = p[p[:, 4] > conf].copy()
    if not len(p):
        return []
    p[:, :2] -= p[:, 2:4] / 2
    ids = cv2.dnn.NMSBoxes(p[:, :4].tolist(), p[:, 4].tolist(), conf, nms_iou)
    people = []
    for i in np.asarray(ids).flatten():
        x, y, bw, bh = p[i, :4]
        box = (np.array([x, y, x + bw, y + bh]) - [l, t, l, t]) / s
        k = p[i, 5:].reshape(17, 3).copy()
        k[:, :2] = (k[:, :2] - [l, t]) / s
        people.append({
            "box": [float(v) for v in box],
            "keypoints": [[float(a), float(b), float(c)] for a, b, c in k],
            "score": float(p[i, 4]),
        })
    return people


class RknnPose:
    name = "rknn"

    def __init__(self, path):
        from rknnlite.api import RKNNLite
        self.net = RKNNLite()
        if self.net.load_rknn(path) or self.net.init_runtime():
            raise RuntimeError(f"cannot load RKNN pose model {path}; "
                               "check librknnrt/driver version mismatch")
        log.info("pose backend: RKNN %s", path)

    def detect(self, frame):
        rgb, s, l, t = letterbox(frame)
        raw = self.net.inference(inputs=[rgb[None]])[0]
        return decode(raw, s, l, t)

    def close(self):
        try:
            self.net.release()
        except Exception:
            pass


class OnnxPose:
    name = "onnx"

    def __init__(self, path):
        import onnxruntime as ort
        self.session = ort.InferenceSession(
            path, providers=["CPUExecutionProvider"])
        self.input_name = self.session.get_inputs()[0].name
        log.info("pose backend: ONNX(runtime cpu) %s", path)

    def detect(self, frame):
        rgb, s, l, t = letterbox(frame)
        nchw = np.ascontiguousarray(rgb.transpose(2, 0, 1)[None],
                                     dtype=np.float32) / 255.0
        raw = self.session.run(None, {self.input_name: nchw})[0]
        return decode(raw, s, l, t)

    def close(self):
        pass


def load_pose(rknn_path, onnx_path):
    """Prefer RKNN; fall back to ONNX only when the RKNN file is absent.
    A present-but-unloadable RKNN raises, so version problems are visible
    instead of silently changing behaviour."""
    import os
    if rknn_path and os.path.isfile(rknn_path):
        return RknnPose(rknn_path)
    if onnx_path and os.path.isfile(onnx_path):
        log.warning("pose RKNN missing (%s); using ONNX fallback", rknn_path)
        return OnnxPose(onnx_path)
    raise FileNotFoundError(f"no pose model found: rknn={rknn_path} onnx={onnx_path}")

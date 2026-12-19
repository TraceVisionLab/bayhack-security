"""OSNet person encoder on RKNN (default) or ONNX (fallback).

Input contract (WEIGHTS_AND_SOURCES.md): person crop (BGR) -> resize to
128x256 (W x H, PIL bilinear equivalent cv2 INTER_LINEAR) -> RGB.
- RKNN graph already applies mean/std: feed RGB uint8 NHWC, do NOT
  normalise again.
- ONNX graph expects float NCHW with ImageNet normalisation.
Output: 512-d, validated finite/non-zero, L2-normalised per vector.
No averaging across frames anywhere: callers keep vectors separate.
"""
import logging

import cv2
import numpy as np

log = logging.getLogger(__name__)

MEAN = np.array([0.485, 0.456, 0.406], np.float32)
STD = np.array([0.229, 0.224, 0.225], np.float32)


def crop_person(frame, bbox):
    x1, y1, x2, y2 = (float(v) for v in bbox[:4])
    if not np.isfinite([x1, y1, x2, y2]).all():
        return None
    h, w = frame.shape[:2]
    x1, y1 = max(0, int(np.floor(x1))), max(0, int(np.floor(y1)))
    x2, y2 = min(w, int(np.ceil(x2))), min(h, int(np.ceil(y2)))
    return frame[y1:y2, x1:x2].copy() if x2 > x1 and y2 > y1 else None


def crop_quality(crop, min_height=80, min_width=24, min_blur=15.0):
    if crop is None or not crop.size:
        return False, {"reason": "empty_crop"}
    h, w = crop.shape[:2]
    blur = float(cv2.Laplacian(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY),
                               cv2.CV_64F).var())
    ok = h >= min_height and w >= min_width and blur >= min_blur
    return ok, {"height": h, "width": w, "blur": round(blur, 3),
                "reason": None if ok else "small_or_blurred_crop"}


def normalise(vec):
    v = np.asarray(vec, dtype=np.float32).reshape(-1)
    if v.shape != (512,) or not np.isfinite(v).all():
        raise ValueError("invalid OSNet embedding")
    n = float(np.linalg.norm(v))
    if n < 1e-8:
        raise ValueError("zero OSNet embedding")
    return v / n


def _prepare_rgb_uint8(crop_bgr):
    rgb = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2RGB)
    return cv2.resize(rgb, (128, 256), interpolation=cv2.INTER_LINEAR)


class RknnEncoder:
    name = "rknn"

    def __init__(self, path):
        from rknnlite.api import RKNNLite
        self.net = RKNNLite()
        if self.net.load_rknn(path) or self.net.init_runtime():
            raise RuntimeError(f"cannot load OSNet RKNN {path}")
        log.info("reid backend: RKNN %s", path)

    def encode_one(self, crop_bgr):
        img = _prepare_rgb_uint8(crop_bgr)
        raw = self.net.inference(inputs=[img[None]])[0]
        return normalise(raw)

    def close(self):
        try:
            self.net.release()
        except Exception:
            pass


class OnnxEncoder:
    name = "onnx"

    def __init__(self, path):
        import onnxruntime as ort
        self.session = ort.InferenceSession(
            path, providers=["CPUExecutionProvider"])
        self.input_name = self.session.get_inputs()[0].name
        log.info("reid backend: ONNX(cpu) %s", path)

    def encode_one(self, crop_bgr):
        img = _prepare_rgb_uint8(crop_bgr).astype(np.float32) / 255.0
        img = (img - MEAN) / STD
        nchw = np.ascontiguousarray(img.transpose(2, 0, 1)[None])
        raw = self.session.run(None, {self.input_name: nchw})[0]
        return normalise(raw)

    def close(self):
        pass


def load_encoder(rknn_path, onnx_path):
    import os
    if rknn_path and os.path.isfile(rknn_path):
        return RknnEncoder(rknn_path)
    if onnx_path and os.path.isfile(onnx_path):
        log.warning("OSNet RKNN missing (%s); using ONNX fallback", rknn_path)
        return OnnxEncoder(onnx_path)
    raise FileNotFoundError(f"no OSNet model found: rknn={rknn_path} onnx={onnx_path}")

"""OSNet x0.5 ReID inference for the Nano door camera.

Only a validated TensorRT engine is used. Missing weights, runtime packages or
CUDA access raise explicit errors. There is no synthetic/random feature path.
"""

import threading

from .inference import TensorRTSession, _numpy


INPUT_HEIGHT = 256
INPUT_WIDTH = 128
FEATURE_DIM = 512
RGB_MEAN = (0.485, 0.456, 0.406)
RGB_STD = (0.229, 0.224, 0.225)


def crop_person(frame, bbox):
    """Crop a person box using floor/ceil boundaries and image-edge clipping."""
    np = _numpy()
    image = np.asarray(frame)
    if image.ndim != 3 or image.shape[2] != 3:
        raise ValueError("frame must have shape HxWx3")
    coordinates = np.asarray(bbox[:4], dtype=np.float64)
    if coordinates.shape != (4,) or not np.isfinite(coordinates).all():
        raise ValueError("bbox must contain four finite xyxy coordinates")
    height, width = image.shape[:2]
    x1 = max(0, int(np.floor(coordinates[0])))
    y1 = max(0, int(np.floor(coordinates[1])))
    x2 = min(width, int(np.ceil(coordinates[2])))
    y2 = min(height, int(np.ceil(coordinates[3])))
    if x2 <= x1 or y2 <= y1:
        return None
    return image[y1:y2, x1:x2].copy()


def normalize_embedding(vector):
    """Validate and L2-normalize one finite 512-dimensional OSNet vector."""
    np = _numpy()
    values = np.asarray(vector, dtype=np.float32)
    if values.shape != (FEATURE_DIM,):
        raise ValueError("OSNet feature must contain exactly 512 values")
    if not np.isfinite(values).all():
        raise ValueError("OSNet feature contains non-finite values")
    norm = float(np.linalg.norm(values))
    if not np.isfinite(norm) or norm <= 1e-8:
        raise ValueError("OSNet feature has zero or invalid L2 norm")
    normalized = values / np.float32(norm)
    if normalized.dtype != np.float32 or not np.isfinite(normalized).all():
        raise ValueError("Normalized OSNet feature is not finite float32")
    return normalized


class OSNetReID(object):
    """Run OSNet x0.5 on RGB-normalized person crops.

    ``encode(crops)`` accepts BGR uint8 crops and returns a float32 ``N x 512``
    matrix. Every crop is inferred independently because the supplied engine is
    batch-one. Returned rows are individually L2-normalized.
    """

    def __init__(self, engine_path):
        np = _numpy()
        self._np = np
        self._engine = TensorRTSession(engine_path)
        if self._engine.input_shape != (1, 3, INPUT_HEIGHT, INPUT_WIDTH):
            actual = self._engine.input_shape
            self._engine.close()
            raise RuntimeError(
                "OSNet TensorRT input must be (1,3,256,128), found {}".format(actual)
            )
        if self._engine.output_shape != (1, FEATURE_DIM):
            actual = self._engine.output_shape
            self._engine.close()
            raise RuntimeError(
                "OSNet TensorRT output must be (1,512), found {}".format(actual)
            )
        self._input = self._engine.input_buffer
        self._rgb_float = np.empty((INPUT_HEIGHT, INPUT_WIDTH, 3),
                                   dtype=np.float32)
        self._target_vector = None
        self._lock = threading.RLock()
        try:
            from PIL import Image
        except ImportError as exc:
            self._engine.close()
            raise RuntimeError(
                "Pillow is required to reproduce the package's PIL bilinear "
                "OSNet resize"
            ) from exc
        self._image_class = Image

    def _prepare_crop(self, crop):
        np = self._np
        image = np.asarray(crop)
        if image.ndim != 3 or image.shape[2] != 3 or image.dtype != np.uint8:
            raise ValueError("person crop must be a uint8 BGR image with shape HxWx3")
        if image.shape[0] < 1 or image.shape[1] < 1:
            raise ValueError("person crop is empty")

        # The source encoder uses BGR -> RGB, PIL bilinear Resize((256,128)),
        # ToTensor and ImageNet mean/std normalization.
        rgb = image[:, :, ::-1]
        pil_image = self._image_class.fromarray(
            np.ascontiguousarray(rgb), mode="RGB")
        resized = pil_image.resize(
            (INPUT_WIDTH, INPUT_HEIGHT), self._image_class.BILINEAR)
        pixels = np.asarray(resized, dtype=np.uint8)
        if pixels.shape != (INPUT_HEIGHT, INPUT_WIDTH, 3):
            raise RuntimeError("PIL returned an unexpected OSNet crop shape")

        for channel in range(3):
            np.divide(pixels[:, :, channel], np.float32(255.0),
                      out=self._rgb_float[:, :, channel])
            np.subtract(self._rgb_float[:, :, channel],
                        np.float32(RGB_MEAN[channel]),
                        out=self._rgb_float[:, :, channel])
            np.divide(self._rgb_float[:, :, channel],
                      np.float32(RGB_STD[channel]),
                      out=self._input[0, channel], casting="unsafe")
        if not np.isfinite(self._input).all():
            raise ValueError("OSNet preprocessed input contains non-finite values")

    def _normalize_output(self, output):
        np = self._np
        raw = np.asarray(output).reshape(-1)
        if raw.shape != (FEATURE_DIM,):
            raise RuntimeError("OSNet returned {} features instead of 512".format(
                raw.shape))
        if not np.isfinite(raw).all():
            raise RuntimeError("OSNet output contains non-finite values")
        vector = np.asarray(raw, dtype=np.float32)
        norm = float(np.linalg.norm(vector))
        if not np.isfinite(norm) or norm <= 1e-8:
            raise RuntimeError("OSNet output has zero or invalid L2 norm")
        target = self._target_vector
        np.divide(vector, np.float32(norm), out=target)
        if target.shape != (FEATURE_DIM,) or target.dtype != np.float32:
            raise RuntimeError("OSNet normalized feature must be float32 with 512 values")
        if not np.isfinite(target).all():
            raise RuntimeError("OSNet normalized feature contains non-finite values")
        return target

    def encode(self, crops):
        """Encode each BGR crop independently and return normalized rows."""
        np = self._np
        if crops is None:
            raise ValueError("crops must be an iterable of person images")
        crop_list = list(crops)
        if not crop_list:
            return np.empty((0, FEATURE_DIM), dtype=np.float32)
        features = np.empty((len(crop_list), FEATURE_DIM), dtype=np.float32)
        try:
            with self._lock:
                for index, crop in enumerate(crop_list):
                    self._prepare_crop(crop)
                    self._target_vector = features[index]
                    self._engine.infer(self._input, self._normalize_output)
        finally:
            self._target_vector = None
        return features

    def encode_one(self, crop):
        """Encode one crop and return its 512-value float32 feature vector."""
        return self.encode([crop])[0]

    def close(self):
        self._engine.close()

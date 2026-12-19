"""TensorRT inference for the Nano door camera.

The module deliberately imports NumPy, OpenCV, TensorRT and PyCUDA only when
an inference object is constructed. This keeps non-vision tools importable on
machines without the Jetson runtime.
"""

from pathlib import Path
import threading


def _numpy():
    try:
        import numpy as np
    except ImportError as exc:
        raise RuntimeError("NumPy is required for vision inference") from exc
    return np


def _opencv():
    try:
        import cv2
    except ImportError as exc:
        raise RuntimeError("OpenCV (cv2) is required for door camera inference") from exc
    return cv2


def _letterbox_geometry(source_height, source_width, target_height, target_width):
    scale = min(float(target_width) / source_width,
                float(target_height) / source_height)
    resized_width = max(1, int(round(source_width * scale)))
    resized_height = max(1, int(round(source_height * scale)))
    left = (target_width - resized_width) // 2
    top = (target_height - resized_height) // 2
    return scale, resized_width, resized_height, left, top


def letterbox_bgr(frame, target_size=(640, 640)):
    """Return an RGB uint8 letterbox image and source-to-model transform.

    Padding uses the YOLO export sample's value (114), with centered integer
    padding. The returned tuple is ``(rgb, scale, left, top)``. Coordinates in
    model space can be mapped back with ``(point - pad) / scale``.
    """
    np = _numpy()
    cv2 = _opencv()
    image = np.asarray(frame)
    if image.ndim != 3 or image.shape[2] != 3 or image.dtype != np.uint8:
        raise ValueError("frame must be a uint8 BGR image with shape HxWx3")
    if len(target_size) != 2:
        raise ValueError("target_size must contain (height, width)")
    target_height, target_width = int(target_size[0]), int(target_size[1])
    if target_height < 1 or target_width < 1:
        raise ValueError("target_size dimensions must be positive")
    source_height, source_width = image.shape[:2]
    if source_height < 1 or source_width < 1:
        raise ValueError("frame dimensions must be positive")
    scale, resized_width, resized_height, left, top = _letterbox_geometry(
        source_height, source_width, target_height, target_width)
    resized = cv2.resize(image, (resized_width, resized_height),
                         interpolation=cv2.INTER_LINEAR)
    canvas = np.full((target_height, target_width, 3), 114, dtype=np.uint8)
    canvas[top:top + resized_height, left:left + resized_width] = resized[:, :, ::-1]
    return canvas, scale, left, top


class TensorRTSession(object):
    """One static TensorRT engine with reusable host and device buffers.

    The engine must have one static NCHW input and one static output. Input and
    output bindings may use FP32 or FP16. An output consumer runs while the
    reusable output buffer is protected from another inference call.
    """

    def __init__(self, engine_path):
        np = _numpy()
        try:
            import tensorrt as trt
        except ImportError as exc:
            raise RuntimeError(
                "TensorRT Python bindings are unavailable; install/use the "
                "JetPack TensorRT 8 runtime"
            ) from exc
        try:
            import pycuda.autoinit as autoinit
            import pycuda.driver as cuda
        except ImportError as exc:
            raise RuntimeError(
                "PyCUDA is unavailable; the Nano TensorRT backend requires "
                "the JetPack PyCUDA runtime"
            ) from exc
        except Exception as exc:
            raise RuntimeError(
                "PyCUDA could not create a CUDA context. Check that this "
                "process can access the Jetson /dev/nvhost* and /dev/nvmap "
                "device nodes: {}: {}".format(type(exc).__name__, exc)
            ) from exc

        self._np = np
        self._trt = trt
        self._cuda = cuda
        self._autoinit = autoinit
        self._lock = threading.RLock()
        self._closed = False
        self.engine_path = Path(engine_path)
        if not self.engine_path.is_file():
            raise FileNotFoundError(
                "TensorRT engine not found: {}. Build it on the target Nano "
                "from the supplied ONNX model.".format(self.engine_path)
            )

        try:
            self.logger = trt.Logger(trt.Logger.ERROR)
            self.runtime = trt.Runtime(self.logger)
            with self.engine_path.open("rb") as engine_file:
                serialized = engine_file.read()
            self.engine = self.runtime.deserialize_cuda_engine(serialized)
            if self.engine is None:
                raise RuntimeError("TensorRT could not deserialize the engine")
            self.context = self.engine.create_execution_context()
            if self.context is None:
                raise RuntimeError("TensorRT could not create an execution context")
            self._prepare_bindings()
        except Exception as exc:
            if isinstance(exc, RuntimeError) and str(exc).startswith("TensorRT"):
                raise
            raise RuntimeError(
                "Unable to load TensorRT engine {}: {}: {}".format(
                    self.engine_path, type(exc).__name__, exc)
            ) from exc

    def _prepare_bindings(self):
        np = self._np
        trt = self._trt
        cuda = self._cuda
        binding_count = int(self.engine.num_bindings)
        if binding_count != 2:
            raise RuntimeError(
                "TensorRT engine must have exactly one input and one output "
                "binding, found {}".format(binding_count)
            )
        input_indices = [i for i in range(binding_count)
                         if self.engine.binding_is_input(i)]
        output_indices = [i for i in range(binding_count)
                          if not self.engine.binding_is_input(i)]
        if len(input_indices) != 1 or len(output_indices) != 1:
            raise RuntimeError("TensorRT engine must have one input and one output")
        self.input_index = input_indices[0]
        self.output_index = output_indices[0]
        self.input_shape = tuple(int(dim) for dim in
                                 self.engine.get_binding_shape(self.input_index))
        self.output_shape = tuple(int(dim) for dim in
                                  self.engine.get_binding_shape(self.output_index))
        if (not self.input_shape or not self.output_shape or
                any(dim <= 0 for dim in self.input_shape + self.output_shape)):
            raise RuntimeError(
                "Dynamic TensorRT bindings are unsupported; rebuild a static "
                "batch-one engine"
            )
        if len(self.input_shape) != 4 or self.input_shape[0] != 1:
            raise RuntimeError(
                "TensorRT input must use static batch-one NCHW layout, found {}".format(
                    self.input_shape)
            )
        if hasattr(trt, "TensorFormat"):
            for index in (self.input_index, self.output_index):
                if self.engine.get_binding_format(index) != trt.TensorFormat.LINEAR:
                    raise RuntimeError(
                        "TensorRT binding {} must use LINEAR memory format".format(index)
                    )

        self.binding_dtypes = []
        self.host_buffers = []
        self.device_buffers = []
        self.bindings = [0] * binding_count
        for index in range(binding_count):
            shape = tuple(int(dim) for dim in self.engine.get_binding_shape(index))
            dtype = np.dtype(trt.nptype(self.engine.get_binding_dtype(index)))
            if dtype not in (np.dtype(np.float16), np.dtype(np.float32)):
                raise RuntimeError(
                    "Only FP16/FP32 TensorRT bindings are supported, binding {} "
                    "uses {}".format(index, dtype)
                )
            try:
                host = cuda.pagelocked_empty(shape, dtype)
                device = cuda.mem_alloc(int(host.nbytes))
            except Exception as exc:
                raise RuntimeError(
                    "Unable to allocate TensorRT buffers for binding {}: {}: {}".format(
                        index, type(exc).__name__, exc)
                ) from exc
            self.binding_dtypes.append(dtype)
            self.host_buffers.append(host)
            self.device_buffers.append(device)
            self.bindings[index] = int(device)

    @property
    def input_buffer(self):
        """Reusable pinned input array in the engine binding's native dtype."""
        return self.host_buffers[self.input_index]

    @property
    def input_dtype(self):
        return self.binding_dtypes[self.input_index]

    @property
    def output_dtype(self):
        return self.binding_dtypes[self.output_index]

    def infer(self, input_array, output_consumer=None):
        """Run one inference and optionally consume output before buffer reuse."""
        if self._closed:
            raise RuntimeError("TensorRT session is closed")
        if output_consumer is not None and not callable(output_consumer):
            raise TypeError("output_consumer must be callable")
        np = self._np
        array = np.asarray(input_array)
        if array.shape != self.input_shape:
            raise ValueError("TensorRT input shape {} != {}".format(
                array.shape, self.input_shape))
        with self._lock:
            host_input = self.host_buffers[self.input_index]
            if input_array is not host_input:
                np.copyto(host_input, array, casting="unsafe")
            try:
                self._cuda.memcpy_htod(
                    self.device_buffers[self.input_index], host_input)
                succeeded = self.context.execute_v2(self.bindings)
                if not succeeded:
                    raise RuntimeError("TensorRT execute_v2 returned failure")
                output = self.host_buffers[self.output_index]
                self._cuda.memcpy_dtoh(
                    output, self.device_buffers[self.output_index])
            except Exception as exc:
                if isinstance(exc, RuntimeError) and str(exc).startswith("TensorRT"):
                    raise
                raise RuntimeError(
                    "TensorRT execution failed: {}: {}".format(
                        type(exc).__name__, exc)
                ) from exc
            if output_consumer is not None:
                return output_consumer(output)
            return output.copy()

    def close(self):
        """Release device allocations. Safe to call more than once."""
        with self._lock:
            if self._closed:
                return
            for buffer in getattr(self, "device_buffers", []):
                try:
                    buffer.free()
                except Exception:
                    pass
            self.device_buffers = []
            self.host_buffers = []
            self.bindings = []
            self.context = None
            self.engine = None
            self.runtime = None
            self.logger = None
            self._closed = True


class PoseEstimator(object):
    """YOLO26n-Pose TensorRT inference with box/keypoint coordinate mapping."""

    OUTPUT_COLUMNS = 56

    def __init__(self, engine_path, confidence_threshold=0.15,
                 nms_threshold=0.5):
        np = _numpy()
        for name, value in (("confidence_threshold", confidence_threshold),
                            ("nms_threshold", nms_threshold)):
            if (isinstance(value, bool) or not isinstance(value, (int, float)) or
                    not 0.0 <= float(value) <= 1.0):
                raise ValueError("{} must be between 0 and 1".format(name))
        self.confidence_threshold = float(confidence_threshold)
        self.nms_threshold = float(nms_threshold)
        self._cv2 = _opencv()
        self._np = np
        self._engine = TensorRTSession(engine_path)
        batch, channels, height, width = self._engine.input_shape
        if channels != 3:
            self._engine.close()
            raise RuntimeError("YOLO pose engine must have three RGB input channels")
        self.input_height = height
        self.input_width = width
        self._input = self._engine.input_buffer
        self._canvas = np.empty((height, width, 3), dtype=np.uint8)
        self._resized = None
        self._resized_shape = None
        self._frame_size = None
        self._scale = 1.0
        self._left = 0
        self._top = 0
        self._lock = threading.RLock()

    def detect(self, frame):
        """Detect people in one BGR frame.

        Each result contains a float ``box`` in source-image xyxy coordinates,
        a detector ``confidence`` and 17 ``keypoints`` with source-image xy,
        followed by the model's keypoint confidence.
        """
        np = self._np
        cv2 = self._cv2
        image = np.asarray(frame)
        if image.ndim != 3 or image.shape[2] != 3 or image.dtype != np.uint8:
            raise ValueError("frame must be a uint8 BGR image with shape HxWx3")
        source_height, source_width = image.shape[:2]
        if source_height < 1 or source_width < 1:
            raise ValueError("frame dimensions must be positive")
        with self._lock:
            scale, resized_width, resized_height, left, top = _letterbox_geometry(
                source_height, source_width, self.input_height, self.input_width)
            resized_shape = (resized_height, resized_width, 3)
            if self._resized_shape != resized_shape:
                self._resized = np.empty(resized_shape, dtype=np.uint8)
                self._resized_shape = resized_shape
            cv2.resize(image, (resized_width, resized_height), dst=self._resized,
                       interpolation=cv2.INTER_LINEAR)
            self._canvas.fill(114)
            self._canvas[top:top + resized_height,
                         left:left + resized_width] = self._resized[:, :, ::-1]
            for channel in range(3):
                np.divide(self._canvas[:, :, channel], np.float32(255.0),
                          out=self._input[0, channel], casting="unsafe")
            self._frame_size = (source_width, source_height)
            self._scale = scale
            self._left = left
            self._top = top
            return self._engine.infer(self._input, self._decode_output)

    __call__ = detect

    def _decode_output(self, output):
        np = self._np
        cv2 = self._cv2
        prediction = np.asarray(output, dtype=np.float32)
        while prediction.ndim > 2 and prediction.shape[0] == 1:
            prediction = prediction[0]
        if prediction.ndim != 2:
            raise RuntimeError("Unexpected YOLO output rank {}".format(
                prediction.ndim))
        if prediction.shape[0] == self.OUTPUT_COLUMNS:
            prediction = prediction.T
        elif prediction.shape[1] != self.OUTPUT_COLUMNS:
            raise RuntimeError(
                "Expected YOLO pose output with 56 columns, found {}".format(
                    prediction.shape)
            )
        if not np.isfinite(prediction).all():
            raise RuntimeError("YOLO pose output contains non-finite values")
        if prediction.shape[1] != self.OUTPUT_COLUMNS:
            raise RuntimeError("YOLO pose output has an unsupported layout")

        selected = prediction[:, 4] >= self.confidence_threshold
        selected &= prediction[:, 2] > 0.0
        selected &= prediction[:, 3] > 0.0
        rows = prediction[selected]
        if rows.shape[0] == 0:
            return []

        centers = rows[:, 0:2]
        half_sizes = rows[:, 2:4] * np.float32(0.5)
        xyxy = np.empty((rows.shape[0], 4), dtype=np.float32)
        xyxy[:, 0:2] = centers - half_sizes
        xyxy[:, 2:4] = centers + half_sizes
        boxes = [[float(row[0]), float(row[1]),
                  float(row[2] - row[0]), float(row[3] - row[1])]
                 for row in xyxy]
        scores = rows[:, 4].astype(float).tolist()
        keep = cv2.dnn.NMSBoxes(boxes, scores, self.confidence_threshold,
                                self.nms_threshold)
        if keep is None or len(keep) == 0:
            return []
        keep = np.asarray(keep).reshape(-1).astype(np.int64).tolist()
        source_width, source_height = self._frame_size
        detections = []
        for index in keep:
            row = rows[index]
            box = xyxy[index].astype(np.float64)
            box[0::2] = (box[0::2] - self._left) / self._scale
            box[1::2] = (box[1::2] - self._top) / self._scale
            box[0::2] = np.clip(box[0::2], 0.0, float(source_width))
            box[1::2] = np.clip(box[1::2], 0.0, float(source_height))
            if box[2] <= box[0] or box[3] <= box[1]:
                continue
            keypoints = row[5:].reshape((17, 3)).astype(np.float64)
            keypoints[:, 0] = np.clip(
                (keypoints[:, 0] - self._left) / self._scale,
                0.0, float(source_width))
            keypoints[:, 1] = np.clip(
                (keypoints[:, 1] - self._top) / self._scale,
                0.0, float(source_height))
            detections.append({
                "box": [float(value) for value in box],
                "confidence": float(row[4]),
                "keypoints": keypoints.tolist(),
            })
        detections.sort(key=lambda item: item["confidence"], reverse=True)
        return detections

    def close(self):
        self._engine.close()

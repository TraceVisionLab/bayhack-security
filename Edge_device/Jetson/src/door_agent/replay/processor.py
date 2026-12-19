"""Coordinate bounded file replay, pose inference and door direction analysis.

This offline coordinator only produces direction candidates. It does not run
OSNet, call the backend, or create original/annotated event media.
"""
from collections import Counter
from math import ceil, isfinite
from queue import Empty
import threading
import time

from door_agent.sources.frame_queue import LatestFrameQueue, QueueClosed
from door_agent.sources.video_file import VideoFileSource
from door_agent.vision.direction import movement_events
from door_agent.vision.inference import PoseEstimator
from door_agent.vision.tracker import IoUTracker


DEFAULT_MAX_INFERENCE_FPS = 10.0
DEFAULT_INFERENCE_QUEUE_CAPACITY = 2


def _monotonic_ns():
    """Return monotonic nanoseconds while remaining compatible with Python 3.6."""
    clock_ns = getattr(time, "monotonic_ns", None)
    if clock_ns is not None:
        return clock_ns()
    return int(time.monotonic() * 1000000000.0)


def _percentile(values, fraction):
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, int(ceil(fraction * len(ordered))) - 1))
    return round(float(ordered[index]), 3)


def _latency_summary(values):
    return {
        "count": len(values),
        "p50_ms": _percentile(values, 0.50),
        "p95_ms": _percentile(values, 0.95),
        "max_ms": round(max(values), 3) if values else None,
    }


class DoorReplayProcessor(object):
    """Run a file as a bounded stream and collect candidate door movements.

    ``pose_estimator`` must be a PoseEstimator instance or a test double with
    ``detect(bgr_frame)``. The object is injected so this coordinator can be
    checked without creating a CUDA context. ``tracker`` defaults to the
    project's IoUTracker.

    ``record_callback`` receives every decoded FramePacket synchronously. The
    callback owns any recording work and should use packet.pts_ms to preserve
    source timing. Inference may skip frames due to queue pressure or the
    configured inference rate limit.
    """

    def __init__(self, pose_estimator, tracker=None,
                 max_inference_fps=DEFAULT_MAX_INFERENCE_FPS,
                 queue_capacity=DEFAULT_INFERENCE_QUEUE_CAPACITY,
                 source_factory=None):
        if pose_estimator is None:
            raise ValueError("pose_estimator is required")
        if (not callable(getattr(pose_estimator, "detect", None)) and
                not callable(pose_estimator)):
            raise TypeError("pose_estimator must provide detect(frame) or be callable")
        if (isinstance(max_inference_fps, bool) or
                not isinstance(max_inference_fps, (int, float)) or
                not isfinite(float(max_inference_fps)) or
                not 0.0 < float(max_inference_fps) <= DEFAULT_MAX_INFERENCE_FPS):
            raise ValueError("max_inference_fps must be greater than 0 and at most 10")
        if tracker is not None and not callable(getattr(tracker, "update", None)):
            raise TypeError("tracker must provide update(detections, time_ms)")
        self.pose_estimator = pose_estimator
        self.tracker = tracker if tracker is not None else IoUTracker()
        self.max_inference_fps = float(max_inference_fps)
        self.queue_capacity = queue_capacity
        self.source_factory = source_factory or VideoFileSource

    @classmethod
    def from_engine(cls, engine_path, **kwargs):
        """Construct the supplied TensorRT PoseEstimator for target-device use."""
        return cls(PoseEstimator(engine_path), **kwargs)

    def run(self, video_path, start_utc, record_callback,
            entry_direction=None, calibrated=False, realtime=True,
            playback_rate=1.0, direction_settings=None, stop_event=None):
        """Replay a video and return counts, queue stats, candidates and diagnostics.

        ``calibrated`` defaults false. A calibrated run must also supply the
        physically checked entry direction (``ltr`` or ``rtl``). When direction
        is uncalibrated, the direction module is still called with calibrated
        explicitly false and it returns no in/out candidates.
        """
        if not callable(record_callback):
            raise TypeError("record_callback must be callable")
        if not isinstance(calibrated, bool):
            raise ValueError("calibrated must be an explicit boolean")
        if entry_direction not in (None, "ltr", "rtl"):
            raise ValueError("entry_direction must be ltr, rtl or None")
        if calibrated and entry_direction is None:
            raise ValueError("a calibrated run requires entry_direction")

        reset = getattr(self.tracker, "reset", None)
        if callable(reset):
            reset()

        queue = LatestFrameQueue(self.queue_capacity)
        source = self.source_factory(
            video_path,
            start_utc,
            realtime=realtime,
            playback_rate=playback_rate,
        )
        state = {
            "rows": [],
            "inference_attempts": 0,
            "inference_count": 0,
            "track_update_count": 0,
            "rate_limited_frames": 0,
            "inference_errors": Counter(),
            "tracker_errors": Counter(),
            "pose_latency_ms": [],
            "tracking_latency_ms": [],
            "last_inference_pts_ms": None,
            "ambiguous_assignments": 0,
            "retired_track_count": 0,
        }
        recording_callback_count = [0]
        source_dimensions = [None, None]
        worker_exception = []
        producer_exception = []
        minimum_interval_ms = 1000.0 / self.max_inference_fps

        def _record_every_frame(packet):
            recording_callback_count[0] += 1
            image_shape = getattr(packet.image, "shape", None)
            if image_shape is not None and len(image_shape) >= 2:
                source_dimensions[0] = int(image_shape[1])
                source_dimensions[1] = int(image_shape[0])
            record_callback(packet)

        def _detect(image):
            detect = getattr(self.pose_estimator, "detect", None)
            if callable(detect):
                return detect(image)
            return self.pose_estimator(image)

        def _inference_loop():
            while True:
                try:
                    packet = queue.get_latest(timeout=0.1)
                except Empty:
                    continue
                except QueueClosed:
                    return

                previous_pts = state["last_inference_pts_ms"]
                if (previous_pts is not None and
                        packet.pts_ms - previous_pts + 1e-6 < minimum_interval_ms):
                    state["rate_limited_frames"] += 1
                    continue

                state["last_inference_pts_ms"] = packet.pts_ms
                state["inference_attempts"] += 1
                call_started_ns = _monotonic_ns()
                try:
                    detections = _detect(packet.image)
                except Exception as exc:
                    state["inference_errors"][type(exc).__name__] += 1
                    continue
                pose_elapsed_ms = (_monotonic_ns() - call_started_ns) / 1000000.0
                state["pose_latency_ms"].append(pose_elapsed_ms)
                state["inference_count"] += 1

                tracking_started_ns = _monotonic_ns()
                try:
                    tracked = self.tracker.update(detections, packet.pts_ms)
                except Exception as exc:
                    state["tracker_errors"][type(exc).__name__] += 1
                    continue
                state["tracking_latency_ms"].append(
                    (_monotonic_ns() - tracking_started_ns) / 1000000.0)
                state["track_update_count"] += 1
                state["ambiguous_assignments"] += int(
                    tracked.get("ambiguous_assignments", 0))
                state["retired_track_count"] += len(
                    tracked.get("retired_track_ids", []))

                image_shape = getattr(packet.image, "shape", None)
                if image_shape is None or len(image_shape) < 2:
                    state["tracker_errors"]["InvalidFrameShape"] += 1
                    continue
                state["rows"].append({
                    "time_ms": float(packet.pts_ms),
                    "source_frame_index": int(packet.sequence),
                    "width": int(image_shape[1]),
                    "height": int(image_shape[0]),
                    "people": tracked.get("people", []),
                })

        def _inference_worker():
            try:
                _inference_loop()
            except Exception as exc:
                worker_exception.append(exc)

        worker = threading.Thread(
            target=_inference_worker,
            name="door-pose-replay",
        )
        worker.daemon = False
        worker.start()
        try:
            source.run(_record_every_frame, queue, stop_event=stop_event)
        except Exception as exc:
            producer_exception.append(exc)
        finally:
            queue.close()
            worker.join()
            close = getattr(source, "close", None)
            if callable(close):
                close()

        if producer_exception:
            raise producer_exception[0]
        if worker_exception:
            raise worker_exception[0]

        decoded_frame_count = int(
            getattr(source, "frames_read", recording_callback_count[0]))
        if decoded_frame_count < recording_callback_count[0]:
            decoded_frame_count = recording_callback_count[0]

        direction_diagnostics = []
        direction_candidates = []
        width = source_dimensions[0]
        if width and state["rows"]:
            # ltr only serves as an inert placeholder when calibrated is false.
            # The explicit false flag prevents direction labels from being emitted.
            direction_for_call = entry_direction or "ltr"
            direction_candidates, direction_diagnostics = movement_events(
                state["rows"],
                width,
                direction_for_call,
                calibrated=calibrated,
                settings=direction_settings,
            )
            direction_candidates = [dict(event, status="candidate")
                                    for event in direction_candidates]

        queue_stats = queue.stats()
        errors = {
            "pose": dict(state["inference_errors"]),
            "tracker": dict(state["tracker_errors"]),
        }
        diagnostics = {
            "calibrated": calibrated,
            "entry_direction": entry_direction,
            "direction_by_track": direction_diagnostics,
            "inference_attempt_count": state["inference_attempts"],
            "successful_pose_inference_count": state["inference_count"],
            "successful_track_update_count": state["track_update_count"],
            "rate_limited_frame_count": state["rate_limited_frames"],
            "ambiguous_assignment_count": state["ambiguous_assignments"],
            "retired_track_count": state["retired_track_count"],
            "errors_by_stage": errors,
            "pose_latency": _latency_summary(state["pose_latency_ms"]),
            "tracking_latency": _latency_summary(state["tracking_latency_ms"]),
            "identity_features_generated": False,
            "event_media_generated": False,
            "backend_calls": 0,
        }
        if not state["rows"]:
            diagnostics["direction_status"] = "no_pose_observations"
        elif not calibrated:
            diagnostics["direction_status"] = "direction_not_calibrated"
        else:
            diagnostics["direction_status"] = "candidate_analysis_complete"

        return {
            "decoded_frame_count": decoded_frame_count,
            "recording_callback_frame_count": recording_callback_count[0],
            "inference_count": state["inference_count"],
            "inference_attempt_count": state["inference_attempts"],
            "queue_stats": queue_stats,
            "candidate_direction_events": direction_candidates,
            "diagnostics": diagnostics,
        }

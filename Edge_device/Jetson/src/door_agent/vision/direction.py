"""Calibrated horizontal movement events for the Nano door camera.

The caller must only provide boxes from real detector observations. Predicted
tracker boxes are deliberately excluded.
"""

from collections import defaultdict
from statistics import median
import math


DEFAULT_SETTINGS = {
    "smooth_window_ms": 200,
    "minimum_samples": 3,
    "stable_ms": 200,
    "max_gap_ms": 500,
    "minimum_displacement_ratio": 0.08,
}


def movement_events(rows, width, entry_direction, calibrated, settings=None):
    """Return reliable in/out segments and per-track diagnostics.

    Rows contain time_ms, source_frame_index, and people. Each person requires
    track_id and a source-coordinate xyxy box. A row can mark a predicted box
    with observed=False, which is ignored.
    """
    if not isinstance(calibrated, bool):
        raise ValueError("calibrated must be a boolean")
    if entry_direction not in ("ltr", "rtl"):
        raise ValueError("entry_direction must be ltr or rtl")
    if isinstance(width, bool) or not isinstance(width, (int, float)) or width <= 0:
        raise ValueError("width must be positive")

    cfg = dict(DEFAULT_SETTINGS)
    if settings:
        for key, value in settings.items():
            if key not in cfg:
                raise ValueError("unknown direction setting {}".format(key))
            cfg[key] = value
    if (cfg["minimum_samples"] < 3 or cfg["smooth_window_ms"] < 0 or
            cfg["stable_ms"] < 200 or cfg["max_gap_ms"] <= 0 or
            not 0 < cfg["minimum_displacement_ratio"] <= 1):
        raise ValueError("direction settings violate the calibrated minimums")

    tracks = defaultdict(list)
    for row in rows:
        time_ms = row.get("time_ms")
        frame_index = row.get("source_frame_index")
        if isinstance(time_ms, bool) or not isinstance(time_ms, (int, float)):
            raise ValueError("each row needs a numeric source time_ms")
        if isinstance(frame_index, bool) or not isinstance(frame_index, int):
            raise ValueError("each row needs an integer source_frame_index")
        for person in row.get("people", []):
            if person.get("observed", True) is not True:
                continue
            track_id = person.get("track_id")
            box = person.get("box")
            if not isinstance(track_id, (str, int)) or not isinstance(box, (list, tuple)) or len(box) < 4:
                continue
            try:
                x1, y1, x2, y2 = [float(item) for item in box[:4]]
            except (TypeError, ValueError):
                continue
            if not all(math.isfinite(item) for item in (x1, y1, x2, y2)):
                continue
            if x2 <= x1 or y2 <= y1:
                continue
            tracks[str(track_id)].append({
                "time_ms": float(time_ms),
                "frame_index": frame_index,
                "x": ((x1 + x2) / 2.0) / float(width),
            })

    events = []
    diagnostics = []
    for track_id in sorted(tracks):
        points = sorted(tracks[track_id], key=lambda item: item["time_ms"])
        for index in range(1, len(points)):
            if points[index]["time_ms"] <= points[index - 1]["time_ms"]:
                raise ValueError("track observations must have increasing source times")
        if not calibrated:
            diagnostics.append({
                "track_id": track_id,
                "status": "direction_not_calibrated",
                "observation_count": len(points),
            })
            continue
        chunks = [[]]
        for point in points:
            if chunks[-1] and point["time_ms"] - chunks[-1][-1]["time_ms"] > cfg["max_gap_ms"]:
                chunks.append([])
            chunks[-1].append(point)

        track_event_count = 0
        for chunk in chunks:
            smoothed = []
            left = 0
            right = 0
            for index, point in enumerate(chunk):
                while (point["time_ms"] - chunk[left]["time_ms"] >
                       cfg["smooth_window_ms"]):
                    left += 1
                while (right + 1 < len(chunk) and
                       chunk[right + 1]["time_ms"] - point["time_ms"] <=
                       cfg["smooth_window_ms"]):
                    right += 1
                smoothed.append({
                    "time_ms": point["time_ms"],
                    "frame_index": point["frame_index"],
                    "x": median(item["x"] for item in chunk[left:right + 1]),
                })

            def supported(start, end):
                return (end - start + 1 >= cfg["minimum_samples"] and
                        smoothed[end]["time_ms"] - smoothed[start]["time_ms"] >=
                        cfg["stable_ms"])

            pivot = 0
            peak = 0
            sign = 0
            segments = []
            for index, point in enumerate(smoothed):
                if sign == 0:
                    dx = point["x"] - smoothed[pivot]["x"]
                    if (abs(dx) >= cfg["minimum_displacement_ratio"] and
                            supported(pivot, index)):
                        sign = 1 if dx > 0 else -1
                        peak = index
                elif sign * (point["x"] - smoothed[peak]["x"]) >= 0:
                    peak = index
                elif (sign * (smoothed[peak]["x"] - point["x"]) >=
                      cfg["minimum_displacement_ratio"] and supported(peak, index)):
                    segments.append((pivot, peak, sign))
                    pivot = peak
                    peak = index
                    sign = -sign
            if sign and supported(pivot, peak):
                segments.append((pivot, peak, sign))

            for start_index, end_index, direction_sign in segments:
                start = smoothed[start_index]
                end = smoothed[end_index]
                left_to_right = direction_sign > 0
                entering = left_to_right if entry_direction == "ltr" else not left_to_right
                events.append({
                    "track_id": track_id,
                    "action": "in" if entering else "out",
                    "direction": "left_to_right" if left_to_right else "right_to_left",
                    "started_at_ms": int(round(start["time_ms"])),
                    "ended_at_ms": int(round(end["time_ms"])),
                    "start_x_ratio": round(start["x"], 5),
                    "end_x_ratio": round(end["x"], 5),
                    "displacement_ratio": round(end["x"] - start["x"], 5),
                    "observation_count": end_index - start_index + 1,
                    "source_frame_indices": [start["frame_index"], end["frame_index"]],
                })
                track_event_count += 1
        diagnostics.append({
            "track_id": track_id,
            "status": ("horizontal_movement_observed" if track_event_count
                       else "no_reliable_horizontal_movement"),
            "observation_count": len(points),
            "event_count": track_event_count,
        })

    events.sort(key=lambda item: (item["started_at_ms"], item["track_id"]))
    return events, diagnostics

"""Conservative IoU and motion tracker for detector observations.

The tracker never emits predicted boxes as observations. When assignment is
ambiguous or a track disappears for too long, the local track is retired so
that downstream identity binding cannot silently continue across uncertainty.
"""

import math


def _area(box):
    return max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])


def intersection_over_union(first, second):
    x1 = max(first[0], second[0])
    y1 = max(first[1], second[1])
    x2 = min(first[2], second[2])
    y2 = min(first[3], second[3])
    intersection = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    union = _area(first) + _area(second) - intersection
    return intersection / union if union > 0 else 0.0


def _center(box):
    return ((box[0] + box[2]) * 0.5, (box[1] + box[3]) * 0.5)


class _Track(object):
    def __init__(self, track_id, detection, time_ms):
        self.track_id = track_id
        self.box = list(detection["box"])
        self.confidence = float(detection["confidence"])
        self.keypoints = detection.get("keypoints")
        self.time_ms = float(time_ms)
        self.center = _center(self.box)
        self.velocity = (0.0, 0.0)
        self.hits = 1

    def predicted_box(self, time_ms):
        elapsed = max(0.0, float(time_ms) - self.time_ms)
        dx = self.velocity[0] * elapsed
        dy = self.velocity[1] * elapsed
        return [self.box[0] + dx, self.box[1] + dy,
                self.box[2] + dx, self.box[3] + dy]


class IoUTracker(object):
    """Track detections using IoU and bounded center motion.

    Tracks are local to one camera stream. They are never person IDs and must
    never be placed in backend human_id fields.
    """

    def __init__(self, max_gap_ms=500, minimum_iou=0.10,
                 maximum_center_ratio=0.65, ambiguity_margin=0.06,
                 maximum_tracks=32):
        for name, value in (("max_gap_ms", max_gap_ms),
                            ("maximum_tracks", maximum_tracks)):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError("{} must be a positive integer".format(name))
        for name, value in (("minimum_iou", minimum_iou),
                            ("maximum_center_ratio", maximum_center_ratio),
                            ("ambiguity_margin", ambiguity_margin)):
            if (isinstance(value, bool) or not isinstance(value, (int, float)) or
                    not math.isfinite(float(value)) or value < 0):
                raise ValueError("{} must be a finite nonnegative number".format(name))
        if minimum_iou > 1.0 or maximum_center_ratio > 2.0:
            raise ValueError("tracker thresholds are outside supported ranges")
        self.max_gap_ms = max_gap_ms
        self.minimum_iou = float(minimum_iou)
        self.maximum_center_ratio = float(maximum_center_ratio)
        self.ambiguity_margin = float(ambiguity_margin)
        self.maximum_tracks = maximum_tracks
        self._tracks = {}
        self._next_track_id = 1
        self._last_time_ms = None

    def reset(self):
        self._tracks.clear()
        self._last_time_ms = None

    def update(self, detections, time_ms):
        """Update from one source-time detector result.

        Returns a dictionary with observed people, retired local track IDs and
        the number of ambiguous assignments rejected in this frame.
        """
        if (isinstance(time_ms, bool) or not isinstance(time_ms, (int, float)) or
                not math.isfinite(float(time_ms))):
            raise ValueError("time_ms must be a finite source timestamp")
        time_ms = float(time_ms)
        if self._last_time_ms is not None and time_ms <= self._last_time_ms:
            raise ValueError("tracker source timestamps must strictly increase")
        self._last_time_ms = time_ms

        valid = []
        for detection in detections:
            if not isinstance(detection, dict):
                continue
            box = detection.get("box")
            confidence = detection.get("confidence")
            if not isinstance(box, (tuple, list)) or len(box) != 4:
                continue
            try:
                clean_box = [float(value) for value in box]
                clean_confidence = float(confidence)
            except (TypeError, ValueError):
                continue
            if (not all(math.isfinite(value) for value in clean_box) or
                    not math.isfinite(clean_confidence) or
                    clean_box[2] <= clean_box[0] or clean_box[3] <= clean_box[1]):
                continue
            item = dict(detection)
            item["box"] = clean_box
            item["confidence"] = clean_confidence
            valid.append(item)

        retired = []
        for track_id in list(self._tracks):
            if time_ms - self._tracks[track_id].time_ms > self.max_gap_ms:
                retired.append(track_id)
                del self._tracks[track_id]

        candidates = []
        by_track = {}
        by_detection = {}
        for track_id, track in self._tracks.items():
            predicted = track.predicted_box(time_ms)
            predicted_center = _center(predicted)
            diagonal = max(1.0, math.hypot(
                predicted[2] - predicted[0], predicted[3] - predicted[1]))
            track_candidates = []
            for detection_index, detection in enumerate(valid):
                overlap = intersection_over_union(predicted, detection["box"])
                observed_center = _center(detection["box"])
                distance = math.hypot(
                    observed_center[0] - predicted_center[0],
                    observed_center[1] - predicted_center[1]) / diagonal
                if overlap < self.minimum_iou and distance > self.maximum_center_ratio:
                    continue
                score = 0.70 * overlap + 0.30 * max(
                    0.0, 1.0 - distance / max(self.maximum_center_ratio, 1e-6))
                pair = (score, track_id, detection_index)
                candidates.append(pair)
                track_candidates.append(pair)
                by_detection.setdefault(detection_index, []).append(pair)
            by_track[track_id] = sorted(track_candidates, reverse=True)

        ambiguous_tracks = set()
        ambiguous_detections = set()
        for track_id, options in by_track.items():
            if len(options) >= 2 and options[0][0] - options[1][0] < self.ambiguity_margin:
                ambiguous_tracks.add(track_id)
                ambiguous_detections.add(options[0][2])
                ambiguous_detections.add(options[1][2])
        for detection_index, options in by_detection.items():
            ordered = sorted(options, reverse=True)
            if len(ordered) >= 2 and ordered[0][0] - ordered[1][0] < self.ambiguity_margin:
                ambiguous_tracks.add(ordered[0][1])
                ambiguous_tracks.add(ordered[1][1])
                ambiguous_detections.add(detection_index)

        for track_id in ambiguous_tracks:
            if track_id in self._tracks:
                retired.append(track_id)
                del self._tracks[track_id]

        claimed_detections = set()
        claimed_tracks = set()
        assigned = {}
        for score, track_id, detection_index in sorted(candidates, reverse=True):
            if track_id in ambiguous_tracks or detection_index in ambiguous_detections:
                continue
            if track_id in claimed_tracks or detection_index in claimed_detections:
                continue
            claimed_tracks.add(track_id)
            claimed_detections.add(detection_index)
            assigned[detection_index] = track_id

        people = []
        for detection_index, detection in enumerate(valid):
            if detection_index in ambiguous_detections or detection_index not in assigned:
                track_id = self._new_track(detection, time_ms)
            else:
                track_id = assigned[detection_index]
                self._update_track(self._tracks[track_id], detection, time_ms)
            person = dict(detection)
            person["track_id"] = track_id
            person["observed"] = True
            people.append(person)

        while len(self._tracks) > self.maximum_tracks:
            oldest = min(self._tracks.values(), key=lambda track: track.time_ms)
            retired.append(oldest.track_id)
            del self._tracks[oldest.track_id]

        return {
            "people": people,
            "retired_track_ids": sorted(set(retired)),
            "ambiguous_assignments": len(ambiguous_tracks),
        }

    def _new_track(self, detection, time_ms):
        track_id = "T{}".format(self._next_track_id)
        self._next_track_id += 1
        self._tracks[track_id] = _Track(track_id, detection, time_ms)
        return track_id

    @staticmethod
    def _update_track(track, detection, time_ms):
        previous_center = track.center
        next_center = _center(detection["box"])
        elapsed = float(time_ms) - track.time_ms
        if elapsed > 0:
            measured = ((next_center[0] - previous_center[0]) / elapsed,
                        (next_center[1] - previous_center[1]) / elapsed)
            track.velocity = (
                0.5 * track.velocity[0] + 0.5 * measured[0],
                0.5 * track.velocity[1] + 0.5 * measured[1],
            )
        track.box = list(detection["box"])
        track.confidence = float(detection["confidence"])
        track.keypoints = detection.get("keypoints")
        track.center = next_center
        track.time_ms = float(time_ms)
        track.hits += 1

"""IoU tracker: ByteTrack-lite in the spirit of devkit pose/run.py.

High-confidence detections match first (IoU>=0.25), then low-confidence
ones (IoU>=0.15) against still-free tracks — mirroring the reference
two-stage matching without an external tracker dependency. Tracks are
kept for `lost_ms` after their last sighting; matching is greedy by IoU.
Predicted boxes are never used as keypoints: a person reappearing after a
gap gets matched by box IoU only if still tracked, otherwise a new id.
"""
import numpy as np


def _iou(a, b):
    def area(x):
        return max(0.0, x[2] - x[0]) * max(0.0, x[3] - x[1])

    common = area([max(a[0], b[0]), max(a[1], b[1]),
                   min(a[2], b[2]), min(a[3], b[3])])
    union = area(a) + area(b) - common
    return common / union if union > 0 else 0.0


class IoUTracker:
    def __init__(self, lost_ms=1200, high_iou=0.25, low_iou=0.15,
                 high_conf=0.25):
        self.lost_ms = lost_ms
        self.high_iou = high_iou
        self.low_iou = low_iou
        self.high_conf = high_conf
        self.tracks = {}  # id -> (last_ms, box)
        self.serial = 0

    def update(self, people, time_ms):
        self.tracks = {k: v for k, v in self.tracks.items()
                       if time_ms - v[0] <= self.lost_ms}
        free = set(self.tracks)
        order = sorted(range(len(people)),
                       key=lambda i: -people[i].get("score", 0.0))
        for i in order:
            person = people[i]
            thresh = self.high_iou if person.get("score", 0.0) >= self.high_conf \
                else self.low_iou
            best_id, best_iou = None, 0.0
            for tid in free:
                v = _iou(person["box"], self.tracks[tid][1])
                if v > best_iou:
                    best_iou, best_id = v, tid
            if best_id is not None and best_iou >= thresh:
                free.discard(best_id)
                tid = best_id
            else:
                self.serial += 1
                tid = f"T{self.serial}"
            self.tracks[tid] = (time_ms, person["box"])
            person["id"] = tid
            person["track_id"] = tid
        return people

"""Shelf calibration config: shelves with per-level polygons.

One shelf = one shelf_id with levels numbered bottom-up (1..N). Multiple
shelves may share a frame; they are maintained separately by the pipeline
(zone id encodes shelf:level internally, shelf_id is reported on the wire).
ROI rectangle input is converted to a single-level polygon shim so the
devkit run.py quick test keeps working, but real deployments must define
per-level polygons — a rectangle cannot assign levels.
"""
import json
from pathlib import Path

import cv2
import numpy as np


def _norm_polygon(poly):
    pts = np.asarray(poly, np.float32).reshape(-1, 2)
    if len(pts) < 3:
        raise ValueError(f"polygon needs >=3 points: {poly}")
    return [[float(x), float(y)] for x, y in pts]


class Calibration:
    def __init__(self, shelves):
        """shelves: list of dicts {id, levels:[{level, polygon}]}"""
        self.shelves = []
        for sh in shelves:
            levels = [{"level": int(lv["level"]),
                       "polygon": _norm_polygon(lv["polygon"])}
                      for lv in sorted(sh["levels"], key=lambda x: x["level"])]
            self.shelves.append({"id": sh["id"], "levels": levels})

    @classmethod
    def from_yaml(cls, path):
        import yaml
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        return cls(data["shelves"])

    @classmethod
    def from_json(cls, path):
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(data["shelves"])

    @classmethod
    def from_roi(cls, x1, y1, x2, y2):
        """Single anonymous shelf, one level=1 polygon from a rectangle."""
        return cls([{"id": "shelf", "levels": [
            {"level": 1, "polygon": [[x1, y1], [x2, y1], [x2, y2], [x1, y2]]}]}])

    def zones(self):
        """Flatten to detector zones: id '<shelf>:L<level>'."""
        out = []
        for sh in self.shelves:
            for lv in sh["levels"]:
                out.append({"id": f"{sh['id']}:L{lv['level']}",
                            "shelf_id": sh["id"], "level": lv["level"],
                            "polygon": lv["polygon"]})
        return out

    def level_of(self, zone_id):
        for z in self.zones():
            if z["id"] == zone_id:
                return z["shelf_id"], z["level"]
        return None, None

    def save(self, path):
        Path(path).write_text(json.dumps(
            {"shelves": self.shelves}, ensure_ascii=False, indent=2),
            encoding="utf-8")


def whole_shelf_polygon(zones):
    """Bounding quad of all level polygons of one shelf (for departure
    distance in detector). Zones of one shelf are contiguous; use convex
    hull expressed as polygon."""
    pts = np.concatenate([np.asarray(z["polygon"], np.float32) for z in zones])
    hull = cv2.convexHull(pts.reshape(-1, 1, 2)).reshape(-1, 2)
    return [[float(x), float(y)] for x, y in hull]

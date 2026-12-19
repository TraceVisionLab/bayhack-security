"""Application assembly: source -> pose -> tracker -> SessionMachine ->
enrich (reach anchors + layer vote) -> ReID exists -> evidence package ->
spool -> drain. Feed is never blocked by network: exists/upload happen on
session close, uploads drain in the spool worker.

Session-close handling: SessionMachine is streaming (update per row), but
enrich_sessions (reach/layer) works on the full row list of a session.
Rows are kept in a bounded in-memory ring (config max_rows). When the
machine closes sessions we process only newly closed ones by diffing ids
against those already handled.
"""
import logging
import time
from collections import deque
from datetime import timedelta

import numpy as np

from ..clock import file_stem, image_name
from .calibration import Calibration
from .detector import SessionMachine, SessionSettings, five_frames
from .reach import enrich_sessions
from .tracker import IoUTracker

log = logging.getLogger(__name__)


class ShelfPipeline:
    def __init__(self, cfg, pose, tracker=None):
        self.cfg = cfg
        self.pose = pose
        self.tracker = tracker or IoUTracker(
            lost_ms=cfg["tracking"]["lost_ms"])
        cal = cfg.get("_calibration")
        self.zones = cal.zones() if cal else []
        self.calibration: Calibration = cal
        settings = SessionSettings(**{
            k: cfg["interaction"][k] for k in (
                "wrist_confidence", "enter_ms", "max_start_gap_ms",
                "same_visit_gap_ms", "departure_ms", "missing_ms",
                "margin_px_at_720", "minimum_reach_motion_px_at_720",
                "minimum_observations", "departure_distance_px_at_720",
                "departure_body_width_ratio")})
        self.machine = SessionMachine(settings)
        infer_fps = cfg["inference"]["fps"]
        self.stride = max(1, int(round(25 / infer_fps)))  # refined per-source below
        self.rows = deque(maxlen=cfg["pipeline"]["max_rows"])
        self.frames = {}          # source_index -> frame record (bounded below)
        self._handled = set()
        self._frame_order = deque()
        self.stats = {"frames": 0, "inferred": 0, "infer_ms": [],
                      "sessions": 0}
        self.candidate_store = None  # set by app (needs frame images)

    # -- frame ingestion --------------------------------------------------
    def feed(self, frame):
        """Returns list of newly closed sessions (raw, unenriched)."""
        self.stats["frames"] += 1
        fps = getattr(frame, "_fps", 25.0)
        stride = max(1, int(round(fps / self.cfg["inference"]["fps"])))
        if frame.index % stride != 0:
            return []
        t0 = time.monotonic()
        people = self.pose.detect(frame.image)
        self.stats["infer_ms"].append((time.monotonic() - t0) * 1000.0)
        self.stats["inferred"] += 1
        self.tracker.update(people, frame.time_ms)
        rec = {
            "frame_id": f"f{frame.index:06d}",
            "source_index": frame.index,
            "time_ms": frame.time_ms,
            "utc": frame.utc,
            "width": frame.image.shape[1],
            "height": frame.image.shape[0],
            "registration_valid": True,
            "shelf_polygons": self.zones,
            "people": people,
            "image": frame.image,
        }
        self.rows.append(rec)
        self.frames[frame.index] = rec
        self._frame_order.append(frame.index)
        while len(self._frame_order) > self.cfg["pipeline"]["max_frames"]:
            old = self._frame_order.popleft()
            self.frames.pop(old, None)
        if self.candidate_store is not None:
            for p in people:
                self.candidate_store.maybe_add(frame.image, rec, p, people)
        self.machine.update(rec)
        return self._new_sessions()

    def _new_sessions(self):
        # Dedupe by object identity: SessionMachine assigns ids only in
        # finish(), so closed sessions have id=None during streaming and
        # an id-keyed set would re-report them after finish().
        fresh = [s for s in self.machine.sessions
                 if id(s) not in self._handled]
        for s in fresh:
            self._handled.add(id(s))
        return fresh

    def finish(self):
        if self.rows:
            self.machine.finish(self.rows[-1]["time_ms"])
        return self._new_sessions()

    # -- enrichment --------------------------------------------------------
    def enrich(self, sessions):
        rows = list(self.rows)
        if not rows or not sessions:
            return sessions
        params = self.cfg["algorithm_parameters"]
        return enrich_sessions(rows, sessions, parameters=params)

    # -- keyframe selection -------------------------------------------------
    def select_keyframes(self, session):
        """Map detector five_frames (fallbacks included) onto stored frame
        records, dedupe by source frame, keep <=5, strictly increasing."""
        rows = list(self.rows)
        if not rows:
            return []
        picks = five_frames(rows, session)
        out, seen_idx = [], set()
        for pick in picks:
            src_idx = rows[pick["source_frame_index"]]["source_index"]
            if src_idx in seen_idx:
                continue
            seen_idx.add(src_idx)
            rec = self.frames.get(src_idx)
            if rec is None:
                continue
            out.append({"frame": rec, "role": pick["role"],
                        "source_index": src_idx})
        out.sort(key=lambda k: k["frame"]["time_ms"])
        return out[:5]

    def window_frames(self, session):
        start_ms = session["start_ms"] - self.cfg["evidence"]["pre_ms"]
        end_ms = session["end_ms"] + self.cfg["evidence"]["post_ms"]
        frames = [r for r in self.rows
                  if start_ms <= r["time_ms"] <= end_ms]
        frames.sort(key=lambda r: r["source_index"])
        return frames

    def session_utc(self, session):
        """Absolute UTC bounds from stored frame records."""
        rows = list(self.rows)
        start_rec = self._rec_at(rows, session["start_ms"])
        end_rec = self._rec_at(rows, session["end_ms"])
        return start_rec["utc"], end_rec["utc"]

    @staticmethod
    def _rec_at(rows, time_ms):
        best = min(rows, key=lambda r: abs(r["time_ms"] - time_ms))
        return best

    def stats_summary(self):
        ms = self.stats["infer_ms"]
        return {
            "source_frames": self.stats["frames"],
            "inferred_frames": self.stats["inferred"],
            "infer_p50_ms": round(float(np.median(ms)), 1) if ms else None,
            "infer_p95_ms": round(float(np.percentile(ms, 95)), 1) if ms else None,
            "sessions_closed": self.stats["sessions"],
        }

"""Shelf-B agent entry point.

Usage:
  python -m shelf_agent.app --config config/default.yaml \
      --source file:/path/video.mp4 [--pace realtime|asap] [--loop] \
      [--drop-rate 0.1] [--roi x1 y1 x2 y2] [--once] [--no-upload]
  python -m shelf_agent.app --config config/default.yaml \
      --source mipi:/dev/video-camera0

Behaviour:
- Sources are interchangeable behind FrameSource; identical downstream.
- Sessions closed by the state machine are enriched (reach anchor, layer
  vote), checked against the backend (3-5 vectors + peers, NEVER enroll),
  packaged (original+annotated video, paired keyframes) and enqueued in
  the persistent spool. Upload draining never blocks capture.
- On exit, remaining sessions are finished and flushed.
"""
import argparse
import logging
import sys
import threading
import time
from pathlib import Path

import yaml

from .clock import file_stem, image_name
from .evidence.packager import EvidencePackager, build_manifest
from .identity.reid import (CandidateStore, build_exists_payload,
                            build_peers, select_vectors)
from .inference.encoder import load_encoder
from .inference.pose import load_pose
from .interaction.calibration import Calibration
from .interaction.pipeline import ShelfPipeline
from .sources.base import FrameSource
from .sources.file import FileSource
from .sources.mipi import MipiSource
from .upload.client import BackendError, EdgeClient
from .upload.spool import Spool

log = logging.getLogger("shelf_agent")


def load_config(path):
    cfg = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    root = Path(path).resolve().parent.parent  # edge-agent/
    for key in ("models_dir",):
        cfg["paths"][key] = str(root / cfg["paths"][key]) \
            if not Path(cfg["paths"][key]).is_absolute() else cfg["paths"][key]
    for group in ("pose", "reid"):
        for name, rel in cfg["paths"][group].items():
            cfg["paths"][group][name] = rel if Path(rel).is_absolute() \
                else str(root / rel)
    p = Path(cfg["paths"].get("calibration", ""))
    cfg["paths"]["calibration"] = str(p) if p.is_absolute() else str(root / p)
    cfg["paths"]["spool"] = str(root / cfg["paths"]["spool"]) \
        if not Path(cfg["paths"]["spool"]).is_absolute() else cfg["paths"]["spool"]
    cfg["_root"] = str(root)
    return cfg


def make_source(spec, cfg):
    kind, _, rest = spec.partition(":")
    kind = kind.strip().lower()
    rest = rest.strip()
    if kind == "file":
        fcfg = cfg["source"]["file"]
        src = FileSource(rest or fcfg["path"], pace=fcfg["pace"],
                         loop=fcfg["loop"], drop_rate=fcfg["drop_rate"])
        return src
    if kind == "mipi":
        mcfg = cfg["source"]["mipi"]
        return MipiSource(device=rest or mcfg["device"],
                          width=mcfg["width"], height=mcfg["height"],
                          fps=mcfg["fps"])
    if kind == "video":  # alias for CLI convenience
        return FileSource(rest, pace=cfg["source"]["file"]["pace"])
    raise ValueError(f"unknown source kind: {kind!r} (use file: or mipi:)")


class Runner:
    def __init__(self, cfg, no_upload=False):
        self.cfg = cfg
        self.no_upload = no_upload
        self.pose = load_pose(cfg["paths"]["pose"]["rknn"],
                              cfg["paths"]["pose"]["onnx"])
        self.encoder = None  # lazy: only needed at session close
        cal = None
        if Path(cfg["paths"]["calibration"]).exists():
            cal = Calibration.from_yaml(cfg["paths"]["calibration"])
        cfg["_calibration"] = cal
        self.pipeline = ShelfPipeline(cfg, self.pose)
        self.store = CandidateStore()
        self.pipeline.candidate_store = self.store
        self.spool = Spool(cfg["paths"]["spool"],
                           idempotency_enabled=cfg["upload"]["idempotency_enabled"])
        self.spool.recover()
        self.client = None if no_upload else EdgeClient(
            cfg["upload"]["base_url"], timeout=cfg["upload"]["timeout_s"],
            idempotency_enabled=cfg["upload"]["idempotency_enabled"])
        self.packager = EvidencePackager(cfg["paths"]["spool"])
        self._stop = threading.Event()
        self._job_seq = 0

    # -- identity ----------------------------------------------------------
    def get_encoder(self):
        if self.encoder is None:
            self.encoder = load_encoder(self.cfg["paths"]["reid"]["rknn"],
                                        self.cfg["paths"]["reid"]["onnx"])
        return self.encoder

    def lookup_identity(self, session):
        """Returns (human_id or None, detail dict). Never enrolls."""
        if self.client is None:
            return None, {"skipped": "no_upload"}
        tid = session.get("person_id")
        cands = self.store.by_track.get(tid, [])
        # only candidates inside the session window, continuous segment
        cands = [c for c in cands
                 if session["start_ms"] <= c["time_ms"] <= session["end_ms"]]
        if len(cands) < 3:
            return None, {"reason": "insufficient_vectors", "count": len(cands)}
        try:
            encoder = self.get_encoder()
            vectors, chosen = select_vectors(encoder, cands)
        except Exception as e:  # noqa: BLE001
            log.warning("reid encode failed: %s", e)
            return None, {"reason": "encode_failed", "error": str(e)[:200]}
        if len(vectors) < 3:
            return None, {"reason": "insufficient_consistent_vectors"}
        frames_by_index = self.pipeline.frames
        peers = build_peers(encoder, chosen, frames_by_index)
        start_utc, end_utc = self.pipeline.session_utc(session)
        payload = build_exists_payload(
            self.cfg["device"]["camera_id"], start_utc, end_utc,
            vectors, chosen, peers)
        try:
            resp = self.client.exists(
                payload, retries=self.cfg["identity"]["retry_exists"])
        except BackendError as e:
            log.warning("exists failed (%s); sealing as unknown", e)
            return None, {"reason": "exists_failed", "error": str(e)[:200]}
        if resp.get("exists") and resp.get("decision") == "matched":
            return resp.get("human_id"), {"decision": "matched",
                                          "similarity": resp.get("similarity")}
        return None, {"decision": resp.get("decision"),
                      "similarity": resp.get("similarity")}

    # -- session handling ----------------------------------------------------
    def handle_sessions(self, raw_sessions, source):
        if not raw_sessions:
            return
        sessions = self.pipeline.enrich(list(raw_sessions))
        for session in sessions:
            self.pipeline.stats["sessions"] += 1
            try:
                self._handle_one(session, source)
            except Exception as e:  # noqa: BLE001 - one bad session must not stop capture
                log.exception("session handling failed: %s", e)

    def _handle_one(self, session, source):
        cfg = self.cfg
        human_id, detail = self.lookup_identity(session)
        frames = self.pipeline.window_frames(session)
        if not frames:
            log.warning("session %s has no frames in window; skipped", session.get("id"))
            return
        keyframes = self.pipeline.select_keyframes(session)
        rec_start = frames[0]["utc"]
        rec_end = frames[-1]["utc"]
        ev_start, ev_end = self.pipeline.session_utc(session)
        layer = session.get("shelf_level")
        zone_id = session.get("region_id")
        shelf_id, zone_level = (self.pipeline.calibration.level_of(zone_id)
                                if zone_id and self.pipeline.calibration else (None, None))
        if shelf_id is None and self.pipeline.calibration:
            # Layer vote failed, but the whole-shelf wrist trigger still
            # identifies the shelf. Report the shelf, level stays -1.
            triggers = session.get("wrist_trigger_regions") or []
            for tz in triggers:
                sid, _ = self.pipeline.calibration.level_of(tz)
                if sid:
                    shelf_id = sid
                    break
        log.info("session enrich: reach=%s level=%s region=%s triggers=%s votes=%s",
                 bool(session.get("reach_anchor")), layer, zone_id,
                 session.get("wrist_trigger_regions"),
                 (session.get("layer_evidence") or {}).get("votes"))
        reasons = []
        if layer is None:
            levels = -1
            reasons.append("level_unknown")
        else:
            levels = int(layer)
        if shelf_id is None:
            reasons.append("shelf_unknown")
        if session.get("boundary_uncertain"):
            reasons.append("interaction_uncertain")
        if not session.get("reach_anchor"):
            reasons.append("interaction_uncertain")
        kf_pairs = [(image_name(k["frame"]["utc"]), k["frame"]["utc"])
                    for k in keyframes]
        if len(kf_pairs) < 5:
            reasons.append("insufficient_frames")
        manifest = build_manifest(
            cfg["device"]["camera_id"], human_id,
            rec_start, rec_end, ev_start, ev_end,
            shelf_id, levels, kf_pairs, reasons)
        self._job_seq += 1
        job_id = f"job-{file_stem(rec_start)}-{self._job_seq:04d}"
        replay = None
        if getattr(source, "replay_path", None):
            replay = (source.replay_path,
                      getattr(source, "fps", cfg["evidence"]["video_fps"]))
            manifest["_replay"] = True
            manifest.pop("_replay")
        fps = replay[1] if replay else cfg["evidence"]["video_fps"]
        job_dir = self.packager.package(
            job_id, manifest, frames, keyframes,
            zones=self.pipeline.zones, human_id=human_id,
            target_track=session.get("person_id"), fps=fps, replay=replay)
        self.spool.enqueue(job_id)
        log.info("packaged %s session=%s human=%s detail=%s keyframes=%d",
                 job_dir, session.get("id"), human_id, detail, len(kf_pairs))

    # -- spool worker --------------------------------------------------------
    def _drain_loop(self):
        while not self._stop.is_set():
            if self.client is not None:
                try:
                    self.spool.drain_once(self.client)
                except Exception as e:  # noqa: BLE001
                    log.warning("drain error: %s", e)
            self._stop.wait(self.cfg["upload"]["drain_interval_s"])

    # -- main loop -------------------------------------------------------------
    def run(self, source):
        worker = None
        if self.client is not None:
            worker = threading.Thread(target=self._drain_loop,
                                      name="spool-drain", daemon=True)
            worker.start()
        try:
            for frame in source:
                frame._fps = getattr(source, "fps", 25.0) or 25.0
                closed = self.pipeline.feed(frame)
                if closed:
                    self.handle_sessions(closed, source)
                if self._stop.is_set():
                    break
        except KeyboardInterrupt:
            log.info("interrupted by user")
        finally:
            closed = self.pipeline.finish()
            if closed:
                self.handle_sessions(closed, source)
            self._stop.set()
            if worker is not None:
                worker.join(timeout=self.cfg["upload"]["timeout_s"] + 5)
                # final drain attempt for just-packaged jobs
                try:
                    self.spool.drain_once(self.client)
                except Exception as e:  # noqa: BLE001
                    log.warning("final drain failed: %s", e)
            source.close()
        log.info("stats: %s", self.pipeline.stats_summary())
        return self.pipeline.stats_summary()


def main(argv=None):
    ap = argparse.ArgumentParser(prog="shelf-agent")
    ap.add_argument("--config", default="config/default.yaml")
    ap.add_argument("--source", default=None,
                    help="file:/path/video.mp4 | file:/dir | mipi:/dev/video-camera0")
    ap.add_argument("--pace", choices=["realtime", "asap"], default=None)
    ap.add_argument("--loop", action="store_true")
    ap.add_argument("--drop-rate", type=float, default=None)
    ap.add_argument("--roi", type=int, nargs=4, metavar=("x1", "y1", "x2", "y2"),
                    default=None, help="quick-test single shelf rectangle (no levels)")
    ap.add_argument("--no-upload", action="store_true",
                    help="offline mode: package to spool only, never call backend")
    ap.add_argument("--once", action="store_true",
                    help="alias accepted for file replay scripts (same as default run)")
    args = ap.parse_args(argv)

    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    cfg = load_config(args.config)
    if args.roi:
        cfg["_calibration"] = Calibration.from_roi(*args.roi)
        cfg["_roi_only"] = True
    if args.pace:
        cfg["source"]["file"]["pace"] = args.pace
    if args.loop:
        cfg["source"]["file"]["loop"] = True
    if args.drop_rate is not None:
        cfg["source"]["file"]["drop_rate"] = args.drop_rate

    spec = args.source or f"{cfg['source']['kind']}:"
    source = make_source(spec, cfg)
    runner = Runner(cfg, no_upload=args.no_upload)
    if args.roi:  # Runner may have loaded file calibration; ROI wins
        runner.pipeline.calibration = cfg["_calibration"]
        runner.pipeline.zones = cfg["_calibration"].zones()
    stats = runner.run(source)
    print(stats)
    return 0


if __name__ == "__main__":
    sys.exit(main())

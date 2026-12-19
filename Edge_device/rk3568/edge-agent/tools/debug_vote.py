#!/usr/bin/env python3
"""Diagnose why operation_layer() yields no votes on a real video (read-only).

Runs OnnxPose on every 3rd frame in [t0,t1], follows one person, then replays
the palm_cues / first_reach / operation_layer logic with counters.
Usage: PYTHONPATH=src .venv/bin/python tools/debug_vote.py [--t0 4 --t1 10]
"""
import argparse
import sys
from collections import Counter
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from shelf_agent.inference.pose import OnnxPose  # noqa: E402
from shelf_agent.interaction.calibration import Calibration  # noqa: E402
from shelf_agent.interaction.detector import SessionMachine, SessionSettings  # noqa: E402
from shelf_agent.interaction.params import defaults  # noqa: E402
from shelf_agent.interaction.reach import first_reach, operation_layer, palm_cues  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", default=str(ROOT / "data/videos/interaction.mp4"))
    ap.add_argument("--model", default=str(ROOT / "models/yolo26n-pose.onnx"))
    ap.add_argument("--calib", default=str(ROOT / "config/shelf_calibration.yaml"))
    ap.add_argument("--t0", type=float, default=4.0)
    ap.add_argument("--t1", type=float, default=10.0)
    ap.add_argument("--stride", type=int, default=3)
    a = ap.parse_args()

    zones = Calibration.from_yaml(a.calib).zones()
    pose = OnnxPose(a.model)
    cap = cv2.VideoCapture(a.video)
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    W = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    cap.set(cv2.CAP_PROP_POS_FRAMES, int(a.t0 * fps) // a.stride * a.stride)
    idx = int(a.t0 * fps) // a.stride * a.stride
    print(f"video fps={fps:.2f} width={W} zones={[z['id'] for z in zones]}")

    # ---- 1. pose + simple tracking ----
    rows, prev = [], None
    n_nopeople = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        t = idx / fps
        if t > a.t1:
            break
        if idx % a.stride == 0:
            people = pose.detect(frame)
            if not people:
                n_nopeople += 1
            chosen = None
            if people:
                if prev is None:
                    chosen = max(people, key=lambda p: (p["box"][2] - p["box"][0]) * (p["box"][3] - p["box"][1]))
                else:
                    cx, cy = prev
                    chosen = min(people, key=lambda p: np.hypot((p["box"][0] + p["box"][2]) / 2 - cx,
                                                                (p["box"][1] + p["box"][3]) / 2 - cy))
                b = chosen["box"]
                prev = ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
            rows.append({"frame_id": f"f{idx:06d}", "source_index": idx, "time_ms": t * 1000.0,
                         "width": W, "height": frame.shape[0], "registration_valid": True,
                         "shelf_polygons": zones,
                         "people": [dict(chosen, id=0)] if chosen else [],
                         "n_all": len(people)})
        idx += 1
    cap.release()
    print(f"inferred {len(rows)} frames ({n_nopeople} with no person), t={rows[0]['time_ms']/1000:.2f}-{rows[-1]['time_ms']/1000:.2f}s")

    # ---- 2. cue pass rate with reason counters ----
    cfg = defaults()["hand_geometry"]
    scale = W / 720
    reasons = Counter()
    n_person = 0
    cue_frames = 0
    lens = []
    for r in rows:
        if not r["people"]:
            continue
        n_person += 1
        p = r["people"][0]
        height = max(1., p["box"][3] - p["box"][1])
        any_cue = False
        for hand, e, w in (("left", 7, 9), ("right", 8, 10)):
            el, wr = np.asarray(p["keypoints"][e], float), np.asarray(p["keypoints"][w], float)
            length = float(np.linalg.norm(wr[:2] - el[:2]))
            lens.append(length)
            if min(el[2], wr[2]) < cfg["joint_confidence"]:
                reasons[f"{hand}:low_conf(elbow<.35={el[2]<.35},wrist<.35={wr[2]<.35})"] += 1
            elif length < cfg["forearm_min_px_at_720"] * scale:
                reasons[f"{hand}:forearm_too_short"] += 1
            elif length > cfg["forearm_max_body_ratio"] * height:
                reasons[f"{hand}:forearm_too_long"] += 1
            else:
                reasons[f"{hand}:PASS"] += 1
                any_cue = True
        cue_frames += any_cue
        assert bool(palm_cues(r, p)) == any_cue, "replicated checks disagree with palm_cues"
    print(f"\n[cues] frames with person={n_person}/{len(rows)}; frames with any cue={cue_frames} "
          f"({100*cue_frames/max(1,n_person):.0f}%)")
    for k, v in sorted(reasons.items()):
        print(f"   {k}: {v}")
    if lens:
        print(f"   forearm length px: median={np.median(lens):.0f} min={min(lens):.0f} max={max(lens):.0f}; "
              f"allowed [{cfg['forearm_min_px_at_720']*scale:.0f}, {cfg['forearm_max_body_ratio']}*boxh]")

    # ---- 3. sessions + reach through the real code ----
    m = SessionMachine(SessionSettings())
    for r in rows:
        m.update(r)
    sessions = m.finish(rows[-1]["time_ms"])
    print(f"\n[sessions] {[(round(s['start_ms']), round(s['end_ms']), s['close_reason']) for s in sessions]}")
    if not sessions:
        sessions = [{"person_id": 0, "start_ms": 5800.0, "end_ms": 8600.0}]
        print("   none detected; using manual 5.8-8.6s")
    params = defaults()
    for s in sessions:
        reach = first_reach(rows, s, params["reach"])
        print(f"\n[session {s['start_ms']:.0f}-{s['end_ms']:.0f}ms] reach={reach}")
        if not reach:
            diagnose_reach(rows, s, params["reach"], scale)
            continue
        lv = operation_layer(rows, s, reach, params["layer_vote"])
        print(f"   operation_layer: eligible={lv['eligible_source_frames']} support={lv['supporting_source_frames']} votes={lv['votes']}")
        peak_table(rows, reach, params, zones)


def diagnose_reach(rows, s, cfg, scale):
    """Why first_reach returned None (replicates its gates, no thresholds changed)."""
    from shelf_agent.interaction.reach import reference_points
    for hand in ("left", "right"):
        samples = []
        for r in rows:
            if not s["start_ms"] <= r["time_ms"] <= s["end_ms"] or not r["people"]:
                continue
            for c in palm_cues(r, r["people"][0]):
                if c["hand"] == hand:
                    samples.append((r, c))
        print(f"   {hand}: cue samples in session={len(samples)} (need {cfg['minimum_samples']})")
        if len(samples) < cfg["minimum_samples"]:
            continue
        t = np.asarray([r["time_ms"] for r, _ in samples])
        print(f"     first cue {t[0]-s['start_ms']:.0f}ms after start (onset_tolerance {cfg['onset_tolerance_ms']}); "
              f"max gap {np.max(np.diff(t)):.0f}ms (limit {cfg['max_observation_gap_ms']})")
        pts = np.asarray([c["palm_estimate"] for _, c in samples])
        center = np.mean(np.concatenate([np.asarray(z["polygon"]) for z in samples[0][0]["shelf_polygons"]]), axis=0)
        d = center - pts[0]
        d /= np.linalg.norm(d)
        prog = (pts - pts[0]) @ d
        print(f"     progress toward shelf centroid: max={prog.max():.0f}px at {t[prog.argmax()]:.0f}ms (need >= {cfg['minimum_approach_px_at_720']*scale:.0f})")


def peak_table(rows, reach, params, zones):
    win = params["layer_vote"]["window_ms"]
    hand = reach["hand"]
    print(f"\n[peak] hand={hand} peak_ms={reach['peak_ms']:.0f} window=+-{win}ms")
    print(f"{'frame':>8} {'dt_ms':>6} {'eligible':>8} {'fits':<12} abstain_reason / uncertainty points")
    counts = Counter()
    votes = Counter()
    for r in rows:
        dt = r["time_ms"] - reach["peak_ms"]
        if abs(dt) > win:
            continue
        if not r["people"]:
            counts["no_person"] += 1
            print(f"{r['frame_id']:>8} {dt:6.0f} {'no':>8} {'-':<12} no person")
            continue
        cue = next((c for c in palm_cues(r, r["people"][0]) if c["hand"] == hand), None)
        if cue is None:
            counts["no_cue"] += 1
            print(f"{r['frame_id']:>8} {dt:6.0f} {'no':>8} {'-':<12} no cue")
            continue
        pts = [cue["uncertainty_segment"][0], cue["palm_estimate"], cue["uncertainty_segment"][1]]
        fits, per_point = [], []
        for z in zones:
            poly = np.asarray(z["polygon"], np.float32)
            ds = [cv2.pointPolygonTest(poly, tuple(map(float, p)), True) for p in pts]
            per_point.append((z["level"], [round(x) for x in ds]))
            if all(x >= 0 for x in ds):
                fits.append(z["level"])
        if len(fits) == 1:
            reason = "VOTE"
            votes[fits[0]] += 1
        elif not fits:
            reason = "zero fits"
        else:
            reason = "multiple fits"
        counts[reason] += 1
        near = min(per_point, key=lambda x: -min(x[1]))
        pp = " ".join(f"({p[0]:.0f},{p[1]:.0f})" for p in pts)
        print(f"{r['frame_id']:>8} {dt:6.0f} {'yes':>8} {str(fits):<12} {reason}; pts {pp}; best zone L{near[0]} signed dists {near[1]}")
    print(f"\n[context +-600ms, informational only] palm point containing level / all-3 fits / signed dist per level")
    for r in rows:
        dt = r["time_ms"] - reach["peak_ms"]
        if abs(dt) > 600 or not r["people"]:
            continue
        cue = next((c for c in palm_cues(r, r["people"][0]) if c["hand"] == hand), None)
        if cue is None:
            print(f"{r['frame_id']:>8} {dt:6.0f} no cue")
            continue
        pts = [cue["uncertainty_segment"][0], cue["palm_estimate"], cue["uncertainty_segment"][1]]
        d = {z["level"]: [round(cv2.pointPolygonTest(np.asarray(z["polygon"], np.float32), tuple(map(float, q)), True)) for q in pts] for z in zones}
        palm_in = [l for l, v in d.items() if v[1] >= 0]
        all3 = [l for l, v in d.items() if min(v) >= 0]
        print(f"{r['frame_id']:>8} {dt:6.0f} palm_in={palm_in} all3_in={all3} palm_pt=({cue['palm_estimate'][0]:.0f},{cue['palm_estimate'][1]:.0f}) dists(L:[a,palm,b])={d}")
    print(f"\n[summary] outcomes near peak: {dict(counts)}; votes per level: {dict(votes) or '{}'}")


if __name__ == "__main__":
    main()

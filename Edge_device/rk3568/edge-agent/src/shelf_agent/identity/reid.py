"""ReID sampling for one track: 3-5 independent OSNet vectors + peers.

Adapted from ParTrace reid/keyframes + encoder semantics, minus torch:
- candidates are taken while the track is visible, at most one per
  candidate_bin (200 ms), quality-gated (crop size/blur, torso joints,
  overlap with other people, detection score).
- appearance consistency: medoid support like select_keyframes rejects a
  mixed track; distinct crop hashes and time spacing enforced.
- peers: for each chosen target time, every other track visible in that
  same source frame contributes its own crop encoded now (aligned rows,
  null where the peer track has no usable crop at that time). Encoded
  lazily at session end from stored crops to keep the live loop lean:
  callers store small crops (≤ ~400px tall) per candidate.
"""
import hashlib
import logging

import numpy as np

from ..clock import fmt_ts
from ..inference.encoder import crop_person, crop_quality

log = logging.getLogger(__name__)

MIN_HEIGHT, MIN_WIDTH, MIN_BLUR = 80, 24, 15.0
MIN_DET_SCORE = 0.25
MAX_OVERLAP = 0.5
MIN_TORSO = 3
BIN_MS = 200
CONSISTENCY = 0.55
CONSISTENCY_FRACTION = 0.6
MAX_PEERS = 7


def quality_score(frame_shape, person, crop_ok, blur, overlap):
    h_img = frame_shape[0]
    box_h = max(1.0, person["box"][3] - person["box"][1])
    sharp = min(1.0, blur / 100.0) if blur else 0.0
    size = min(1.0, box_h / max(h_img * 0.5, 1.0))
    return (0.45 * sharp + 0.3 * size + 0.25 * person.get("score", 0.0)) * (1 - overlap)


class CandidateStore:
    """Per-track candidate crops collected during the session."""

    def __init__(self):
        self.by_track = {}   # track_id -> list of candidate dicts
        self._last_bin = {}  # track_id -> bin index

    def maybe_add(self, frame_img, frame_record, person, others):
        tid = person["id"]
        t = frame_record["time_ms"]
        b = int(t // BIN_MS)
        if self._last_bin.get(tid) == b:
            return
        crop = crop_person(frame_img, person["box"])
        ok, q = crop_quality(crop, MIN_HEIGHT, MIN_WIDTH, MIN_BLUR)
        if not ok:
            return
        # overlap with other boxes
        a, bb, c, d = person["box"]
        area = max((c - a) * (d - bb), 1.0)
        overlap = 0.0
        for o in others:
            if o.get("id") == tid:
                continue
            x, y, z, w = o["box"]
            overlap = max(overlap, max(0.0, min(c, z) - max(a, x)) *
                          max(0.0, min(d, w) - max(bb, y)) / area)
        if overlap > MAX_OVERLAP:
            return
        torso = sum(1 for k in (5, 6, 11, 12)
                    if len(person.get("keypoints", [])) > k
                    and person["keypoints"][k][2] >= 0.35)
        if torso < MIN_TORSO or person.get("score", 0.0) < MIN_DET_SCORE:
            return
        # downscale stored crop to bound memory (max height 320)
        h = crop.shape[0]
        if h > 320:
            import cv2
            crop = cv2.resize(crop, (max(1, int(crop.shape[1] * 320 / h)), 320))
        self._last_bin[tid] = b
        self.by_track.setdefault(tid, []).append({
            "track_id": tid,
            "time_ms": t,
            "utc": frame_record["utc"],
            "source_index": frame_record["source_index"],
            "crop": crop,
            "crop_sha256": hashlib.sha256(crop.tobytes()).hexdigest(),
            "quality": quality_score(frame_img.shape, person, ok,
                                      q.get("blur", 0.0), overlap),
            "frame_people": frame_record["people"],  # for peer lookup
            "frame_image_ref": None,  # filled by pipeline if needed
        })


def select_vectors(encoder, candidates, maximum=5):
    """Encode candidates, drop appearance outliers, pick up to `maximum`
    spaced, distinct crops. Returns (vectors[list[np]], chosen candidates)
    or ([], []) when fewer than 3 consistent vectors exist."""
    if not candidates:
        return [], []
    encoded = []
    for c in candidates:
        try:
            v = encoder.encode_one(c["crop"])
        except Exception as e:  # noqa: BLE001 - bad crop must not kill pipeline
            log.debug("encode failed for %s: %s", c["track_id"], e)
            continue
        encoded.append({**c, "feature": v})
    if len(encoded) < 3:
        return [], []
    feats = np.stack([e["feature"] for e in encoded])
    sims = feats @ feats.T
    support = (sims >= CONSISTENCY).sum(axis=1)
    medoid = int(np.argmax(support))
    inliers = [i for i in range(len(encoded)) if sims[medoid, i] >= CONSISTENCY]
    if len(inliers) < 3 or len(inliers) < CONSISTENCY_FRACTION * len(encoded):
        log.info("reid candidates rejected: inconsistent appearance "
                 "(%d/%d inliers)", len(inliers), len(encoded))
        return [], []
    ranked = sorted(inliers, key=lambda i: -encoded[i]["quality"])
    chosen = [ranked[0]]
    while len(chosen) < maximum:
        avail = [i for i in ranked if i not in chosen and
                 all(abs(encoded[i]["time_ms"] - encoded[j]["time_ms"]) >= 200
                     for j in chosen) and
                 all(encoded[i]["crop_sha256"] != encoded[j]["crop_sha256"]
                     for j in chosen)]
        if not avail:
            break
        chosen.append(avail[0])
    if len(chosen) < 3:
        return [], []
    chosen.sort(key=lambda i: encoded[i]["time_ms"])
    return ([encoded[i]["feature"] for i in chosen],
            [encoded[i] for i in chosen])


def build_peers(encoder, chosen, frames_by_index):
    """Align peer features to the target's chosen times.

    frames_by_index: source_index -> frame record with image+people.
    For each chosen target candidate, peers are other tracks visible in
    that source frame. Peer rows are keyed by track id; a peer with no
    usable crop at a chosen time gets null in that row. Tracks are capped
    at MAX_PEERS by total appearances."""
    if not chosen:
        return []
    times = [c["source_index"] for c in chosen]
    # collect peer crops per (track, chosen position)
    peer_crops = {}  # track_id -> {pos: crop}
    appearances = {}
    for pos, c in enumerate(chosen):
        rec = frames_by_index.get(c["source_index"])
        if rec is None:
            continue
        for p in rec["people"]:
            if p.get("id") == c["track_id"]:
                continue
            appearances[p["id"]] = appearances.get(p["id"], 0) + 1
            crop = crop_person(rec["image"], p["box"])
            ok, _ = crop_quality(crop, MIN_HEIGHT, MIN_WIDTH, MIN_BLUR)
            if ok:
                peer_crops.setdefault(p["id"], {})[pos] = crop
    peer_ids = sorted(peer_crops, key=lambda t: -appearances.get(t, 0))[:MAX_PEERS]
    rows = []
    for tid in peer_ids:
        row = []
        for pos in range(len(chosen)):
            crop = peer_crops[tid].get(pos)
            if crop is None:
                row.append(None)
                continue
            try:
                row.append([float(x) for x in encoder.encode_one(crop)])
            except Exception:  # noqa: BLE001
                row.append(None)
        if sum(v is not None for v in row) >= 3:
            rows.append(row)
    return rows


def build_exists_payload(camera_id, start_utc, end_utc, vectors, chosen, peers):
    return {
        "camera_id": camera_id,
        "action": "interaction",
        "started_at": fmt_ts(start_utc),
        "ended_at": fmt_ts(end_utc),
        "captured_at": [fmt_ts(c["utc"]) for c in chosen],
        "features": [[float(x) for x in v] for v in vectors],
        "peers": peers,
    }

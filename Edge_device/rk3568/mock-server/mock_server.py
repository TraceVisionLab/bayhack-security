#!/usr/bin/env python3
"""BayHack mock backend implementing openapi-edge-proposal.yaml.

Stdlib only. Endpoints (prefix /api/v1):
  POST /person-profiles/exists   JSON  -> matched/no_match/ambiguous/insufficient_support
  POST /person-profiles          multipart profile+cover -> creates H<n> (mock only; the RK3568 agent never calls this)
  POST /edge/recordings          multipart manifest + original_files + annotated_files
  GET  /healthz

Gallery: optional gallery.json in the data dir:
  [{"human_id": "H1", "features": [[...512...], ...]}, ...]
Scoring follows the task book: per input vector, mean of top-3 template
cosines per profile; door/shelf decision in this mock = median frame score,
matched iff best>=0.75, margin>=0.10 over second (empty second=-1), and
>=3 frames >=0.70. Shelf session binding (cold-start 3rd observation) is a
backend-internal matter; the mock documents this simplification in its
response via similarity only. Stored media: data/events/event-<id>/...
"""
import argparse
import json
import re
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np

TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,3})?Z$")
VIDEO_RE = re.compile(r"^\d{8}T\d{9}Z_\d{8}T\d{9}Z\.mp4$")
IMAGE_RE = re.compile(r"^\d{8}T\d{9}Z\.(jpg|png)$")


def err(code, message, status):
    return status, {"code": code, "message": message,
                    "request_id": str(uuid.uuid4())}


def parse_multipart(body, content_type):
    """Minimal multipart parser -> {field: [(filename, bytes, ctype)]}"""
    m = re.search(r"boundary=([^;]+)", content_type or "")
    if not m:
        raise ValueError("missing multipart boundary")
    boundary = m.group(1).strip().strip('"').encode()
    parts = {}
    for chunk in body.split(b"--" + boundary):
        if not chunk or chunk in (b"--\r\n", b"--"):
            continue
        if chunk.startswith(b"--"):
            break
        head, sep, data = chunk.partition(b"\r\n\r\n")
        if not sep:
            continue
        if data.endswith(b"\r\n"):
            data = data[:-2]
        disp = head.decode("utf-8", "replace")
        name_m = re.search(r'name="([^"]+)"', disp)
        file_m = re.search(r'filename="([^"]*)"', disp)
        ctype_m = re.search(r"Content-Type:\s*([^\r\n]+)", disp, re.I)
        if not name_m:
            continue
        parts.setdefault(name_m.group(1), []).append(
            (file_m.group(1) if file_m else None, data,
             ctype_m.group(1).strip() if ctype_m else "application/octet-stream"))
    return parts


class Store:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.events_dir = self.root / "events"
        self.events_dir.mkdir(exist_ok=True)
        self.lock = threading.Lock()
        self.gallery = []  # [{human_id, features np.ndarray (n,512)}]
        gp = self.root / "gallery.json"
        if gp.exists():
            for e in json.loads(gp.read_text(encoding="utf-8")):
                self.gallery.append({
                    "human_id": e["human_id"],
                    "features": np.asarray(e["features"], np.float32)})
        self.next_recording = 1
        self.next_event = 1
        self.next_human = 1 + len(self.gallery)
        self.index_path = self.root / "index.json"
        self.index = json.loads(self.index_path.read_text(encoding="utf-8")) \
            if self.index_path.exists() else []

    def save_index(self):
        self.index_path.write_text(
            json.dumps(self.index, ensure_ascii=False, indent=2), encoding="utf-8")

    def exists_decision(self, payload):
        feats = np.asarray(payload["features"], np.float32)
        if feats.ndim != 2 or feats.shape[1] != 512 or not (3 <= feats.shape[0] <= 5):
            return err("validation_error", "features must be 3-5 rows x 512", 422)
        if not np.isfinite(feats).all() or (np.linalg.norm(feats, axis=1) < 1e-8).any():
            return err("validation_error", "features must be finite and non-zero", 422)
        times = payload.get("captured_at") or []
        if len(times) != feats.shape[0] or times != sorted(times) or len(set(times)) != len(times):
            return err("validation_error", "captured_at must align and ascend", 422)
        norms = np.linalg.norm(feats, axis=1, keepdims=True)
        feats = feats / np.maximum(norms, 1e-12)
        if not self.gallery:
            return 200, {"exists": False, "human_id": None, "similarity": None,
                         "metric": "cosine", "decision": "no_match"}
        per_profile = []
        for g in self.gallery:
            tmpl = g["features"]
            tn = tmpl / np.maximum(np.linalg.norm(tmpl, axis=1, keepdims=True), 1e-12)
            sims = feats @ tn.T                       # (n_in, n_tmpl)
            top3 = np.sort(sims, axis=1)[:, -3:]        # top-3 templates
            frame_scores = top3.mean(axis=1)            # per input frame
            per_profile.append((float(np.median(frame_scores)), frame_scores, g["human_id"]))
        per_profile.sort(key=lambda x: -x[0])
        best, frame_scores, hid = per_profile[0]
        second = per_profile[1][0] if len(per_profile) > 1 else -1.0
        support = int((frame_scores >= 0.70).sum())
        if best >= 0.75 and best - second >= 0.10 and support >= 3:
            return 200, {"exists": True, "human_id": hid,
                         "similarity": round(best, 6), "metric": "cosine",
                         "decision": "matched"}
        decision = "ambiguous" if best >= 0.60 and best - second < 0.10 \
            else "no_match"
        return 200, {"exists": False, "human_id": None,
                     "similarity": round(best, 6) if self.gallery else None,
                     "metric": "cosine", "decision": decision}


class Handler(BaseHTTPRequestHandler):
    store = None  # set in main
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def _send(self, status, obj):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    def do_GET(self):
        if self.path == "/healthz":
            self._send(200, {"status": "ok", "gallery": len(self.store.gallery)})
        else:
            self._send(*err("not_found", "no such route", 404))

    def do_POST(self):
        path = self.path.rstrip("/")
        if path.endswith("/person-profiles/exists"):
            self._exists()
        elif path.endswith("/person-profiles"):
            self._create_profile()
        elif path.endswith("/edge/recordings"):
            self._recording()
        else:
            self._send(*err("not_found", "no such route", 404))

    def _exists(self):
        try:
            payload = json.loads(self._body() or b"{}")
        except Exception:
            return self._send(*err("validation_error", "invalid JSON", 422))
        for f in ("camera_id", "action", "started_at", "ended_at",
                  "captured_at", "features"):
            if f not in payload:
                return self._send(*err("validation_error", f"missing {f}", 422))
        if payload["action"] == "interaction":
            if "peers" not in payload:
                return self._send(*err("validation_error",
                                       "interaction requires peers", 422))
            for row in payload["peers"]:
                if len(row) != len(payload["features"]):
                    return self._send(*err("validation_error",
                                           "peers must align with features", 422))
        elif "peers" in payload and payload["peers"] is not None:
            return self._send(*err("validation_error",
                                   "peers only for interaction", 422))
        status, obj = self.store.exists_decision(payload)
        self._send(status, obj)

    def _create_profile(self):
        try:
            parts = parse_multipart(self._body(),
                                    self.headers.get("Content-Type"))
            profile = json.loads(parts["profile"][0][1])
        except Exception as e:
            return self._send(*err("validation_error", f"bad profile: {e}", 422))
        with self.store.lock:
            hid = f"H{self.store.next_human}"
            self.store.next_human += 1
            self.store.gallery.append({
                "human_id": hid,
                "features": np.asarray(profile.get("features") or [], np.float32)})
            cover = bool(parts.get("cover"))
            result = {"id": self.store.next_human - 1, "human_id": hid,
                      "first_seen_at": profile.get("first_seen_at"),
                      "cover_available": cover}
        self._send(201, result)

    def _recording(self):
        try:
            parts = parse_multipart(self._body(),
                                    self.headers.get("Content-Type"))
            manifest = json.loads(parts["manifest"][0][1])
        except Exception as e:
            return self._send(*err("validation_error", f"bad manifest: {e}", 422))
        st, prob = self._validate(manifest, parts)
        if prob:
            return self._send(st, prob)
        with self.store.lock:
            event_id = self.store.next_event
            recording_id = self.store.next_recording
            self.store.next_event += 1
            self.store.next_recording += 1
            detail_ids = list(range(recording_id * 1000,
                                    recording_id * 1000 +
                                    len(manifest["action_detail"]["images"]))) \
                if manifest.get("action_detail") else []
        base = self.store.events_dir / f"event-{event_id}"
        for group_field, group in (("original_files", "original"),
                                   ("annotated_files", "annotated")):
            (base / group / "videos").mkdir(parents=True, exist_ok=True)
            for fname, data, _ in parts.get(group_field, []):
                sub = "videos" if fname.endswith(".mp4") else "keyframes"
                (base / group / sub).mkdir(parents=True, exist_ok=True)
                (base / group / sub / fname).write_bytes(data)
        (base / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        with self.store.lock:
            self.store.index.append({
                "event_id": event_id, "recording_id": recording_id,
                "manifest": manifest})
            self.store.save_index()
        self._send(201, {"recording_id": recording_id, "event_id": event_id,
                         "action": manifest["event"]["action"],
                         "action_detail_ids": detail_ids})

    @staticmethod
    def _validate(manifest, parts):
        def bad(msg):
            return 422, {"code": "validation_error", "message": msg,
                         "request_id": str(uuid.uuid4())}
        try:
            rec, ev = manifest["recording"], manifest["event"]
            ad = manifest.get("action_detail")
        except Exception:
            return 422, {"code": "validation_error",
                         "message": "manifest needs recording/event",
                         "request_id": str(uuid.uuid4())}
        if not VIDEO_RE.match(rec.get("file_name", "")):
            return bad("recording.file_name pattern mismatch")
        if ev.get("action") == "interaction":
            if not isinstance(ad, dict):
                return bad("interaction requires action_detail object")
            images = ad.get("images") or []
            if len(images) > 5:
                return bad("at most 5 keyframe images")
            names = [i["file_name"] for i in images]
            if any(not IMAGE_RE.match(n) for n in names):
                return bad("image file_name pattern mismatch")
            times = [i["captured_at"] for i in images]
            if times != sorted(times) or len(set(times)) != len(times):
                return bad("image captured_at must strictly ascend")
            if ad.get("levels") == -1 and "level_unknown" not in (ad.get("review_reasons") or []):
                return bad("levels=-1 requires level_unknown reason")
            if ad.get("shelf_id") is None and "shelf_unknown" not in (ad.get("review_reasons") or []):
                return bad("shelf_id=null requires shelf_unknown reason")
            if len(images) < 5 and "insufficient_frames" not in (ad.get("review_reasons") or []):
                return bad("fewer than 5 images requires insufficient_frames reason")
            want = sorted([rec["file_name"]] + names)
        else:
            if ad is not None:
                return bad("action_detail only for interaction")
            want = [rec["file_name"]]
        for field in ("original_files", "annotated_files"):
            have = sorted(f for f, _, _ in parts.get(field, []))
            if have != want:
                return 422, {"code": "validation_error",
                             "message": f"{field} set mismatch: have={have} want={want}",
                             "request_id": str(uuid.uuid4())}
        return 200, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=18080)
    ap.add_argument("--data", default="data")
    args = ap.parse_args()
    Handler.store = Store(args.data)
    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"mock backend on http://{args.host}:{args.port} data={args.data}",
          flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()

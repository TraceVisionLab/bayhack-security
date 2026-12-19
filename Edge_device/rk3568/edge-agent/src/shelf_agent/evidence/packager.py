"""Evidence packaging: original + annotated video and paired keyframes.

Rules enforced here (task book):
- Both videos come from one timeline; annotated is drawn on a copy, the
  original is never painted on.
- Keyframe pairs share one decoded source frame, one captured_at, one
  file_name in both groups; strictly increasing times; distinct frames.
- Annotation is drawn inside the original canvas only (no side bars,
  no canvas expansion). Human id or "未知", box, trusted elbow/wrist
  keypoints, shelf polygons. Occluded/low-confidence points are skipped.
- Output layout: <job>/manifest.json, original/{videos,keyframes},
  annotated/{videos,keyframes}. No keyframes/ dir when there are no frames.
- Local validation before upload: ffprobe-free checks (decode probe via
  cv2), set equality between manifest names and files on disk per group.
"""
import json
import logging
import shutil
from pathlib import Path

import cv2
import numpy as np

from ..clock import file_stem, fmt_ts, image_name, video_name
from ..sources.file import iter_file_window

log = logging.getLogger(__name__)

SKELETON = [(5, 7), (7, 9), (6, 8), (8, 10), (5, 6), (11, 12),
            (5, 11), (6, 12)]
JOINT_CONF = 0.35


def draw_annotation(frame, people, zones=None, human_id=None, target_track=None):
    """Draw on a copy of frame. Only the target person's id is labelled;
    other people get boxes without ids."""
    img = frame.copy()
    for zone in zones or []:
        poly = np.asarray(zone["polygon"], np.int32).reshape(-1, 1, 2)
        cv2.polylines(img, [poly], True, (0, 200, 200), 2)
    for p in people:
        x1, y1, x2, y2 = [int(v) for v in p["box"]]
        is_target = target_track is None or p.get("id") == target_track
        color = (0, 255, 0) if is_target else (120, 120, 120)
        cv2.rectangle(img, (x1, y1), (x2, y2), color, 2)
        if is_target:
            label = human_id if human_id else "未知"
            (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX,
                                          0.6, 2)
            ty = max(20, y1 - 8)
            cv2.rectangle(img, (x1, ty - th - 6), (x1 + tw + 6, ty + 2),
                          color, -1)
            cv2.putText(img, label, (x1 + 3, ty - 3),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 2)
        kps = p.get("keypoints") or []
        for a, b in SKELETON:
            if a < len(kps) and b < len(kps) and \
                    kps[a][2] >= JOINT_CONF and kps[b][2] >= JOINT_CONF:
                cv2.line(img, tuple(map(int, kps[a][:2])),
                         tuple(map(int, kps[b][:2])), color, 2)
        for idx in (7, 8, 9, 10):
            if idx < len(kps) and kps[idx][2] >= JOINT_CONF:
                cv2.circle(img, tuple(map(int, kps[idx][:2])), 4, color, -1)
    return img


def _write_video(frames_iter, path, fps):
    """Write H.264 MP4 via ffmpeg pipe (board has libx264); fall back to
    OpenCV mp4v only if ffmpeg is unavailable/fails. Frames are streamed,
    never collected."""
    import shutil
    import subprocess
    path.parent.mkdir(parents=True, exist_ok=True)
    it = iter(frames_iter)
    try:
        first = next(it)
    except StopIteration:
        raise RuntimeError(f"no frames to write: {path}")
    h, w = first.shape[:2]
    if shutil.which("ffmpeg"):
        proc = subprocess.Popen(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
             "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}",
             "-r", str(float(fps)), "-i", "-",
             "-c:v", "libx264", "-pix_fmt", "yuv420p",
             "-movflags", "+faststart", str(path)],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL)
        try:
            proc.stdin.write(first.tobytes())
            for frame in it:
                proc.stdin.write(np.ascontiguousarray(frame).tobytes())
            proc.stdin.close()
            if proc.wait() == 0 and path.is_file() and path.stat().st_size > 0:
                return path
        except (BrokenPipeError, OSError):
            proc.kill()
        log.warning("ffmpeg H264 write failed for %s; falling back to mp4v", path)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"),
                             float(fps), (w, h))
    if not writer.isOpened():
        raise RuntimeError(f"cannot open video writer {path}")
    writer.write(first)
    for frame in it:
        writer.write(frame)
    writer.release()
    return path


def _probe_video(path):
    cap = cv2.VideoCapture(str(path))
    n = 0
    while True:
        ok, _ = cap.read()
        if not ok:
            break
        n += 1
    cap.release()
    if n == 0:
        raise RuntimeError(f"written video has no frames: {path}")
    return n


class EvidencePackager:
    """Builds one event job directory from a finished session.

    frames: list of (frame_record) where record has keys:
      source_index, time_ms, utc(dt), image(BGR), people(list),
    keyframes: list of dicts {frame record ref index into frames, role}
    replay: (path, fps) to re-decode full-rate original video, or None to
      write exactly the stored frames.
    """

    def __init__(self, spool_dir):
        self.spool = Path(spool_dir)

    def package(self, job_id, manifest, frames, keyframes, zones=None,
                human_id=None, target_track=None, fps=25.0, replay=None):
        job = self.spool / job_id
        (job / "original" / "videos").mkdir(parents=True, exist_ok=True)
        (job / "annotated" / "videos").mkdir(parents=True, exist_ok=True)
        if keyframes:
            (job / "original" / "keyframes").mkdir(parents=True, exist_ok=True)
            (job / "annotated" / "keyframes").mkdir(parents=True, exist_ok=True)
        video_file = manifest["recording"]["file_name"]

        def orig_frames():
            if replay is not None:
                path, rfps = replay
                start = frames[0]["source_index"]
                end = frames[-1]["source_index"] + 1
                for _, img in iter_file_window(path, rfps, start, end):
                    yield img
            else:
                for f in frames:
                    yield f["image"]

        def annot_frames():
            # Annotated video is rendered from the same stored/decoded
            # frames. When replaying, people are only known for stored
            # frames; frames without a record are written unannotated
            # (documented limitation: annotation of in-between frames
            # would need per-frame pose bookkeeping).
            by_index = {f["source_index"]: f for f in frames}
            if replay is not None:
                path, rfps = replay
                start, end = frames[0]["source_index"], frames[-1]["source_index"] + 1
                for idx, img in iter_file_window(path, rfps, start, end):
                    rec = by_index.get(idx)
                    people = rec["people"] if rec else []
                    yield draw_annotation(img, people, zones, human_id,
                                          target_track)
            else:
                for f in frames:
                    yield draw_annotation(f["image"], f["people"], zones,
                                          human_id, target_track)

        _probe_video(_write_video(orig_frames(),
                                  job / "original" / "videos" / video_file, fps))
        _probe_video(_write_video(annot_frames(),
                                  job / "annotated" / "videos" / video_file, fps))

        seen_times = set()
        for kf in keyframes:
            rec = kf["frame"]
            stem = file_stem(rec["utc"])
            if stem in seen_times:
                log.warning("duplicate keyframe time dropped: %s", stem)
                continue
            seen_times.add(stem)
            name = image_name(rec["utc"])
            ok1 = cv2.imwrite(str(job / "original" / "keyframes" / name),
                              rec["image"], [cv2.IMWRITE_JPEG_QUALITY, 90])
            annotated = draw_annotation(rec["image"], rec["people"], zones,
                                        human_id, target_track)
            ok2 = cv2.imwrite(str(job / "annotated" / "keyframes" / name),
                              annotated, [cv2.IMWRITE_JPEG_QUALITY, 90])
            if not (ok1 and ok2):
                raise RuntimeError(f"keyframe write failed: {name}")

        (job / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        self.validate(job, manifest)
        return job

    # -- validation -----------------------------------------------------
    @staticmethod
    def _names(directory):
        p = Path(directory)
        return sorted(x.name for x in p.iterdir() if x.is_file()) if p.exists() else []

    def validate(self, job_dir, manifest=None):
        job = Path(job_dir)
        if manifest is None:
            manifest = json.loads((job / "manifest.json").read_text(encoding="utf-8"))
        rec = manifest["recording"]
        images = (manifest.get("action_detail") or {}).get("images") or []
        want = sorted([rec["file_name"]] + [i["file_name"] for i in images])
        for group in ("original", "annotated"):
            have = sorted(self._names(job / group / "videos")
                          + self._names(job / group / "keyframes"))
            if have != want:
                raise ValueError(f"{group} files mismatch: have={have} want={want}")
        times = [i["captured_at"] for i in images]
        if times != sorted(times) or len(set(times)) != len(times):
            raise ValueError(f"keyframe times not strictly increasing: {times}")
        for name in want:
            if "/" in name or "\\" in name or ".." in name:
                raise ValueError(f"unsafe file name: {name}")
        # decode-probe every image once
        for group in ("original", "annotated"):
            for name in self._names(job / group / "keyframes"):
                img = cv2.imread(str(job / group / "keyframes" / name))
                if img is None:
                    raise ValueError(f"unreadable keyframe {group}/{name}")
        return True


def build_manifest(camera_id, human_id, rec_start_utc, rec_end_utc,
                   event_start_utc, event_end_utc, shelf_id, levels,
                   keyframe_utcs_with_names, review_reasons):
    """Assemble the wire manifest (openapi-edge-proposal EdgeManifest)."""
    reasons = []
    for r in review_reasons:
        if r not in reasons:
            reasons.append(r)
    if levels == -1 and "level_unknown" not in reasons:
        reasons.append("level_unknown")
    if shelf_id is None:
        levels = -1
        for r in ("shelf_unknown", "level_unknown"):
            if r not in reasons:
                reasons.append(r)
    images = [{"file_name": name, "captured_at": fmt_ts(t)}
              for name, t in sorted(keyframe_utcs_with_names, key=lambda x: x[1])]
    if len(images) < 5 and "insufficient_frames" not in reasons and images is not None:
        # Only mark insufficient when frames were expected but missing is
        # decided by caller; here keep caller-provided reasons authoritative
        # except the two structural rules above. (No-op placeholder.)
        pass
    return {
        "recording": {
            "started_at": fmt_ts(rec_start_utc),
            "ended_at": fmt_ts(rec_end_utc),
            "file_name": video_name(rec_start_utc, rec_end_utc),
        },
        "event": {
            "human_id": human_id,
            "action": "interaction",
            "camera_id": camera_id,
            "started_at": fmt_ts(event_start_utc),
            "ended_at": fmt_ts(event_end_utc),
        },
        "action_detail": {
            "shelf_id": shelf_id,
            "levels": int(levels),
            "review_reasons": reasons,
            "images": images,
        },
    }

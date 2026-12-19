"""Group-4 integration tests: dual-group edge recording upload."""

import io
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from app.main import app

VIDEO_NAME = "20261219T090000000Z_20261219T090001000Z.mp4"
FRAME_MS = [0, 200, 400, 600, 800]


@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(scope="module")
def video_bytes(tmp_path_factory):
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg not available in this environment")
    out = tmp_path_factory.mktemp("media") / "clip.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", "color=c=black:s=64x64:d=1",
            "-c:v", "mpeg4", "-pix_fmt", "yuv420p", str(out),
        ],
        check=True,
    )
    return out.read_bytes()


def _jpg_bytes(size=16):
    buf = io.BytesIO()
    Image.new("RGB", (size, size), color=(10, 20, 30)).save(buf, format="JPEG")
    return buf.getvalue()


def _frame_name(ms):
    return f"20261219T090000{ms:03d}Z.jpg"


def _detail(n_frames, shelf_id="E3", levels=3, reasons=None):
    if reasons is None:
        reasons = [] if n_frames == 5 else ["insufficient_frames"]
    return {
        "shelf_id": shelf_id,
        "levels": levels,
        "review_reasons": reasons,
        "images": [
            {
                "file_name": _frame_name(ms),
                "captured_at": f"2026-12-19T09:00:00.{ms:03d}Z",
            }
            for ms in FRAME_MS[:n_frames]
        ],
    }


def _manifest(action="in", human_id=None, detail=None, camera="unconfigured-cam-1",
              video_name=VIDEO_NAME, rec_end="2026-12-19T09:00:01.000Z"):
    manifest = {
        "recording": {
            "started_at": "2026-12-19T09:00:00.000Z",
            "ended_at": rec_end,
            "file_name": video_name,
        },
        "event": {
            "human_id": human_id,
            "action": action,
            "camera_id": camera,
            "started_at": "2026-12-19T09:00:00.200Z",
            "ended_at": "2026-12-19T09:00:00.800Z",
        },
    }
    if detail is not None:
        manifest["action_detail"] = detail
    return manifest


def _group_files(manifest, video, image_size=16, skip_last_image=False):
    entries = [(manifest["recording"]["file_name"], video, "video/mp4")]
    detail = manifest.get("action_detail")
    if detail:
        images = detail["images"]
        if skip_last_image and images:
            images = images[:-1]
        entries += [
            (img["file_name"], _jpg_bytes(image_size), "image/jpeg") for img in images
        ]
    return entries


def _upload(client, manifest, video, *, orig_size=16, ann_size=16,
            skip_ann_last=False, duplicate_orig_video=False):
    files = [("manifest", ("manifest.json", json.dumps(manifest), "application/json"))]
    orig = _group_files(manifest, video, image_size=orig_size)
    if duplicate_orig_video:
        orig = orig + [orig[0]]
    ann = _group_files(manifest, video, image_size=ann_size, skip_last_image=skip_ann_last)
    files += [("original_files", entry) for entry in orig]
    files += [("annotated_files", entry) for entry in ann]
    return client.post("/api/v1/edge/recordings", files=files)


def _counts(client):
    pool = client.app.state.pool
    counts = {}
    with pool.connection() as conn:
        with conn.cursor() as cur:
            for table in ("recordings", "events", "action_details"):
                cur.execute(f"SELECT count(*) FROM {table}")
                counts[table] = cur.fetchone()[0]
    return counts


def _enroll(client):
    vec = [0.0] * 512
    vec[470] = 1.0
    payload = {
        "camera_id": "door-cam-enroll",
        "action": "in",
        "started_at": "2026-12-19T08:00:00.000Z",
        "ended_at": "2026-12-19T08:00:10.000Z",
        "captured_at": ["2026-12-19T08:00:01.000Z"],
        "features": [vec],
        "first_seen_at": "2026-12-19T08:00:01.000Z",
    }
    resp = client.post(
        "/api/v1/person-profiles",
        files={"profile": ("profile.json", json.dumps(payload), "application/json")},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["human_id"]


def _fetch_event(client, event_id):
    pool = client.app.state.pool
    with pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT shelf_id, levels, review_reasons FROM events WHERE id=%s",
                (event_id,),
            )
            shelf_id, levels, reasons = cur.fetchone()
            cur.execute(
                "SELECT file_path, annotated_file_path FROM recordings "
                "WHERE id=(SELECT recording_id FROM events WHERE id=%s)",
                (event_id,),
            )
            file_path, ann_path = cur.fetchone()
            cur.execute(
                "SELECT image_path, annotated_image_path, captured_at, shelf_id, levels "
                "FROM action_details WHERE event_id=%s ORDER BY id",
                (event_id,),
            )
            details = cur.fetchall()
    return (shelf_id, levels, list(reasons or [])), file_path, ann_path, details


def test_in_upload_succeeds_unconfigured_camera(client, video_bytes):
    manifest = _manifest(action="in")
    resp = _upload(client, manifest, video_bytes)
    assert resp.status_code == 201, resp.text
    data = resp.json()
    assert data["action"] == "in"
    assert data["action_detail_ids"] == []
    (shelf_id, levels, reasons), file_path, ann_path, details = _fetch_event(
        client, data["event_id"]
    )
    assert shelf_id is None and levels is None and reasons == []
    assert details == []
    assert file_path == f"events/{data['event_id']}/original/videos/{VIDEO_NAME}"
    assert ann_path == f"events/{data['event_id']}/annotated/videos/{VIDEO_NAME}"
    root = Path(client.app.state.settings.media_root)
    assert (root / file_path).exists()
    assert (root / ann_path).exists()
    assert (root / f"events/{data['event_id']}/manifest.json").exists()


def test_interaction_five_frames_succeeds(client, video_bytes):
    human_id = _enroll(client)
    manifest = _manifest(action="interaction", human_id=human_id, detail=_detail(5))
    resp = _upload(client, manifest, video_bytes)
    assert resp.status_code == 201, resp.text
    data = resp.json()
    assert len(data["action_detail_ids"]) == 5
    (shelf_id, levels, reasons), file_path, ann_path, details = _fetch_event(
        client, data["event_id"]
    )
    assert (shelf_id, levels, reasons) == ("E3", 3, [])
    assert len(details) == 5
    root = Path(client.app.state.settings.media_root)
    for image_path, ann_image_path, captured_at, d_shelf, d_levels in details:
        assert captured_at is not None
        assert (d_shelf, d_levels) == ("E3", 3)
        assert "/original/keyframes/" in image_path
        assert "/annotated/keyframes/" in ann_image_path
        assert (root / image_path).exists()
        assert (root / ann_image_path).exists()


def test_two_frame_and_zero_frame_interactions(client, video_bytes):
    manifest = _manifest(action="interaction", detail=_detail(2))
    resp = _upload(client, manifest, video_bytes)
    assert resp.status_code == 201, resp.text
    assert len(resp.json()["action_detail_ids"]) == 2

    zero = _detail(
        0, shelf_id=None, levels=-1,
        reasons=["shelf_unknown", "level_unknown", "insufficient_frames"],
    )
    manifest = _manifest(action="interaction", detail=zero)
    resp = _upload(client, manifest, video_bytes)
    assert resp.status_code == 201, resp.text
    assert resp.json()["action_detail_ids"] == []
    (shelf_id, levels, reasons), *_ = _fetch_event(client, resp.json()["event_id"])
    assert shelf_id is None and levels == -1
    assert set(reasons) == {"shelf_unknown", "level_unknown", "insufficient_frames"}


def test_cross_group_missing_rejected_without_residue(client, video_bytes):
    before = _counts(client)
    manifest = _manifest(action="interaction", detail=_detail(5))
    resp = _upload(client, manifest, video_bytes, skip_ann_last=True)
    assert resp.status_code == 422, resp.text
    assert resp.json()["code"] == "file_set_mismatch"
    assert _counts(client) == before


def test_duplicate_within_group_rejected(client, video_bytes):
    before = _counts(client)
    manifest = _manifest(action="in")
    resp = _upload(client, manifest, video_bytes, duplicate_orig_video=True)
    assert resp.status_code == 422, resp.text
    assert resp.json()["code"] == "invalid_filename"
    assert _counts(client) == before


def test_old_files_field_rejected(client, video_bytes):
    before = _counts(client)
    manifest = _manifest(action="in")
    resp = client.post(
        "/api/v1/edge/recordings",
        files=[
            ("manifest", ("manifest.json", json.dumps(manifest), "application/json")),
            ("files", (VIDEO_NAME, video_bytes, "video/mp4")),
        ],
    )
    assert resp.status_code == 422, resp.text
    assert _counts(client) == before


def test_duration_beyond_tolerance_rejected(client, video_bytes):
    before = _counts(client)
    manifest = _manifest(
        action="in",
        video_name="20261219T090000000Z_20261219T090005000Z.mp4",
        rec_end="2026-12-19T09:00:05.000Z",
    )
    resp = _upload(client, manifest, video_bytes)
    assert resp.status_code == 422, resp.text
    assert resp.json()["code"] == "invalid_media"
    assert _counts(client) == before


def test_resolution_mismatch_rejected(client, video_bytes):
    before = _counts(client)
    manifest = _manifest(action="interaction", detail=_detail(1))
    resp = _upload(client, manifest, video_bytes, orig_size=16, ann_size=8)
    assert resp.status_code == 422, resp.text
    assert resp.json()["code"] == "invalid_media"
    assert _counts(client) == before


def test_person_not_enrolled_rejected(client, video_bytes):
    before = _counts(client)
    manifest = _manifest(action="out", human_id="H424242424")
    resp = _upload(client, manifest, video_bytes)
    assert resp.status_code == 422, resp.text
    assert resp.json()["code"] == "person_not_enrolled"
    assert _counts(client) == before

"""Group-5 integration tests: media variant, event-level reads, lost-search, agent tools."""

import io
import json
import shutil
import subprocess
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from PIL import Image

from app.agent import tools as agent_tools
from app.main import app

VIDEO_NAME = "20261219T090000000Z_20261219T090001000Z.mp4"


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


def _jpg_bytes(color=(10, 20, 30)):
    buf = io.BytesIO()
    Image.new("RGB", (16, 16), color=color).save(buf, format="JPEG")
    return buf.getvalue()


def _suffix():
    return uuid.uuid4().hex[:8]


def _upload_interaction(client, video, shelf, levels=3, reasons=None, human_id=None, frames=1):
    reasons = reasons if reasons is not None else ([] if frames == 5 else ["insufficient_frames"])
    images = [
        {
            "file_name": f"20261219T090000{i * 200:03d}Z.jpg",
            "captured_at": f"2026-12-19T09:00:00.{i * 200:03d}Z",
        }
        for i in range(frames)
    ]
    manifest = {
        "recording": {
            "started_at": "2026-12-19T09:00:00.000Z",
            "ended_at": "2026-12-19T09:00:01.000Z",
            "file_name": VIDEO_NAME,
        },
        "event": {
            "human_id": human_id,
            "action": "interaction",
            "camera_id": "g5-cam",
            "started_at": "2026-12-19T09:00:00.200Z",
            "ended_at": "2026-12-19T09:00:00.800Z",
        },
        "action_detail": {
            "shelf_id": shelf,
            "levels": levels,
            "review_reasons": reasons,
            "images": images,
        },
    }
    files = [("manifest", ("manifest.json", json.dumps(manifest), "application/json"))]
    files.append(("original_files", (VIDEO_NAME, video, "video/mp4")))
    files.append(("annotated_files", (VIDEO_NAME, video, "video/mp4")))
    for img in images:
        files.append(("original_files", (img["file_name"], _jpg_bytes(), "image/jpeg")))
        files.append(("annotated_files", (img["file_name"], _jpg_bytes((200, 10, 10)), "image/jpeg")))
    return client.post("/api/v1/edge/recordings", files=files)


def _enroll(client):
    vec = [0.0] * 512
    vec[460] = 1.0
    payload = {
        "camera_id": "g5-door",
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


def _dt(text):
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc) \
        if "." in text else datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def _seed_event(pool, *, human_id=None, action="interaction", started="2026-12-19T10:00:00.000Z",
                shelf_id=None, levels=None, reasons=None, frames=0, legacy=False):
    """Direct seed; legacy=True leaves event-level shelf null and frame captured_at null."""
    started_dt = _dt(started)
    with pool.connection() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO recordings (started_at, ended_at, human_id, action, file_path, annotated_file_path) "
                    "VALUES (%s,%s,%s,%s,%s,%s) RETURNING id",
                    (started_dt - timedelta(minutes=5), started_dt + timedelta(minutes=5),
                     human_id, action, "recordings/x/source.mp4", None),
                )
                recording_id = cur.fetchone()[0]
                cur.execute(
                    "INSERT INTO events (human_id, action, camera_id, started_at, ended_at, recording_id, shelf_id, levels, review_reasons) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s::text[]) RETURNING id",
                    (human_id, action, "g5-seed-cam", started_dt, started_dt + timedelta(minutes=2),
                     recording_id,
                     None if legacy else shelf_id,
                     -1 if legacy else levels,
                     [] if legacy else (reasons or [])),
                )
                event_id = cur.fetchone()[0]
                detail_ids = []
                for i in range(frames):
                    cap = started_dt + timedelta(seconds=10 * i)
                    stamp = cap.strftime("%Y%m%dT%H%M%S000Z")
                    cur.execute(
                        "INSERT INTO action_details (event_id, shelf_id, levels, image_path, annotated_image_path, captured_at) "
                        "VALUES (%s,%s,%s,%s,%s,%s) RETURNING id",
                        (event_id, shelf_id, levels,
                         f"action-details/{event_id}/{stamp}.jpg", None,
                         None if legacy else cap),
                    )
                    detail_ids.append(cur.fetchone()[0])
    return event_id, recording_id, detail_ids


# ----------------------------------------------------------------------- media

def test_media_dual_variant_and_errors(client, video_bytes):
    shelf = int(_suffix()[:7], 16) + 1
    resp = _upload_interaction(client, video_bytes, shelf, frames=1)
    assert resp.status_code == 201, resp.text
    data = resp.json()
    detail_id = data["action_detail_ids"][0]

    plain = client.get(f"/api/v1/recordings/{data['recording_id']}/media")
    assert plain.status_code == 200 and plain.headers["accept-ranges"] == "bytes"
    orig = client.get(f"/api/v1/recordings/{data['recording_id']}/media?variant=original")
    ann = client.get(f"/api/v1/recordings/{data['recording_id']}/media?variant=annotated")
    assert orig.status_code == 200 and ann.status_code == 200
    assert orig.content == plain.content == ann.content

    head = client.head(f"/api/v1/recordings/{data['recording_id']}/media?variant=annotated")
    assert head.status_code == 200
    ranged = client.get(
        f"/api/v1/recordings/{data['recording_id']}/media?variant=annotated",
        headers={"Range": "bytes=0-9"},
    )
    assert ranged.status_code == 206
    assert ranged.headers["content-range"].startswith("bytes 0-9/")

    bad = client.get(f"/api/v1/recordings/{data['recording_id']}/media?variant=foo")
    assert bad.status_code == 422 and bad.json()["code"] == "validation_error"

    frame_plain = client.get(f"/api/v1/events/{data['event_id']}/action-details/{detail_id}/media")
    frame_ann = client.get(
        f"/api/v1/events/{data['event_id']}/action-details/{detail_id}/media?variant=annotated"
    )
    assert frame_plain.status_code == 200 and frame_ann.status_code == 200
    assert frame_plain.content != frame_ann.content

    missing_row = client.get("/api/v1/recordings/999999999/media")
    assert missing_row.status_code == 404 and missing_row.json()["code"] == "not_found"
    # storage keys must not leak
    assert "events/" not in plain.text and "file_path" not in plain.text


def test_media_annotated_missing_is_media_missing(client):
    pool = client.app.state.pool
    _, recording_id, detail_ids = _seed_event(pool, shelf_id=501, levels=3, frames=1)
    ann = client.get(f"/api/v1/recordings/{recording_id}/media?variant=annotated")
    assert ann.status_code == 404, ann.text
    assert ann.json()["code"] == "media_missing"
    ann_frame = client.get(
        f"/api/v1/events/{detail_ids[0] and ''}x/action-details/{detail_ids[0]}/media?variant=annotated"
    )
    assert ann_frame.status_code in (404, 422)  # wrong event scope guarded separately below
    # correct event scope: annotated key empty -> media_missing
    with pool.connection() as conn:
        ev_id = conn.execute("SELECT event_id FROM action_details WHERE id=%s", (detail_ids[0],)).fetchone()[0]
    ann_frame = client.get(
        f"/api/v1/events/{ev_id}/action-details/{detail_ids[0]}/media?variant=annotated"
    )
    assert ann_frame.status_code == 404 and ann_frame.json()["code"] == "media_missing"


# -------------------------------------------------------------------- frontend

def test_frontend_event_level_and_unknown_level_filter(client):
    pool = client.app.state.pool
    shelf = int(_suffix()[:7], 16) + 1
    ev_zero, _, _ = _seed_event(pool, shelf_id=shelf, levels=-1, frames=0,
                                reasons=["level_unknown", "insufficient_frames"])
    ev_ok, rec_ok, detail_ids = _seed_event(pool, shelf_id=shelf, levels=3, frames=1,
                                             reasons=["insufficient_frames"])
    ev_legacy, _, legacy_details = _seed_event(
        pool, shelf_id=502, levels=4, frames=1, legacy=True,
        started="2026-12-19T11:00:00.000Z",
    )

    # unknown-level filter hits only the -1 event (by shelf isolation)
    resp = client.get("/api/v1/events", params={"shelf_id": shelf, "levels": -1})
    assert resp.status_code == 200, resp.text
    ids = [i["id"] for i in resp.json()["items"]]
    assert ev_zero in ids and ev_ok not in ids

    # zero-frame detail: frames [], event-level fields present
    resp = client.get(f"/api/v1/events/{ev_zero}")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["frames"] == []
    assert body["event"]["shelf_id"] == shelf and body["event"]["levels"] == -1
    assert "level_unknown" in body["event"]["review_reasons"]
    assert body["recording"]["annotated_media_available"] is False
    assert body["recording"]["annotated_media_url"] is None

    # detail frames: annotated fields + stored captured_at (non-legacy)
    resp = client.get(f"/api/v1/events/{ev_ok}")
    body = resp.json()
    assert body["recording"]["annotated_media_available"] is False  # seeded rec has none
    assert len(body["frames"]) == 1
    frame = body["frames"][0]
    assert frame["annotated_image_available"] is False and frame["annotated_image_url"] is None
    assert frame["captured_at"] == "2026-12-19T10:00:00.000Z"

    # legacy: shelf/levels fall back to first detail; captured_at from filename
    resp = client.get(f"/api/v1/events/{ev_legacy}")
    body = resp.json()
    assert body["event"]["shelf_id"] == 502 and body["event"]["levels"] == -1
    assert body["event"]["review_reasons"] == []
    assert body["frames"][0]["captured_at"] == "2026-12-19T11:00:00.000Z"


def test_frontend_annotated_fields_from_real_upload(client, video_bytes):
    shelf = int(_suffix()[:7], 16) + 1
    resp = _upload_interaction(client, video_bytes, shelf, frames=1)
    assert resp.status_code == 201, resp.text
    ev = resp.json()["event_id"]
    body = client.get(f"/api/v1/events/{ev}").json()
    assert body["recording"]["annotated_media_available"] is True
    assert body["recording"]["annotated_media_url"].endswith("?variant=annotated")
    frame = body["frames"][0]
    assert frame["annotated_image_available"] is True
    assert frame["annotated_image_url"].endswith("?variant=annotated")
    assert frame["captured_at"] == "2026-12-19T09:00:00.000Z"


# ------------------------------------------------------------------- lost-search

def _inbound(client, parcel_no, shelf, levels, occurred):
    resp = client.post("/api/v1/parcels/scan-records", json={
        "client_record_id": f"g5-{parcel_no}-{_suffix()}",
        "parcel_no": parcel_no,
        "record_type": "inbound",
        "pickup_code": "8-3-1024",
        "shelf_id": shelf,
        "levels": levels,
        "occurred_at": occurred,
    })
    assert resp.status_code == 201, resp.text


def test_lost_search_zero_frame_precise_and_unknown_level(client):
    pool = client.app.state.pool
    human_id = _enroll(client)
    shelf = int(_suffix()[:7], 16) + 1
    _seed_event(pool, human_id=human_id, shelf_id=shelf, levels=3, frames=0,
                started="2026-12-19T12:00:00.000Z")
    parcel_no = f"000{_suffix()}777"
    _inbound(client, parcel_no, shelf, 3, "2026-12-19T11:00:00.000Z")
    resp = client.post("/api/v1/parcels/lost-search", json={
        "parcel_no": parcel_no, "as_of": "2026-12-19T13:00:00.000Z"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["conclusion"] == "candidates_found", body
    assert body["candidates"][0]["human_id"] == human_id
    assert body["coverage"]["matched_event_count"] >= 1

    # only unknown-level in window -> only_unknown_level_events
    shelf2 = int(_suffix()[:7], 16) + 1
    _seed_event(pool, human_id=human_id, shelf_id=shelf2, levels=-1, frames=0,
                started="2026-12-19T12:00:00.000Z",
                reasons=["level_unknown", "insufficient_frames"])
    parcel2 = f"000{_suffix()}888"
    _inbound(client, parcel2, shelf2, 3, "2026-12-19T11:00:00.000Z")
    resp = client.post("/api/v1/parcels/lost-search", json={
        "parcel_no": parcel2, "as_of": "2026-12-19T13:00:00.000Z"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["conclusion"] == "only_unknown_level_events", body
    assert body["unknown_level_event_count"] == 1
    assert body["unknown_level_events"][0]["human_id"] == human_id
    assert body["candidates"] == []


# ------------------------------------------------------------------------ agent

def test_agent_tools_event_level(client):
    pool = client.app.state.pool
    shelf = int(_suffix()[:7], 16) + 1
    ev_id, _, _ = _seed_event(pool, shelf_id=shelf, levels=-1, frames=1,
                              started="2026-12-19T14:00:00.000Z",
                              reasons=["level_unknown", "insufficient_frames"])
    with pool.connection() as conn:
        rows = agent_tools.list_events(conn, {"shelf_id": shelf, "levels": -1})
        assert [r["id"] for r in rows] == [ev_id]
        assert rows[0]["review_reasons"] == ["level_unknown", "insufficient_frames"]
        detail = agent_tools.event_detail(conn, ev_id)
        assert detail["event"]["levels"] == -1
        assert detail["action_details"][0]["captured_at"] == "2026-12-19T14:00:00.000Z"
        assert detail["action_details"][0]["annotated_image_available"] is False
        assert detail["recording"]["annotated_media_available"] is False
        cite = agent_tools.build_citation(conn, ev_id, None)
        assert cite["levels"] == -1 and cite["shelf_id"] == shelf
        # no storage keys / vectors anywhere
        blob = json.dumps([rows, detail, cite])
        assert "image_path" not in blob and "file_path" not in blob and "feature" not in blob

"""Integration tests against a real PostgreSQL + pgvector database.

Run inside the single application container, where PostgreSQL, ffprobe
and ffmpeg are available, e.g.:
    docker exec bayhack-backend python -m pytest tests -q
(with pytest installed into the running container, or via a dev venv
pointing at a reachable database).
"""

import io
import json
import shutil
import subprocess

import pytest
from PIL import Image

from app.main import app


def _basis(index: int, value: float = 1.0):
    vec = [0.0] * 512
    vec[index] = value
    return vec


def _png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (16, 16), color=(120, 40, 80)).save(buf, format="PNG")
    return buf.getvalue()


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


def _manifest(action="interaction", human_id="person-int-001", with_detail=True):
    manifest = {
        "recording": {
            "started_at": "2026-12-18T09:05:00.000Z",
            "ended_at": "2026-12-18T09:15:00.000Z",
            "file_name": "source.mp4",
        },
        "event": {
            "human_id": human_id,
            "action": action,
            "camera_id": "door-cam-1",
            "started_at": "2026-12-18T09:10:00.000Z",
            "ended_at": "2026-12-18T09:12:00.000Z",
        },
    }
    if with_detail:
        manifest["action_detail"] = {
            "shelf_id": "E3",
            "levels": 3,
            "images": [
                {
                    "file_name": f"f{i}.jpg",
                    "captured_at": f"2026-12-18T09:10:0{i}.000Z",
                }
                for i in range(5)
            ],
        }
    return manifest


def _upload(client, manifest, video_bytes):
    files = [("manifest", ("manifest.json", json.dumps(manifest), "application/json"))]
    files.append(("files", ("source.mp4", video_bytes, "video/mp4")))
    if manifest.get("action_detail"):
        png = _png_bytes()
        for img in manifest["action_detail"]["images"]:
            files.append(("files", (img["file_name"], png, "image/jpeg")))
    return client.post("/api/v1/edge/recordings", files=files)


def _count(pool, table):
    with pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(f"SELECT count(*) FROM {table}")
            return cur.fetchone()[0]


# ---------------------------------------------------------------- profiles

def test_create_profile_success_and_duplicate(client):
    payload = {
        "human_id": "person-int-001",
        "feature": _basis(10),
        "first_seen_at": "2026-12-18T08:00:00.000Z",
    }
    resp = client.post(
        "/api/v1/person-profiles",
        files={
            "profile": ("profile.json", json.dumps(payload), "application/json"),
            "cover": ("cover.png", _png_bytes(), "image/png"),
        },
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["human_id"] == "person-int-001"
    assert body["cover_available"] is True
    assert "feature" not in body

    again = client.post(
        "/api/v1/person-profiles",
        files={
            "profile": ("profile.json", json.dumps(payload), "application/json"),
        },
    )
    assert again.status_code == 409
    assert again.json()["code"] == "person_conflict"


def test_create_profile_invalid_vector(client):
    payload = {
        "human_id": "person-int-badvec",
        "feature": [0.0] * 512,
        "first_seen_at": "2026-12-18T08:00:00.000Z",
    }
    resp = client.post(
        "/api/v1/person-profiles",
        files={"profile": ("profile.json", json.dumps(payload), "application/json")},
    )
    assert resp.status_code == 422
    assert resp.json()["code"] == "invalid_vector"


def test_exists_hit_and_miss(client):
    created = client.post(
        "/api/v1/person-profiles",
        files={
            "profile": (
                "profile.json",
                json.dumps(
                    {
                        "human_id": "person-int-exists",
                        "feature": _basis(20),
                        "first_seen_at": "2026-12-18T08:00:00.000Z",
                    }
                ),
                "application/json",
            )
        },
    )
    assert created.status_code == 201, created.text

    hit = client.post(
        "/api/v1/person-profiles/exists",
        json={"feature": _basis(20), "similarity_threshold": 0.85},
    )
    assert hit.status_code == 200, hit.text
    body = hit.json()
    assert body["exists"] is True
    assert body["human_id"] == "person-int-exists"
    assert body["similarity"] == pytest.approx(1.0)
    assert body["metric"] == "cosine"

    miss = client.post(
        "/api/v1/person-profiles/exists",
        json={"feature": _basis(21, 1.0), "similarity_threshold": 0.85},
    )
    assert miss.status_code == 200
    miss_body = miss.json()
    # Orthogonal to e20, but other profiles in this DB may score higher;
    # the contract is only that exists/human_id agree with similarity.
    if miss_body["similarity"] is not None and miss_body["similarity"] >= 0.85:
        assert miss_body["exists"] is True
    else:
        assert miss_body["exists"] is False
        assert miss_body["human_id"] is None


def test_exists_threshold_out_of_range(client):
    resp = client.post(
        "/api/v1/person-profiles/exists",
        json={"feature": _basis(22), "similarity_threshold": 1.5},
    )
    assert resp.status_code == 422
    assert resp.json()["code"] == "validation_error"


# ------------------------------------------------------------------- events

def test_upload_in_without_detail(client, video_bytes):
    pool = client.app.state.pool
    before = (_count(pool, "recordings"), _count(pool, "events"))
    resp = _upload(client, _manifest(action="in", with_detail=False), video_bytes)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["action"] == "in"
    assert body["action_detail_ids"] == []
    after = (_count(pool, "recordings"), _count(pool, "events"))
    assert after == (before[0] + 1, before[1] + 1)


def test_upload_interaction_with_detail(client, video_bytes):
    resp = _upload(client, _manifest(action="interaction"), video_bytes)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert len(body["action_detail_ids"]) == 5

    pool = client.app.state.pool
    with pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT shelf_id, levels, image_path FROM action_details "
                "WHERE event_id = %s ORDER BY id",
                (body["event_id"],),
            )
            rows = cur.fetchall()
    assert len(rows) == 5
    assert all(r[0] == "E3" and r[1] == 3 for r in rows)
    assert rows[0][2].endswith("20261218T091000000Z.png") or rows[0][2].endswith(
        "20261218T091000000Z.jpg"
    )


def test_upload_in_with_detail_rejected_and_atomic(client, video_bytes):
    pool = client.app.state.pool
    before = _count(pool, "recordings")
    resp = _upload(client, _manifest(action="in", with_detail=True), video_bytes)
    assert resp.status_code == 422, resp.text
    assert resp.json()["code"] == "unexpected_field_for_action"
    assert _count(pool, "recordings") == before


def test_upload_unenrolled_person_rejected(client, video_bytes):
    pool = client.app.state.pool
    before = _count(pool, "recordings")
    resp = _upload(
        client,
        _manifest(action="in", human_id="person-never-enrolled", with_detail=False),
        video_bytes,
    )
    assert resp.status_code == 422, resp.text
    assert resp.json()["code"] == "person_not_enrolled"
    assert _count(pool, "recordings") == before


def test_upload_bad_media_rejected(client, video_bytes):
    pool = client.app.state.pool
    before = _count(pool, "recordings")
    files = [
        ("manifest", ("manifest.json", json.dumps(_manifest(action="in", with_detail=False)), "application/json")),
        ("files", ("source.mp4", b"not a real video", "video/mp4")),
    ]
    resp = client.post("/api/v1/edge/recordings", files=files)
    assert resp.status_code == 422, resp.text
    assert resp.json()["code"] == "invalid_media"
    assert _count(pool, "recordings") == before

"""Integration tests against a real PostgreSQL + pgvector database.

Run inside the single application container, where PostgreSQL, ffprobe
and ffmpeg are available, e.g.:
    docker exec bayhack-backend python -m pytest tests -q
(with pytest installed into the running container, or via a dev venv
pointing at a reachable database).
"""

import io
from contextlib import contextmanager
from dataclasses import replace
import json
import shutil
import subprocess

import pytest
import psycopg
from PIL import Image

from app.main import app, create_app
from app.core.config import Settings
from app.routes import events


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


VIDEO_NAME = "20261218T090500000Z_20261218T090501000Z.mp4"


def _manifest(action="interaction", human_id=None, with_detail=True):
    manifest = {
        "recording": {
            "started_at": "2026-12-18T09:05:00.000Z",
            "ended_at": "2026-12-18T09:05:01.000Z",
            "file_name": VIDEO_NAME,
        },
        "event": {
            "human_id": human_id,
            "action": action,
            "camera_id": "door-cam-1",
            "started_at": "2026-12-18T09:05:00.100Z",
            "ended_at": "2026-12-18T09:05:00.900Z",
        },
    }
    if with_detail:
        manifest["action_detail"] = {
            "shelf_id": "E3",
            "levels": 3,
            "review_reasons": [],
            "images": [
                {
                    "file_name": f"20261218T090500{i * 200:03d}Z.jpg",
                    "captured_at": f"2026-12-18T09:05:00.{i * 200:03d}Z",
                }
                for i in range(5)
            ],
        }
    return manifest


def _upload(client, manifest, video_bytes):
    files = [("manifest", ("manifest.json", json.dumps(manifest), "application/json"))]
    video_name = manifest["recording"]["file_name"]
    for group in ("original_files", "annotated_files"):
        files.append((group, (video_name, video_bytes, "video/mp4")))
    if manifest.get("action_detail"):
        png = _png_bytes()
        for img in manifest["action_detail"]["images"]:
            for group in ("original_files", "annotated_files"):
                files.append((group, (img["file_name"], png, "image/jpeg")))
    return client.post("/api/v1/edge/recordings", files=files)


def _probe_payload(dim, camera="door-cam-1", first_seen="2026-12-18T08:00:01.000Z"):
    return {
        "camera_id": camera,
        "action": "in",
        "started_at": "2026-12-18T08:00:00.000Z",
        "ended_at": "2026-12-18T08:00:10.000Z",
        "captured_at": ["2026-12-18T08:00:01.000Z"],
        "features": [_basis(dim)],
        "first_seen_at": first_seen,
    }


def _count(pool, table):
    with pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(f"SELECT count(*) FROM {table}")
            return cur.fetchone()[0]


# ---------------------------------------------------------------- profiles

def test_create_profile_success_issues_server_id(client):
    payload = _probe_payload(10)
    resp = client.post(
        "/api/v1/person-profiles",
        files={
            "profile": ("profile.json", json.dumps(payload), "application/json"),
            "cover": ("cover.png", _png_bytes(), "image/png"),
        },
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["human_id"].startswith("H")
    assert body["cover_available"] is True
    assert "feature" not in body

    # No duplicate rejection in the new contract: server issues a fresh id.
    again = client.post(
        "/api/v1/person-profiles",
        files={
            "profile": ("profile.json", json.dumps(payload), "application/json"),
        },
    )
    assert again.status_code == 201, again.text
    assert again.json()["human_id"] != body["human_id"]


def test_create_profile_invalid_vector(client):
    payload = _probe_payload(10)
    payload["features"] = [[0.0] * 512]
    resp = client.post(
        "/api/v1/person-profiles",
        files={"profile": ("profile.json", json.dumps(payload), "application/json")},
    )
    assert resp.status_code == 422
    assert resp.json()["code"] == "invalid_vector"


def _probe_body(dim, camera="door-cam-1"):
    return {
        "camera_id": camera,
        "action": "in",
        "started_at": "2026-12-18T08:00:00.000Z",
        "ended_at": "2026-12-18T08:00:10.000Z",
        "captured_at": [
            "2026-12-18T08:00:01.000Z",
            "2026-12-18T08:00:02.000Z",
            "2026-12-18T08:00:03.000Z",
        ],
        "features": [_basis(dim)] * 3,
    }


def _unused_dims(client, count=2):
    pool = client.app.state.pool
    used = set()
    with pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT feature::text FROM person_templates")
            for (text,) in cur.fetchall():
                values = [float(v) for v in text.strip("[]").split(",") if v]
                used.update(i for i, v in enumerate(values) if abs(v) > 0.5)
    free = [i for i in range(512) if i not in used]
    return free[:count]


def test_exists_hit_and_miss(client):
    hit_dim, miss_dim = _unused_dims(client, 2)
    payload = _probe_payload(hit_dim)
    payload["captured_at"] = _probe_body(hit_dim)["captured_at"]
    payload["features"] = [_basis(hit_dim)] * 3
    created = client.post(
        "/api/v1/person-profiles",
        files={"profile": ("profile.json", json.dumps(payload), "application/json")},
    )
    assert created.status_code == 201, created.text
    enrolled = created.json()["human_id"]

    hit = client.post("/api/v1/person-profiles/exists", json=_probe_body(hit_dim, "door-hit"))
    assert hit.status_code == 200, hit.text
    body = hit.json()
    assert body["exists"] is True
    assert body["decision"] == "matched"
    assert body["human_id"] == enrolled
    assert body["similarity"] == pytest.approx(1.0)
    assert body["metric"] == "cosine"

    miss = client.post("/api/v1/person-profiles/exists", json=_probe_body(miss_dim, "door-miss"))
    assert miss.status_code == 200, miss.text
    miss_body = miss.json()
    assert miss_body["exists"] is False
    assert miss_body["human_id"] is None
    assert miss_body["decision"] == "no_match"


def test_exists_threshold_out_of_range(client):
    body = _probe_body(22)
    body["thresholds"] = {"best_score": 1.5}
    resp = client.post("/api/v1/person-profiles/exists", json=body)
    assert resp.status_code == 422
    assert resp.json()["code"] == "validation_error"
    legacy = {"feature": _basis(22), "similarity_threshold": 0.85}
    assert client.post("/api/v1/person-profiles/exists", json=legacy).status_code == 422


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


@pytest.fixture
def analysis_client(tmp_path):
    from fastapi.testclient import TestClient

    settings = replace(Settings.from_env(), media_root=str(tmp_path), video_analysis_enabled=True)
    with TestClient(create_app(settings)) as test_client:
        yield test_client


@pytest.mark.parametrize("action", ["in", "out", "interaction"])
def test_analysis_upload(analysis_client, video_bytes, action, monkeypatch):
    from app.video_analysis import client as provider
    monkeypatch.setattr(provider, "infer", lambda *a, **kw: pytest.fail("inline model call"))
    payload = _manifest(action, None, action == "interaction")
    resp = _upload(analysis_client, payload, video_bytes)
    assert resp.status_code == 201
    body = resp.json()
    assert set(body) == {"event_id", "recording_id", "action", "action_detail_ids"}
    assert len(body["action_detail_ids"]) == (5 if action == "interaction" else 0)
    with analysis_client.app.state.pool.connection() as db:
        assert db.execute("SELECT kind,status FROM video_analyses WHERE event_id=%s",
                          (body["event_id"],)).fetchall() == [
                              ("interaction" if action == "interaction" else "description", "pending")]


def test_disabled_no_task(client, video_bytes):
    event_id = _upload(client, _manifest(human_id=None), video_bytes).json()["event_id"]
    with client.app.state.pool.connection() as db:
        assert not db.execute("SELECT 1 FROM video_analyses WHERE event_id=%s", (event_id,)).fetchone()


@pytest.mark.parametrize("failure", ["stage", "move", "rollback", "committed", "unknown"])
def test_media_publication(analysis_client, video_bytes, tmp_path, monkeypatch, failure):
    pool = analysis_client.app.state.pool
    before = _count(pool, "video_analyses")
    if failure == "stage":
        def fail_write(*args):
            raise OSError
        monkeypatch.setattr(events, "write_staged", fail_write)
    elif failure == "move":
        real = events.finalize_files
        def fail_move(root, moves):
            real(root, moves[:3])
            assert _count(pool, "video_analyses") == before
            raise OSError
        monkeypatch.setattr(events, "finalize_files", fail_move)
    else:
        original = pool.connection
        @contextmanager
        def interrupted():
            monkeypatch.setattr(pool, "connection", original)
            with original() as conn:
                # A nested transaction makes the outer context control COMMIT.
                conn.execute("SELECT 1")
                yield conn
                if failure == "rollback":
                    raise psycopg.OperationalError()
            raise psycopg.OperationalError()
        monkeypatch.setattr(pool, "connection", interrupted)
        if failure == "unknown":
            monkeypatch.setattr(events, "_commit_status", lambda *a: "unknown")
    resp = _upload(analysis_client, _manifest(human_id=None), video_bytes)
    assert resp.status_code == (201 if failure == "committed" else 503)
    committed = failure in ("committed", "unknown")
    assert _count(pool, "video_analyses") == before + int(committed)
    assert len([p for p in tmp_path.rglob("*") if p.is_file()]) == (13 if committed else 0)
    assert not (tmp_path / ".staging").exists()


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
    assert rows[0][2].endswith("original/keyframes/20261218T090500000Z.jpg")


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
    bad_manifest = _manifest(action="in", with_detail=False)
    files = [
        ("manifest", ("manifest.json", json.dumps(bad_manifest), "application/json")),
        ("original_files", (bad_manifest["recording"]["file_name"], b"not a real video", "video/mp4")),
        ("annotated_files", (bad_manifest["recording"]["file_name"], b"not a real video", "video/mp4")),
    ]
    resp = client.post("/api/v1/edge/recordings", files=files)
    assert resp.status_code == 422, resp.text
    assert resp.json()["code"] == "invalid_media"
    assert _count(pool, "recordings") == before

"""Media delivery integration tests against a real PostgreSQL database.

Run inside the application container after migrations 001-003, e.g.:
    docker exec bayhack-backend python -m pytest tests/test_media_delivery_integration.py -q
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

import pytest

from app.main import app
from app.domain.validation import feature_to_pgvector, timestamp_file_stem


def _suffix() -> str:
    return uuid.uuid4().hex[:8]


def _dt(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def client_pool_root():
    from fastapi.testclient import TestClient

    with TestClient(app) as client:
        yield client, app.state.pool, Path(app.state.settings.media_root)


def _insert_person(pool, human_id: str, cover_path=None) -> None:
    vec = [0.0] * 512
    vec[1] = 1.0
    with pool.connection() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO person_profiles (human_id, feature, cover_path, first_seen_at) "
                    "VALUES (%s, %s::vector, %s, %s)",
                    (human_id, feature_to_pgvector(vec), cover_path, _dt("2026-12-17T08:00:00Z")),
                )


def _insert_recording_event(pool, human_id, started, file_path):
    with pool.connection() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO recordings (started_at, ended_at, human_id, action, file_path) "
                    "VALUES (%s, %s, %s, %s, %s) RETURNING id",
                    (
                        started - timedelta(minutes=5) if started else None,
                        started + timedelta(minutes=5) if started else None,
                        human_id,
                        "interaction",
                        file_path,
                    ),
                )
                recording_id = cur.fetchone()[0]
                cur.execute(
                    "INSERT INTO events (human_id, action, camera_id, started_at, ended_at, recording_id) "
                    "VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
                    (human_id, "interaction", "shelf-cam-1", started, started + timedelta(minutes=2) if started else None, recording_id),
                )
                event_id = cur.fetchone()[0]
    return recording_id, event_id


def _insert_detail(pool, event_id, *, shelf_id="E3", levels=3, image_path=None, started=None):
    if image_path is None:
        stamp = timestamp_file_stem(started or _dt("2026-12-18T09:10:00Z"))
        image_path = f"action-details/{event_id}/{stamp}.jpg"
    with pool.connection() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO action_details (event_id, shelf_id, levels, image_path) "
                    "VALUES (%s, %s, %s, %s) RETURNING id",
                    (event_id, shelf_id, levels, image_path),
                )
                return cur.fetchone()[0]


def _write(root: Path, rel: str, data: bytes) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _table_counts(pool) -> dict:
    counts = {}
    with pool.connection() as conn:
        with conn.cursor() as cur:
            for table in ("person_profiles", "recordings", "events", "action_details"):
                cur.execute(f"SELECT COUNT(*) FROM {table}")
                counts[table] = cur.fetchone()[0]
    return counts


def test_recording_full_range_and_head(client_pool_root):
    client, pool, root = client_pool_root
    suffix = _suffix()
    human_id = f"person-{suffix}"
    _insert_person(pool, human_id)
    data = bytes(i % 251 for i in range(1000))
    rel = f"recordings/{suffix}/source.mp4"
    _write(root, rel, data)
    recording_id, _event_id = _insert_recording_event(pool, human_id, _dt("2026-12-18T09:10:00Z"), rel)
    url = f"/api/v1/recordings/{recording_id}/media"

    resp = client.get(url)
    assert resp.status_code == 200, resp.text
    assert resp.content == data
    assert resp.headers["content-length"] == "1000"
    assert resp.headers["accept-ranges"] == "bytes"
    assert resp.headers["cache-control"] == "private, max-age=0"
    assert resp.headers["content-type"] == "video/mp4"
    assert rel.encode() not in resp.content

    resp = client.get(url, headers={"Range": "bytes=0-99"})
    assert resp.status_code == 206
    assert resp.content == data[:100]
    assert resp.headers["content-range"] == "bytes 0-99/1000"
    assert resp.headers["content-length"] == "100"

    resp = client.get(url, headers={"Range": "bytes=900-"})
    assert resp.status_code == 206
    assert resp.content == data[900:]
    assert resp.headers["content-range"] == "bytes 900-999/1000"

    resp = client.get(url, headers={"Range": "bytes=999-9999"})
    assert resp.status_code == 206 and resp.content == data[999:]
    assert resp.headers["content-range"] == "bytes 999-999/1000"

    resp = client.head(url, headers={"Range": "bytes=0-9"})
    assert resp.status_code == 206
    assert resp.content == b""
    assert resp.headers["content-range"] == "bytes 0-9/1000"


@pytest.mark.parametrize(
    "range_header",
    ["bytes=1000-", "bytes=50-10", "bytes=0-1,5-6", "bytes=-5", "bytes=abc"],
)
def test_recording_invalid_range_416(client_pool_root, range_header):
    client, pool, root = client_pool_root
    suffix = _suffix()
    human_id = f"person-{suffix}"
    _insert_person(pool, human_id)
    rel = f"recordings/{suffix}/source.mp4"
    _write(root, rel, b"x" * 1000)
    recording_id, _ = _insert_recording_event(pool, human_id, _dt("2026-12-18T09:10:00Z"), rel)
    resp = client.get(f"/api/v1/recordings/{recording_id}/media", headers={"Range": range_header})
    assert resp.status_code == 416, resp.text
    assert resp.json()["code"] == "range_not_satisfiable"
    assert resp.headers["content-range"] == "bytes */1000"
    assert rel not in resp.text


def test_recording_not_found_and_media_missing(client_pool_root):
    client, pool, root = client_pool_root
    suffix = _suffix()
    human_id = f"person-{suffix}"
    _insert_person(pool, human_id)
    with pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COALESCE(MAX(id), 0) FROM recordings")
            missing_id = cur.fetchone()[0] + 1000000
    resp = client.get(f"/api/v1/recordings/{missing_id}/media")
    assert resp.status_code == 404 and resp.json()["code"] == "not_found"

    absent_rel = f"recordings/{suffix}/absent.mp4"
    rec_id, _ = _insert_recording_event(pool, human_id, _dt("2026-12-18T09:10:00Z"), absent_rel)
    resp = client.get(f"/api/v1/recordings/{rec_id}/media")
    assert resp.status_code == 404 and resp.json()["code"] == "media_missing"
    assert absent_rel not in resp.text

    for empty_key in (None, ""):
        rec_id, _ = _insert_recording_event(pool, human_id, _dt("2026-12-18T09:20:00Z"), empty_key)
        resp = client.get(f"/api/v1/recordings/{rec_id}/media")
        assert resp.status_code == 404 and resp.json()["code"] == "media_missing"


def test_recording_key_escaping_root_is_missing(client_pool_root):
    client, pool, root = client_pool_root
    suffix = _suffix()
    human_id = f"person-{suffix}"
    _insert_person(pool, human_id)
    secret = root.parent / f"escape-{suffix}.mp4"
    secret.write_bytes(b"TOP-SECRET-BYTES")
    try:
        rec_id, _ = _insert_recording_event(pool, human_id, _dt("2026-12-18T09:10:00Z"), f"../escape-{suffix}.mp4")
        resp = client.get(f"/api/v1/recordings/{rec_id}/media")
        assert resp.status_code == 404
        assert resp.json()["code"] == "media_missing"
        assert b"TOP-SECRET-BYTES" not in resp.content
    finally:
        secret.unlink(missing_ok=True)


def test_frame_media(client_pool_root):
    client, pool, root = client_pool_root
    suffix = _suffix()
    human_id = f"person-{suffix}"
    _insert_person(pool, human_id)
    _rec, event_id = _insert_recording_event(pool, human_id, _dt("2026-12-18T09:10:00Z"), f"recordings/{suffix}/s.mp4")
    _rec2, other_event_id = _insert_recording_event(pool, human_id, _dt("2026-12-18T09:30:00Z"), f"recordings/{suffix}/s2.mp4")
    image = b"\xff\xd8\xff\xe0fake-jpeg-bytes"
    rel = f"action-details/{event_id}/{suffix}.jpg"
    _write(root, rel, image)
    detail_id = _insert_detail(pool, event_id, image_path=rel)

    resp = client.get(f"/api/v1/events/{event_id}/action-details/{detail_id}/media")
    assert resp.status_code == 200, resp.text
    assert resp.content == image
    assert resp.headers["content-type"] == "image/jpeg"
    assert resp.headers["cache-control"] == "private, max-age=300"
    assert rel.encode() not in resp.content

    # Detail id belongs to another event.
    resp = client.get(f"/api/v1/events/{other_event_id}/action-details/{detail_id}/media")
    assert resp.status_code == 404 and resp.json()["code"] == "not_found"

    resp = client.get(f"/api/v1/events/{event_id}/action-details/999999999/media")
    assert resp.status_code == 404 and resp.json()["code"] == "not_found"

    missing_detail = _insert_detail(pool, event_id, image_path=f"action-details/{event_id}/missing-{suffix}.jpg")
    resp = client.get(f"/api/v1/events/{event_id}/action-details/{missing_detail}/media")
    assert resp.status_code == 404 and resp.json()["code"] == "media_missing"


def test_cover_media(client_pool_root):
    client, pool, root = client_pool_root
    suffix = _suffix()
    human_id = f"person-{suffix}"
    image = b"\x89PNG\r\n\x1a\nfake-png"
    rel = f"person-covers/{human_id}.png"
    _write(root, rel, image)
    _insert_person(pool, human_id, cover_path=rel)

    resp = client.get(f"/api/v1/person-profiles/{quote(human_id, safe='')}/cover/media")
    assert resp.status_code == 200, resp.text
    assert resp.content == image
    assert resp.headers["content-type"] == "image/png"
    assert resp.headers["cache-control"] == "private, max-age=300"
    assert rel.encode() not in resp.content

    resp = client.get(f"/api/v1/person-profiles/person-{suffix}-missing/cover/media")
    assert resp.status_code == 404 and resp.json()["code"] == "not_found"

    no_cover = f"person-{suffix}-nocover"
    _insert_person(pool, no_cover, cover_path=None)
    resp = client.get(f"/api/v1/person-profiles/{quote(no_cover, safe='')}/cover/media")
    assert resp.status_code == 404 and resp.json()["code"] == "media_missing"

    empty_cover = f"person-{suffix}-empty"
    _insert_person(pool, empty_cover, cover_path="")
    resp = client.get(f"/api/v1/person-profiles/{quote(empty_cover, safe='')}/cover/media")
    assert resp.status_code == 404 and resp.json()["code"] == "media_missing"


def test_media_requests_are_read_only(client_pool_root):
    client, pool, root = client_pool_root
    suffix = _suffix()
    human_id = f"person-{suffix}"
    image_rel = f"person-covers/{human_id}.jpg"
    _write(root, image_rel, b"jpeg-bytes")
    _insert_person(pool, human_id, cover_path=image_rel)
    rec_rel = f"recordings/{suffix}/source.mp4"
    rec_path = _write(root, rec_rel, b"v" * 500)
    recording_id, event_id = _insert_recording_event(pool, human_id, _dt("2026-12-18T09:10:00Z"), rec_rel)
    stamp = timestamp_file_stem(_dt("2026-12-18T09:10:00Z"))
    frame_rel = f"action-details/{event_id}/{stamp}.jpg"
    frame_path = _write(root, frame_rel, b"frame-bytes")
    detail_id = _insert_detail(pool, event_id, image_path=frame_rel)

    before_counts = _table_counts(pool)
    before_files = {p: p.stat().st_size for p in (rec_path, frame_path, root / image_rel)}
    assert client.get(f"/api/v1/recordings/{recording_id}/media").status_code == 200
    assert client.get(f"/api/v1/recordings/{recording_id}/media", headers={"Range": "bytes=0-9"}).status_code == 206
    assert client.get(f"/api/v1/events/{event_id}/action-details/{detail_id}/media").status_code == 200
    assert client.get(f"/api/v1/person-profiles/{quote(human_id, safe='')}/cover/media").status_code == 200
    assert _table_counts(pool) == before_counts
    assert {p: p.stat().st_size for p in before_files} == before_files

"""Frontend read API integration tests against a real PostgreSQL database.

Run inside the application container after migrations 001-003, e.g.:
    docker exec bayhack-backend python -m pytest tests/test_frontend_read_integration.py -q
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import pytest
from psycopg.types.json import Jsonb

from app.main import app
from app.domain.validation import feature_to_pgvector, timestamp_file_stem


def _suffix() -> str:
    return uuid.uuid4().hex[:8]


def _dt(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def client_and_pool():
    from fastapi.testclient import TestClient

    with TestClient(app) as client:
        yield client, app.state.pool


def _insert_person(pool, human_id: str, cover: bool = False) -> None:
    with pool.connection() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO person_profiles (human_id, cover_path, first_seen_at) "
                    "VALUES (%s, %s, %s)",
                    (
                        human_id,
                        f"person-covers/{human_id}.jpg" if cover else None,
                        _dt("2026-12-17T08:00:00Z"),
                    ),
                )


def _insert_event(
    pool,
    human_id,
    action,
    started,
    *,
    camera_id="shelf-cam-1",
    shelf_id=None,
    levels=None,
    detail_rows=None,
    recording_file="recordings/x/source.mp4",
    duration_minutes=2,
):
    ended = started + timedelta(minutes=duration_minutes) if started else None
    rec_started = started - timedelta(minutes=5) if started else None
    rec_ended = ended + timedelta(minutes=3) if ended else None
    with pool.connection() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO recordings (started_at, ended_at, human_id, action, file_path) "
                    "VALUES (%s, %s, %s, %s, %s) RETURNING id",
                    (rec_started, rec_ended, human_id, action, recording_file),
                )
                recording_id = cur.fetchone()[0]
                if detail_rows is not None:
                    rows = detail_rows
                elif action == "interaction":
                    rows = [{"shelf_id": shelf_id, "levels": levels}] * 5
                else:
                    rows = []
                if action == "interaction":
                    eff_shelf = rows[0].get("shelf_id") if rows else shelf_id
                    eff_levels = rows[0].get("levels") if rows else levels
                    if eff_levels is None:
                        eff_levels = -1
                    eff_reasons = []
                    if eff_levels == -1:
                        eff_reasons.append("level_unknown")
                    if eff_shelf is None:
                        eff_shelf = None
                        eff_reasons.append("shelf_unknown")
                        eff_levels = -1
                    if len(rows) < 5:
                        eff_reasons.append("insufficient_frames")
                else:
                    eff_shelf, eff_levels, eff_reasons = None, None, []
                cur.execute(
                    "INSERT INTO events (human_id, action, camera_id, started_at, ended_at, recording_id, shelf_id, levels, review_reasons) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::text[]) RETURNING id",
                    (human_id, action, camera_id, started, ended, recording_id, eff_shelf, eff_levels, eff_reasons),
                )
                event_id = cur.fetchone()[0]
                detail_ids = []
                base = started if started is not None else _dt("2026-12-18T09:00:00Z")
                for i, row in enumerate(rows):
                    image_path = row.get("image_path")
                    if image_path is None and "image_path" not in row:
                        stamp = timestamp_file_stem(base + timedelta(seconds=3 * i))
                        image_path = f"action-details/{event_id}/{stamp}.jpg"
                    cur.execute(
                        "INSERT INTO action_details (event_id, shelf_id, levels, image_path) "
                        "VALUES (%s, %s, %s, %s) RETURNING id",
                        (event_id, row.get("shelf_id"), row.get("levels"), image_path),
                    )
                    detail_ids.append(cur.fetchone()[0])
    return {"event_id": event_id, "recording_id": recording_id, "detail_ids": detail_ids}


def _table_counts(pool) -> dict:
    counts = {}
    with pool.connection() as conn:
        with conn.cursor() as cur:
            for table in ("person_profiles", "recordings", "events", "action_details"):
                cur.execute(f"SELECT COUNT(*) FROM {table}")
                counts[table] = cur.fetchone()[0]
    return counts


def _missing_event_id(pool) -> int:
    with pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COALESCE(MAX(id), 0) FROM events")
            return cur.fetchone()[0] + 1000000


def test_event_list_pagination_filters_and_fields(client_and_pool):
    client, pool = client_and_pool
    suffix = _suffix()
    human_id = f"person-{suffix}"
    camera_id = f"cam-{suffix}"
    shelf_id = 3
    _insert_person(pool, human_id, cover=True)
    rec_file = f"recordings/{suffix}/source.mp4"
    e1 = _insert_event(pool, human_id, "in", _dt("2026-12-18T09:00:00Z"), camera_id=camera_id, recording_file=rec_file)
    e2 = _insert_event(pool, human_id, "out", _dt("2026-12-18T09:10:00Z"), camera_id=camera_id, recording_file=rec_file)
    e3 = _insert_event(pool, human_id, "interaction", _dt("2026-12-18T09:20:00Z"), camera_id=camera_id, shelf_id=shelf_id, levels=3, recording_file=rec_file)

    resp = client.get("/api/v1/events", params={"human_id": human_id, "limit": 2})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert [i["id"] for i in body["items"]] == [e3["event_id"], e2["event_id"]]
    assert body["next_cursor"] == str(e2["event_id"])
    interaction = body["items"][0]
    assert interaction["shelf_id"] == shelf_id
    assert interaction["levels"] == 3
    assert interaction["duration_ms"] == 120000
    assert interaction["recording_id"] == e3["recording_id"]
    assert "file_path" not in interaction and "image_path" not in interaction
    assert rec_file not in resp.text and "action-details/" not in resp.text

    resp2 = client.get("/api/v1/events", params={"human_id": human_id, "limit": 2, "cursor": body["next_cursor"]})
    assert resp2.status_code == 200, resp2.text
    assert [i["id"] for i in resp2.json()["items"]] == [e1["event_id"]]
    assert resp2.json()["next_cursor"] is None
    assert resp2.json()["items"][0]["shelf_id"] is None

    def ids(params):
        r = client.get("/api/v1/events", params=params)
        assert r.status_code == 200, r.text
        return [i["id"] for i in r.json()["items"]]

    assert ids({"human_id": human_id, "action": "interaction", "shelf_id": shelf_id, "levels": 3}) == [e3["event_id"]]
    assert ids({"human_id": human_id, "action": "in"}) == [e1["event_id"]]
    assert ids({"camera_id": camera_id}) == [e3["event_id"], e2["event_id"], e1["event_id"]]
    assert ids({"recording_id": e2["recording_id"]}) == [e2["event_id"]]
    assert ids({"human_id": human_id, "time_from": "2026-12-18T09:05:00.000Z", "time_to": "2026-12-18T09:15:00.000Z"}) == [e2["event_id"]]


def test_event_list_validation_errors(client_and_pool):
    client, _pool = client_and_pool
    cases = [
        ({"bogus": "1"}, "bogus"),
        ({"action": "enter"}, "action"),
        ({"limit": "0"}, "limit"),
        ({"limit": "101"}, "limit"),
        ({"limit": "x"}, "limit"),
        ({"cursor": "-1"}, "cursor"),
        ({"levels": "21"}, "levels"),
        ({"levels": "0"}, "levels"),
        ({"recording_id": "0"}, "recording_id"),
        ({"time_from": "2026-12-18T00:00:00.000Z", "time_to": "2026-12-18T00:00:00.000Z"}, "time_to"),
        ({"time_from": "2026-12-18"}, "time_from"),
    ]
    for params, field in cases:
        resp = client.get("/api/v1/events", params=params)
        assert resp.status_code == 422, (params, resp.text)
        body = resp.json()
        assert body["code"] == "validation_error"
        assert body["details"][0]["field"] == field
    dup = client.get("/api/v1/events", params=[("limit", "1"), ("limit", "2")])
    assert dup.status_code == 422 and dup.json()["details"][0]["field"] == "limit"


def test_shelf_and_levels_must_match_same_row(client_and_pool):
    client, pool = client_and_pool
    suffix = _suffix()
    human_id = f"person-{suffix}"
    shelf_a, shelf_b = 3, 4
    _insert_person(pool, human_id)
    ev = _insert_event(
        pool, human_id, "interaction", _dt("2026-12-18T10:00:00Z"),
        detail_rows=[{"shelf_id": shelf_a, "levels": 4}, {"shelf_id": shelf_b, "levels": 3}],
    )
    def ids(params):
        r = client.get("/api/v1/events", params=params)
        assert r.status_code == 200, r.text
        return [i["id"] for i in r.json()["items"]]

    assert ids({"human_id": human_id, "shelf_id": shelf_a, "levels": 3}) == []
    assert ids({"human_id": human_id, "shelf_id": shelf_a, "levels": 4}) == [ev["event_id"]]
    # Event-level shelf/levels are authoritative; the second detail row (B/3) does not leak.
    assert ids({"human_id": human_id, "levels": 3}) == []
    # List item takes the first detail row (id smallest).
    item = client.get("/api/v1/events", params={"human_id": human_id}).json()["items"][0]
    assert item["shelf_id"] == shelf_a and item["levels"] == 4


def test_event_list_null_duration(client_and_pool):
    client, pool = client_and_pool
    suffix = _suffix()
    human_id = f"person-{suffix}"
    _insert_person(pool, human_id)
    _insert_event(pool, human_id, "in", None)
    resp = client.get("/api/v1/events", params={"human_id": human_id})
    assert resp.status_code == 200, resp.text
    item = resp.json()["items"][0]
    assert item["started_at"] is None and item["duration_ms"] is None


def test_event_detail_interaction(client_and_pool):
    client, pool = client_and_pool
    suffix = _suffix()
    human_id = f"person-{suffix}"
    _insert_person(pool, human_id, cover=True)
    rec_file = f"recordings/{suffix}/clip.mp4"
    ev = _insert_event(pool, human_id, "interaction", _dt("2026-12-18T09:10:00Z"), shelf_id=3, levels=3, recording_file=rec_file)
    resp = client.get(f"/api/v1/events/{ev['event_id']}")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["event"]["id"] == ev["event_id"]
    assert body["event"]["duration_ms"] == 120000
    rec = body["recording"]
    assert rec["id"] == ev["recording_id"]
    assert rec["duration_ms"] == 600000
    assert rec["media_available"] is True
    assert rec["media_url"] == f"/api/v1/recordings/{ev['recording_id']}/media"
    assert rec["offset_seconds"] == 300
    frames = body["frames"]
    assert [f["frame_index"] for f in frames] == [1, 2, 3, 4, 5]
    assert [f["id"] for f in frames] == ev["detail_ids"]
    assert frames[0]["captured_at"] == "2026-12-18T09:10:00.000Z"
    assert frames[0]["frame_offset_seconds"] == 300
    assert frames[1]["captured_at"] == "2026-12-18T09:10:03.000Z"
    assert frames[0]["image_available"] is True
    assert frames[0]["image_url"] == f"/api/v1/events/{ev['event_id']}/action-details/{ev['detail_ids'][0]}/media"
    assert body["person"] == {
        "human_id": human_id,
        "cover_available": True,
        "cover_url": f"/api/v1/person-profiles/{quote(human_id, safe='')}/cover/media",
    }
    assert rec_file not in resp.text and f"person-covers/{human_id}.jpg" not in resp.text


@pytest.mark.parametrize("verdict", ["consistent", "inconsistent", "inconclusive", None])
def test_video_analysis_read_only(client_and_pool, verdict):
    client, pool = client_and_pool
    ev = _insert_event(pool, None, "interaction" if verdict else "out", _dt("2026-12-18T09:10:00Z"),
                       shelf_id=3, levels=3)
    event_id = ev["event_id"]
    url = f"/api/v1/events/{event_id}"
    original = client.get(url).json()
    assert original["video_analysis"] is None
    with pool.connection() as db:
        db.execute("INSERT INTO video_analyses(event_id,kind,model) VALUES (%s,%s,'internal-only')",
                   (event_id, "interaction" if verdict else "description"))
    for status, change in [
        ("pending", None),
        ("running", "status='running',worker_id='private',lease_token=gen_random_uuid(),lease_expires_at=now()"),
        ("failed", "status='failed',worker_id=NULL,lease_token=NULL,lease_expires_at=NULL,"
                   "error_code='model_timeout',finished_at=now()"),
    ]:
        if change:
            with pool.connection() as db:
                db.execute(f"UPDATE video_analyses SET {change} WHERE event_id=%s", (event_id,))
        analysis = client.get(url).json()["video_analysis"]
        assert analysis["status"] == status
        assert analysis["description"] is analysis["interaction_review"] is None
        assert bool(analysis["finished_at"]) == (status == "failed")
        assert analysis["error_code"] == ("model_timeout" if status == "failed" else None)

    level = {"inconsistent": 2, "consistent": 3}.get(verdict)
    review = {
        "verdict": verdict, "private": "internal-only",
        "observed": {"contact": "yes", "shelf_id": 3, "levels": level, "start_ms": 0, "end_ms": 500},
        "checks": {k: {"verdict": verdict if k == "levels" else "consistent", "reason": "核对依据"}
                   for k in ("action", "time_window", "shelf_id", "levels")},
        "evidence": [{"start_ms": 0, "end_ms": 500, "note": "接触货架", "frame_indices": []}],
    }
    with pool.connection() as db:
        db.execute("UPDATE video_analyses SET status='completed',description='视频描述',"
                   "interaction_review=%s,error_code=NULL WHERE event_id=%s",
                   (Jsonb(review) if verdict else None, event_id))
        query = "SELECT * FROM video_analyses WHERE event_id=%s"
        before = db.execute(query, (event_id,)).fetchone()
    response = client.get(url)
    assert "internal-only" not in response.text
    data = response.json()
    assert data == client.get(url).json()
    assert {**data, "video_analysis": None} == original
    analysis = data["video_analysis"]
    assert analysis["status"] == "completed" and analysis["finished_at"].endswith("Z")
    assert analysis["description"] == "视频描述" and analysis["error_code"] is None
    if verdict:
        assert data["event"]["levels"] == 3 and all(f["levels"] == 3 for f in data["frames"])
        assert analysis["interaction_review"]["observed"]["levels"] == level
        assert analysis["interaction_review"]["verdict"] == verdict
    else:
        assert analysis["interaction_review"] is None
    assert "video_analysis" not in client.get("/api/v1/events").text
    assert "video_analysis" not in client.get("/api/v1/home/summary").text
    with pool.connection() as db:
        assert db.execute(query, (event_id,)).fetchone() == before


def test_event_detail_variants_and_errors(client_and_pool):
    client, pool = client_and_pool
    suffix = _suffix()
    human_id = f"person-{suffix}"
    _insert_person(pool, human_id, cover=False)
    in_ev = _insert_event(pool, human_id, "in", _dt("2026-12-18T08:00:00Z"))
    body = client.get(f"/api/v1/events/{in_ev['event_id']}").json()
    assert body["frames"] == []
    assert body["person"]["cover_available"] is False
    assert body["person"]["cover_url"] is None

    anon = _insert_event(pool, None, "in", _dt("2026-12-18T08:10:00Z"))
    body = client.get(f"/api/v1/events/{anon['event_id']}").json()
    assert body["person"] is None

    resp = client.get(f"/api/v1/events/{_missing_event_id(pool)}")
    assert resp.status_code == 404 and resp.json()["code"] == "not_found"
    for bad in ("abc", "0", "-1"):
        resp = client.get(f"/api/v1/events/{bad}")
        assert resp.status_code == 422, (bad, resp.text)
        assert resp.json()["code"] == "validation_error"


def test_home_summary_window_counts_and_freshness(client_and_pool):
    client, pool = client_and_pool
    suffix = _suffix()
    human_id = f"person-{suffix}"
    _insert_person(pool, human_id)
    day = "2025-03-04"
    params = {"time_from": f"{day}T00:00:00.000Z", "time_to": "2025-03-05T00:00:00.000Z"}
    baseline = client.get("/api/v1/home/summary", params=params).json()
    _insert_event(pool, human_id, "in", _dt(f"{day}T09:00:00Z"))
    _insert_event(pool, human_id, "in", _dt(f"{day}T09:10:00Z"))
    _insert_event(pool, human_id, "out", _dt(f"{day}T09:20:00Z"))
    for minute in (30, 40, 50):
        _insert_event(pool, human_id, "interaction", _dt(f"{day}T10:{minute}:00Z"))
    _insert_event(pool, human_id, "in", None)  # null start: never counted
    future = _insert_event(pool, human_id, "in", _dt("2027-06-01T01:00:00Z"))

    resp = client.get(
        "/api/v1/home/summary",
        params={"time_from": f"{day}T00:00:00.000Z", "time_to": "2025-03-05T00:00:00.000Z"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["window"] == {"time_from": f"{day}T00:00:00.000Z", "time_to": "2025-03-05T00:00:00.000Z"}
    assert body["in_count"] - baseline["in_count"] == 2
    assert body["out_count"] - baseline["out_count"] == 1
    assert body["interaction_count"] - baseline["interaction_count"] == 3
    assert body["total_count"] - baseline["total_count"] == 6
    assert body["latest_event_at"] == "2027-06-01T01:00:00.000Z"
    assert body["recent_events"][0]["id"] == future["event_id"]
    assert body["generated_at"].endswith("Z")
    for item in body["recent_events"]:
        assert "file_path" not in item and "image_path" not in item


def test_home_summary_defaults_and_validation(client_and_pool):
    client, _pool = client_and_pool
    resp = client.get("/api/v1/home/summary")
    assert resp.status_code == 200, resp.text
    window = resp.json()["window"]
    start = datetime.strptime(window["time_from"], "%Y-%m-%dT%H:%M:%S.%fZ")
    end = datetime.strptime(window["time_to"], "%Y-%m-%dT%H:%M:%S.%fZ")
    assert end - start == timedelta(days=1)
    assert (start.hour, start.minute, start.second) == (0, 0, 0)
    resp = client.get("/api/v1/home/summary", params={"time_from": "2026-12-18T00:00:00.000Z"})
    assert resp.status_code == 422 and resp.json()["details"][0]["field"] == "time_to"
    resp = client.get("/api/v1/home/summary", params={"time_to": "2026-12-18T00:00:00.000Z"})
    assert resp.status_code == 422 and resp.json()["details"][0]["field"] == "time_from"
    resp = client.get("/api/v1/home/summary", params={"bogus": "1"})
    assert resp.status_code == 422


def test_person_list_derived_fields_and_pagination(client_and_pool):
    client, pool = client_and_pool
    suffix = _suffix()
    human_id = f"person-{suffix}"
    _insert_person(pool, human_id, cover=True)
    _insert_event(pool, human_id, "in", _dt("2026-12-18T08:00:00Z"))
    _insert_event(pool, human_id, "out", _dt("2026-12-18T08:30:00Z"))
    last = _insert_event(pool, human_id, "interaction", _dt("2026-12-18T09:00:00Z"))

    resp = client.get("/api/v1/person-profiles", params={"human_id": human_id})
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert len(items) == 1 and resp.json()["next_cursor"] is None
    item = items[0]
    assert item["human_id"] == human_id
    assert item["event_count"] == 3
    assert item["latest_event_id"] == last["event_id"]
    assert item["latest_action"] == "interaction"
    assert item["latest_started_at"] == "2026-12-18T09:00:00.000Z"
    assert item["cover_available"] is True
    assert item["cover_url"] == f"/api/v1/person-profiles/{quote(human_id, safe='')}/cover/media"
    assert "feature" not in item and "cover_path" not in item
    assert f"person-covers/{human_id}.jpg" not in resp.text

    empty_human = f"person-{_suffix()}"
    _insert_person(pool, empty_human)
    item = client.get("/api/v1/person-profiles", params={"human_id": empty_human}).json()["items"][0]
    assert item["latest_event_id"] is None and item["latest_action"] is None
    assert item["latest_started_at"] is None and item["event_count"] == 0
    assert item["cover_available"] is False and item["cover_url"] is None

    page1 = client.get("/api/v1/person-profiles", params={"limit": 2}).json()
    assert len(page1["items"]) == 2 and page1["next_cursor"] == str(page1["items"][-1]["id"])
    page2 = client.get("/api/v1/person-profiles", params={"limit": 2, "cursor": page1["next_cursor"]}).json()
    assert all(i["id"] < page1["items"][-1]["id"] for i in page2["items"])

    for params in ({"limit": "0"}, {"cursor": "-1"}, {"bogus": "1"}):
        assert client.get("/api/v1/person-profiles", params=params).status_code == 422


def test_person_detail_recent_events_and_encoding(client_and_pool):
    client, pool = client_and_pool
    suffix = _suffix()
    human_id = f"person-{suffix}"
    _insert_person(pool, human_id)
    event_ids = [
        _insert_event(pool, human_id, "in", _dt("2026-12-18T08:00:00Z") + timedelta(minutes=i))["event_id"]
        for i in range(12)
    ]
    resp = client.get(f"/api/v1/person-profiles/{quote(human_id, safe='')}")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["event_count"] == 12
    assert [e["id"] for e in body["recent_events"]] == list(reversed(event_ids[-10:]))
    assert "feature" not in body and "cover_path" not in body

    resp = client.get(f"/api/v1/person-profiles/person-{_suffix()}-missing")
    assert resp.status_code == 404 and resp.json()["code"] == "not_found"

    tricky = f"p/{suffix} x"
    _insert_person(pool, tricky, cover=True)
    resp = client.get(f"/api/v1/person-profiles/{quote(tricky, safe='')}")
    assert resp.status_code == 200, resp.text
    assert resp.json()["human_id"] == tricky
    assert resp.json()["recent_events"] == []
    assert resp.json()["cover_url"] == f"/api/v1/person-profiles/{quote(tricky, safe='')}/cover/media"


def test_frontend_reads_are_read_only(client_and_pool):
    client, pool = client_and_pool
    before = _table_counts(pool)
    suffix = _suffix()
    human_id = f"person-{suffix}"
    _insert_person(pool, human_id)
    ev = _insert_event(pool, human_id, "interaction", _dt("2026-12-18T09:10:00Z"))
    before = _table_counts(pool)
    assert client.get("/api/v1/events").status_code == 200
    assert client.get(f"/api/v1/events/{ev['event_id']}").status_code == 200
    assert client.get("/api/v1/home/summary").status_code == 200
    assert client.get("/api/v1/person-profiles").status_code == 200
    assert client.get(f"/api/v1/person-profiles/{human_id}").status_code == 200
    assert client.get(f"/api/v1/events/{_missing_event_id(pool)}").status_code == 404
    assert _table_counts(pool) == before


def test_numeric_shelf_filter(client_and_pool):
    client, _ = client_and_pool
    for value in ("E3", "0", "-1", "3.0", "３", "2147483648", "3\n"):
        resp = client.get("/api/v1/events", params={"shelf_id": value})
        assert resp.status_code == 422 and resp.json()["details"][0]["field"] == "shelf_id"
    assert client.get("/api/v1/events?shelf_id=2147483647").status_code == 200

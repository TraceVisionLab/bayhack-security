"""Parcel tracking integration tests against a real PostgreSQL database.

Run inside the application container (or a venv pointing at a reachable
database) after migrations 001-003, e.g.:
    docker exec bayhack-backend python -m pytest tests/test_parcels_integration.py -q
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import psycopg
import pytest

from app.main import app
from app.domain.validation import feature_to_pgvector, timestamp_file_stem


def _suffix() -> str:
    return uuid.uuid4().hex[:8]


def _parcel_no() -> str:
    return f"000{_suffix()}123"


def _dt(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def client_and_pool():
    from fastapi.testclient import TestClient

    with TestClient(app) as client:
        yield client, app.state.pool


def _insert_person(pool, human_id: str, index: int, cover: bool = False) -> None:
    vec = [0.0] * 512
    vec[index] = 1.0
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


def _insert_event(pool, human_id, action, started, shelf_id=None, levels=None):
    ended = started + timedelta(minutes=2) if started is not None else None
    rec_started = started - timedelta(minutes=5) if started is not None else None
    rec_ended = ended + timedelta(minutes=3) if ended is not None else None
    with pool.connection() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO recordings (started_at, ended_at, human_id, action, file_path) "
                    "VALUES (%s, %s, %s, %s, %s) RETURNING id",
                    (rec_started, rec_ended, human_id, action, "recordings/x/source.mp4"),
                )
                recording_id = cur.fetchone()[0]
                if action == "interaction":
                    eff_shelf, eff_levels = shelf_id, (levels if levels is not None else -1)
                    eff_reasons = ["level_unknown"] if eff_levels == -1 else []
                    if eff_shelf is None:
                        eff_reasons = ["shelf_unknown", "level_unknown"]
                        eff_levels = -1
                else:
                    eff_shelf, eff_levels, eff_reasons = None, None, []
                cur.execute(
                    "INSERT INTO events (human_id, action, camera_id, started_at, ended_at, recording_id, shelf_id, levels, review_reasons) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::text[]) RETURNING id",
                    (human_id, action, "shelf-cam-1", started, ended, recording_id, eff_shelf, eff_levels, eff_reasons),
                )
                event_id = cur.fetchone()[0]
                if action == "interaction":
                    base = started if started is not None else _dt("2026-12-18T09:00:00Z")
                    for i in range(5):
                        stamp = timestamp_file_stem(base + timedelta(seconds=3 * i))
                        cur.execute(
                            "INSERT INTO action_details (event_id, shelf_id, levels, image_path) "
                            "VALUES (%s, %s, %s, %s)",
                            (event_id, shelf_id, levels, f"action-details/{event_id}/{stamp}.jpg"),
                        )
    return event_id


def _published_count(pool, start: datetime, end: datetime) -> int:
    # Coverage is global across the shared integration database, so callers
    # compare deltas rather than assuming an empty time window.
    with pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT COUNT(DISTINCT recording_id) FROM events "
                "WHERE action = 'interaction' AND started_at >= %s AND started_at < %s",
                (start, end),
            )
            return cur.fetchone()[0]


def _table_counts(pool) -> dict:
    counts = {}
    with pool.connection() as conn:
        with conn.cursor() as cur:
            for table in (
                "parcels",
                "parcel_records",
                "person_profiles",
                "recordings",
                "events",
                "action_details",
            ):
                cur.execute(f"SELECT COUNT(*) FROM {table}")
                counts[table] = cur.fetchone()[0]
    return counts


def test_scan_query_idempotency_and_outbound_rules(client_and_pool):
    client, _pool = client_and_pool
    suffix = _suffix()
    parcel_no = _parcel_no()
    inbound = {
        "client_record_id": f"scan-{suffix}-in1",
        "parcel_no": parcel_no,
        "record_type": "inbound",
        "pickup_code": "8-3-1024",
        "shelf_id": 3,
        "levels": 3,
        "occurred_at": "2026-12-18T09:00:00.000Z",
    }
    for field, values in (("shelf_id", ["3", "E3", 0, -1, True, 1.0, None, 2**31]),
                          ("levels", ["1", 0, -1, True, 1.0, None, 21])):
        for value in values:
            invalid = client.post("/api/v1/parcels/scan-records", json={**inbound, field: value})
            assert invalid.status_code == 422 and invalid.json()["details"][0]["field"] == field
    assert client.get(f"/api/v1/parcels/{parcel_no}").status_code == 404
    resp = client.post("/api/v1/parcels/scan-records", json=inbound)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["status"] == "in_stock"
    assert body["current_shelf_id"] == 3 and body["current_levels"] == 3
    assert body["current_pickup_code"] == "8-3-1024"
    record_id = body["record_id"]

    replay = client.post("/api/v1/parcels/scan-records", json=inbound)
    assert replay.status_code == 200, replay.text
    assert replay.json()["record_id"] == record_id

    conflict = dict(inbound, levels=4)
    resp = client.post("/api/v1/parcels/scan-records", json=conflict)
    assert resp.status_code == 409 and resp.json()["code"] == "parcel_record_conflict"

    resp = client.get(f"/api/v1/parcels/{parcel_no}")
    assert resp.status_code == 200, resp.text
    got = resp.json()
    assert got["status"] == "in_stock" and got["pickup_code"] == "8-3-1024"
    assert got["current_shelf_id"] == 3 and got["current_levels"] == 3
    assert len(got["records"]) == 1

    move = dict(
        inbound,
        client_record_id=f"scan-{suffix}-in2",
        shelf_id=4,
        levels=2,
        occurred_at="2026-12-18T10:00:00.000Z",
    )
    resp = client.post("/api/v1/parcels/scan-records", json=move)
    assert resp.status_code == 201, resp.text
    assert resp.json()["current_shelf_id"] == 4 and resp.json()["current_levels"] == 2

    bad_outbound = {
        "client_record_id": f"scan-{suffix}-bad",
        "parcel_no": parcel_no,
        "record_type": "outbound",
        "shelf_id": 4,
        "occurred_at": "2026-12-18T10:30:00.000Z",
    }
    resp = client.post("/api/v1/parcels/scan-records", json=bad_outbound)
    assert resp.status_code == 422 and resp.json()["code"] == "validation_error"

    unknown_outbound = {
        "client_record_id": f"scan-{suffix}-unk",
        "parcel_no": _parcel_no(),
        "record_type": "outbound",
        "occurred_at": "2026-12-18T10:30:00.000Z",
    }
    resp = client.post("/api/v1/parcels/scan-records", json=unknown_outbound)
    assert resp.status_code == 404 and resp.json()["code"] == "parcel_not_registered"

    outbound = {
        "client_record_id": f"scan-{suffix}-out1",
        "parcel_no": parcel_no,
        "record_type": "outbound",
        "occurred_at": "2026-12-18T11:00:00.000Z",
    }
    resp = client.post("/api/v1/parcels/scan-records", json=outbound)
    assert resp.status_code == 201, resp.text
    out_body = resp.json()
    assert out_body["status"] == "outbound"
    assert out_body["current_shelf_id"] is None and out_body["current_levels"] is None
    assert out_body["current_pickup_code"] == "8-3-1024"

    resp = client.get(f"/api/v1/parcels/{parcel_no}")
    got = resp.json()
    assert got["status"] == "outbound" and got["pickup_code"] == "8-3-1024"
    assert [r["record_type"] for r in got["records"]] == ["inbound", "inbound", "outbound"]

    stripped = parcel_no.lstrip("0")
    resp = client.get(f"/api/v1/parcels/{stripped}")
    assert resp.status_code == 404 and resp.json()["code"] == "parcel_not_registered"


def test_lost_search_branches_and_truncation(client_and_pool):
    client, pool = client_and_pool
    suffix = _suffix()
    humans = {}
    for label, idx in (("a", 0), ("b", 1), ("d", 3), ("e", 4), ("f", 5)):
        human_id = f"person-{suffix}-{label}"
        humans[label] = human_id
        _insert_person(pool, human_id, idx, cover=(label == "a"))

    parcel_no = _parcel_no()
    shelf_id = int(suffix[:7], 16) + 1
    other_shelf_id = shelf_id + 1
    full_start = _dt("2026-12-18T09:00:00Z")
    full_end = _dt("2026-12-18T12:00:00Z")
    truncated_end = _dt("2026-12-18T09:45:00Z")
    baseline_published_full = _published_count(pool, full_start, full_end)
    baseline_published_truncated = _published_count(pool, full_start, truncated_end)
    scan = {
        "client_record_id": f"scan-{suffix}-anchor",
        "parcel_no": parcel_no,
        "record_type": "inbound",
        "pickup_code": "8-3-1024",
        "shelf_id": shelf_id,
        "levels": 3,
        "occurred_at": "2026-12-18T09:00:00.000Z",
    }
    resp = client.post("/api/v1/parcels/scan-records", json=scan)
    assert resp.status_code == 201, resp.text

    _insert_event(pool, humans["a"], "interaction", _dt("2026-12-18T08:55:00Z"), shelf_id, 3)
    _insert_event(pool, humans["b"], "interaction", _dt("2026-12-18T09:08:00Z"), shelf_id, 2)
    e_b = _insert_event(pool, humans["a"], "interaction", _dt("2026-12-18T09:10:00Z"), shelf_id, 3)
    _insert_event(pool, humans["e"], "interaction", _dt("2026-12-18T09:15:00Z"), other_shelf_id, 3)
    _insert_event(pool, humans["f"], "in", _dt("2026-12-18T09:18:00Z"))
    e_e = _insert_event(pool, humans["a"], "interaction", _dt("2026-12-18T09:30:00Z"), shelf_id, 3)
    e_f = _insert_event(pool, None, "interaction", _dt("2026-12-18T09:35:00Z"), shelf_id, 3)
    _insert_event(pool, humans["d"], "interaction", None, shelf_id, 3)
    e_h = _insert_event(pool, humans["a"], "interaction", _dt("2026-12-18T10:00:00Z"), shelf_id, 3)

    before = _table_counts(pool)

    resp = client.post(
        "/api/v1/parcels/lost-search",
        json={"parcel_no": parcel_no, "as_of": "2026-12-18T12:00:00.000Z"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["conclusion"] == "candidates_found"
    assert body["anchor"]["shelf_id"] == shelf_id and body["anchor"]["levels"] == 3
    assert body["window"]["window_source"] == "derived"
    assert body["window"]["window_start"] == "2026-12-18T09:00:00.000Z"
    assert body["window"]["window_end"] == "2026-12-18T12:00:00.000Z"
    assert body["anchor_outbound_at"] is None
    assert body["coverage"] == {
        "published_recording_count": baseline_published_full + 6,
        "uncovered_recording_count": 1,
        "matched_event_count": 4,
    }
    assert len(body["candidates"]) == 1
    cand = body["candidates"][0]
    assert cand["human_id"] == humans["a"] and cand["tier"] == "B"
    assert cand["event_ids"] == [e_b, e_e, e_h]
    assert cand["cover_available"] is True
    assert [u["event_id"] for u in body["unknown_events"]] == [e_f]
    assert body["unknown_event_count"] == 1
    assert "不证明" in body["note"]

    resp = client.post(
        "/api/v1/parcels/lost-search",
        json={
            "parcel_no": parcel_no,
            "as_of": "2026-12-18T12:00:00.000Z",
            "window_start": "2026-12-18T09:34:00.000Z",
            "window_end": "2026-12-18T09:40:00.000Z",
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["conclusion"] == "only_unknown_events"
    assert body["candidates"] == []
    assert [u["event_id"] for u in body["unknown_events"]] == [e_f]
    assert body["window"]["window_source"] == "manual"

    resp = client.post(
        "/api/v1/parcels/lost-search",
        json={
            "parcel_no": parcel_no,
            "as_of": "2026-12-18T12:00:00.000Z",
            "window_start": "2026-12-18T10:00:00.000Z",
            "window_end": "2026-12-18T09:00:00.000Z",
        },
    )
    assert resp.status_code == 422 and resp.json()["code"] == "invalid_window"

    resp = client.post(
        "/api/v1/parcels/lost-search",
        json={"parcel_no": parcel_no, "window_start": "2026-12-18T09:00:00.000Z"},
    )
    assert resp.status_code == 422 and resp.json()["code"] == "invalid_window"

    resp = client.post(
        "/api/v1/parcels/lost-search",
        json={"parcel_no": _parcel_no(), "as_of": "2026-12-18T12:00:00.000Z"},
    )
    assert resp.status_code == 404 and resp.json()["code"] == "parcel_not_registered"

    assert _table_counts(pool) == before

    outbound = {
        "client_record_id": f"scan-{suffix}-out",
        "parcel_no": parcel_no,
        "record_type": "outbound",
        "occurred_at": "2026-12-18T09:45:00.000Z",
    }
    resp = client.post("/api/v1/parcels/scan-records", json=outbound)
    assert resp.status_code == 201, resp.text

    resp = client.post(
        "/api/v1/parcels/lost-search",
        json={"parcel_no": parcel_no, "as_of": "2026-12-18T12:00:00.000Z"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["window"]["window_end"] == "2026-12-18T09:45:00.000Z"
    assert body["anchor_outbound_at"] == "2026-12-18T09:45:00.000Z"
    assert body["coverage"]["matched_event_count"] == 3
    assert body["coverage"]["published_recording_count"] == baseline_published_truncated + 5
    assert body["coverage"]["uncovered_recording_count"] == 1
    assert body["candidates"][0]["event_ids"] == [e_b, e_e]


def test_never_inbound_and_core_schema_unchanged(client_and_pool):
    client, pool = client_and_pool
    parcel_no = _parcel_no()
    with pool.connection() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute("INSERT INTO parcels (parcel_no) VALUES (%s) RETURNING id", (parcel_no,))
                parcel_id = cur.fetchone()[0]

    resp = client.get(f"/api/v1/parcels/{parcel_no}")
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "pending"
    assert resp.json()["records"] == []

    resp = client.post(
        "/api/v1/parcels/lost-search",
        json={"parcel_no": parcel_no, "as_of": "2026-12-18T12:00:00.000Z"},
    )
    assert resp.status_code == 422 and resp.json()["code"] == "parcel_never_inbound"

    with pytest.raises(psycopg.errors.CheckViolation):
        with pool.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(
                        "INSERT INTO parcel_records "
                        "(parcel_id, client_record_id, record_type, occurred_at) "
                        "VALUES (%s, %s, 'inbound', %s)",
                        (parcel_id, f"bad-{_suffix()}", _dt("2026-12-18T09:00:00Z")),
                    )

    expected_columns = {
        "person_profiles": {"id", "human_id", "cover_path", "first_seen_at"},
        "recordings": {"id", "started_at", "ended_at", "human_id", "action", "file_path", "annotated_file_path"},
        "events": {"id", "human_id", "action", "camera_id", "started_at", "ended_at", "recording_id", "shelf_id", "levels", "review_reasons"},
        "action_details": {"id", "event_id", "shelf_id", "levels", "image_path", "annotated_image_path", "captured_at"},
    }
    with pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT table_name, column_name FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = ANY(%s)",
                (list(expected_columns),),
            )
            actual: dict[str, set] = {}
            for table_name, column_name in cur.fetchall():
                actual.setdefault(table_name, set()).add(column_name)
            assert actual == expected_columns

            cur.execute(
                "SELECT COUNT(*) FROM pg_constraint con "
                "JOIN pg_class rel ON rel.oid = con.conrelid "
                "JOIN pg_class ref ON ref.oid = con.confrelid "
                "WHERE con.contype = 'f' "
                "AND rel.relname = ANY(%s) "
                "AND ref.relname = ANY(%s)",
                (list(expected_columns), ["parcels", "parcel_records"]),
            )
            assert cur.fetchone()[0] == 0

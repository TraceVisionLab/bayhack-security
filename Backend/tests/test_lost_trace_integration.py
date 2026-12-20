"""Lost trace domain integration tests against a real PostgreSQL database.

Run inside the application container after migrations 001-009, e.g.:
    docker exec bayhack-backend python -m pytest tests/test_lost_trace_integration.py -q
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import uuid
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg
import pytest
from psycopg import sql

from app.agent import tools as agent_tools
from app.core.config import Settings
from app.core.db import run_migrations
from app.core.errors import ApiError
from app.domain.lost_trace import lost_trace
from app.domain.validation import format_timestamp, timestamp_file_stem
from app.main import app


def _suffix() -> str:
    return uuid.uuid4().hex[:8]


def _base() -> datetime:
    # Far from the 2026-12 fixtures other suites insert into the shared database.
    return datetime(2031, 1, 1, tzinfo=timezone.utc)


def _shelf() -> int:
    return int(uuid.uuid4().hex[:6], 16) + 1


@pytest.fixture(scope="module")
def client_and_pool():
    from fastapi.testclient import TestClient

    with TestClient(app) as client:
        yield client, app.state.pool


_INSERTED: dict[str, list] = {"human_ids": [], "parcel_nos": [], "event_ids": [], "recording_ids": []}


@pytest.fixture(autouse=True)
def _cleanup_rows(client_and_pool):
    """Shared database: remove every row a test inserted so other suites' counts stay clean."""
    for keys in _INSERTED.values():
        keys.clear()
    yield
    _, pool = client_and_pool
    with pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
        if _INSERTED["event_ids"]:
            cur.execute("DELETE FROM action_details WHERE event_id = ANY(%s)", (_INSERTED["event_ids"],))
            cur.execute("DELETE FROM events WHERE id = ANY(%s)", (_INSERTED["event_ids"],))
        if _INSERTED["recording_ids"]:
            cur.execute("DELETE FROM recordings WHERE id = ANY(%s)", (_INSERTED["recording_ids"],))
        if _INSERTED["human_ids"]:
            cur.execute("DELETE FROM person_profiles WHERE human_id = ANY(%s)", (_INSERTED["human_ids"],))
        if _INSERTED["parcel_nos"]:
            cur.execute(
                "DELETE FROM parcel_records WHERE parcel_id IN (SELECT id FROM parcels WHERE parcel_no = ANY(%s))",
                (_INSERTED["parcel_nos"],),
            )
            cur.execute("DELETE FROM parcels WHERE parcel_no = ANY(%s)", (_INSERTED["parcel_nos"],))


def _insert_person(pool, human_id: str, cover: bool) -> None:
    _INSERTED["human_ids"].append(human_id)
    with pool.connection() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO person_profiles (human_id, cover_path, first_seen_at) "
            "VALUES (%s, %s, %s)",
            (human_id, f"person-covers/{human_id}.jpg" if cover else None, _base()),
        )


def _insert_event(pool, human_id, started, shelf_id, levels, frames=2):
    """Interaction event on ``shelf_id``/``levels`` with ``frames`` usable keyframes."""
    with pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "INSERT INTO recordings (started_at, ended_at, human_id, action, file_path) "
            "VALUES (%s, %s, %s, 'interaction', %s) RETURNING id",
            (
                started - timedelta(seconds=30),
                started + timedelta(minutes=2),
                human_id,
                "recordings/x/source.mp4",
            ),
        )
        recording_id = cur.fetchone()[0]
        cur.execute(
            "INSERT INTO events (human_id, action, camera_id, started_at, ended_at, "
            "recording_id, shelf_id, levels, review_reasons) "
            "VALUES (%s, 'interaction', 'shelf-cam-1', %s, %s, %s, %s, %s, '{}'::text[]) "
            "RETURNING id",
            (human_id, started, started + timedelta(seconds=10), recording_id, shelf_id, levels),
        )
        event_id = cur.fetchone()[0]
        _INSERTED["event_ids"].append(event_id)
        _INSERTED["recording_ids"].append(recording_id)
        for index in range(frames):
            stamp = timestamp_file_stem(started + timedelta(seconds=index))
            cur.execute(
                "INSERT INTO action_details (event_id, shelf_id, levels, image_path) "
                "VALUES (%s, %s, %s, %s)",
                (event_id, shelf_id, levels, f"action-details/{event_id}/{stamp}.jpg"),
            )
    return event_id


def _insert_parcel(pool, parcel_no, shelf_id, levels, inbound_at, outbound_at=None):
    _INSERTED["parcel_nos"].append(parcel_no)
    with pool.connection() as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute("INSERT INTO parcels (parcel_no) VALUES (%s) RETURNING id", (parcel_no,))
        parcel_id = cur.fetchone()[0]
        cur.execute(
            "INSERT INTO parcel_records (parcel_id, client_record_id, record_type, "
            "pickup_code, shelf_id, levels, occurred_at) "
            "VALUES (%s, %s, 'inbound', '8-3-1024', %s, %s, %s)",
            (parcel_id, f"scan-{_suffix()}", shelf_id, levels, inbound_at),
        )
        if outbound_at is not None:
            cur.execute(
                "INSERT INTO parcel_records (parcel_id, client_record_id, record_type, occurred_at) "
                "VALUES (%s, %s, 'outbound', %s)",
                (parcel_id, f"scan-{_suffix()}", outbound_at),
            )


def _trace(pool, parcel_no, as_of):
    with pool.connection() as conn:
        return lost_trace(conn, parcel_no, as_of)


def _table_counts(pool) -> dict:
    counts = {}
    with pool.connection() as conn, conn.cursor() as cur:
        for table in ("parcels", "parcel_records", "person_profiles", "recordings", "events", "action_details"):
            cur.execute(f"SELECT COUNT(*) FROM {table}")
            counts[table] = cur.fetchone()[0]
    return counts


def test_registration_errors(client_and_pool):
    _, pool = client_and_pool
    with pytest.raises(ApiError) as missing:
        _trace(pool, f"missing-{_suffix()}", _base())
    assert (missing.value.status_code, missing.value.code) == (404, "parcel_not_registered")
    parcel_no = f"pending-{_suffix()}"
    _INSERTED["parcel_nos"].append(parcel_no)
    with pool.connection() as conn, conn.cursor() as cur:
        cur.execute("INSERT INTO parcels (parcel_no) VALUES (%s)", (parcel_no,))
    with pytest.raises(ApiError) as pending:
        _trace(pool, parcel_no, _base())
    assert (pending.value.status_code, pending.value.code) == (422, "parcel_never_inbound")


def test_location_incomplete(client_and_pool):
    _, pool = client_and_pool
    parcel_no = f"noloc-{_suffix()}"
    # The inbound CHECK forbids a null shelf, so relax it inside a rolled-back transaction.
    with pool.connection() as conn:
        with conn.transaction(force_rollback=True):
            with conn.cursor() as cur:
                cur.execute("ALTER TABLE parcel_records DROP CONSTRAINT parcel_records_check")
                cur.execute("INSERT INTO parcels (parcel_no) VALUES (%s) RETURNING id", (parcel_no,))
                parcel_id = cur.fetchone()[0]
                cur.execute(
                    "INSERT INTO parcel_records (parcel_id, client_record_id, record_type, "
                    "pickup_code, shelf_id, levels, occurred_at) "
                    "VALUES (%s, %s, 'inbound', '8-3-1024', NULL, NULL, %s)",
                    (parcel_id, f"scan-{_suffix()}", _base()),
                )
            trace = lost_trace(conn, parcel_no, _base() + timedelta(hours=1))
    assert trace.conclusion == "location_incomplete"
    assert trace.persons == [] and trace.unknown is None
    with pytest.raises(ApiError):  # rolled back: the parcel is gone again
        _trace(pool, parcel_no, _base())


def test_persons_dedup_order_and_unknown(client_and_pool):
    _, pool = client_and_pool
    suffix = _suffix()
    shelf, other_shelf = _shelf(), _shelf()
    person_a, person_b = f"person-{suffix}-a", f"person-{suffix}-b"
    _insert_person(pool, person_a, cover=False)
    _insert_person(pool, person_b, cover=False)
    base = _base()
    parcel_no = f"dedup-{suffix}"
    _insert_parcel(pool, parcel_no, shelf, 2, base)
    a1 = _insert_event(pool, person_a, base + timedelta(minutes=10), shelf, 2, frames=2)
    a2 = _insert_event(pool, person_a, base + timedelta(minutes=30), shelf, 2, frames=0)
    a3 = _insert_event(pool, person_a, base + timedelta(minutes=50), shelf, 2, frames=3)
    b1 = _insert_event(pool, person_b, base + timedelta(minutes=20), shelf, 2, frames=1)
    u1 = _insert_event(pool, None, base + timedelta(minutes=5), shelf, 2, frames=0)
    u2 = _insert_event(pool, None, base + timedelta(minutes=40), shelf, 2, frames=1)
    _insert_event(pool, person_a, base + timedelta(minutes=15), other_shelf, 2, frames=1)  # other shelf
    _insert_event(pool, person_a, base + timedelta(minutes=45), shelf, 3, frames=1)  # other level
    _insert_event(pool, person_a, base - timedelta(minutes=5), shelf, 2, frames=1)  # before window

    trace = _trace(pool, parcel_no, base + timedelta(hours=1))
    assert trace.conclusion == "candidates_found"
    assert trace.window_start == base and trace.window_end == base + timedelta(hours=1)
    assert trace.anchor_outbound_at is None
    assert [person.human_id for person in trace.persons] == [person_a, person_b]
    first, second = trace.persons
    assert [event.event_id for event in first.events] == [a1, a2, a3]
    assert [event.thumbnail_action_detail_id is None for event in first.events] == [False, True, False]
    assert [event.event_id for event in second.events] == [b1]
    assert trace.unknown is not None and trace.unknown.human_id is None
    assert [event.event_id for event in trace.unknown.events] == [u1, u2]
    for person in (*trace.persons, trace.unknown):
        for event in person.events:
            assert event.recording_started_at is not None
            assert event.started_at - event.recording_started_at == timedelta(seconds=30)
            assert (event.shelf_id, event.levels) == (shelf, 2)


def test_window_truncated_by_outbound(client_and_pool):
    _, pool = client_and_pool
    suffix = _suffix()
    shelf = _shelf()
    person_a, person_b = f"person-{suffix}-a", f"person-{suffix}-b"
    _insert_person(pool, person_a, cover=False)
    _insert_person(pool, person_b, cover=False)
    base = _base()
    outbound_at = base + timedelta(minutes=25)
    parcel_no = f"out-{suffix}"
    _insert_parcel(pool, parcel_no, shelf, 2, base, outbound_at=outbound_at)
    inside = _insert_event(pool, person_a, base + timedelta(minutes=10), shelf, 2, frames=1)
    _insert_event(pool, person_b, base + timedelta(minutes=30), shelf, 2, frames=1)
    trace = _trace(pool, parcel_no, base + timedelta(hours=1))
    assert trace.window_end == outbound_at
    assert trace.anchor_outbound_at == outbound_at
    assert [person.human_id for person in trace.persons] == [person_a]
    assert [event.event_id for event in trace.persons[0].events] == [inside]
    assert trace.unknown is None


def test_empty_and_unknown_only_conclusions(client_and_pool):
    _, pool = client_and_pool
    suffix = _suffix()
    base = _base()
    empty_shelf, unknown_shelf = _shelf(), _shelf()
    empty_parcel, unknown_parcel = f"empty-{suffix}", f"unknown-{suffix}"
    _insert_parcel(pool, empty_parcel, empty_shelf, 2, base)
    _insert_parcel(pool, unknown_parcel, unknown_shelf, 2, base)
    _insert_event(pool, None, base + timedelta(minutes=10), unknown_shelf, 2, frames=1)
    empty = _trace(pool, empty_parcel, base + timedelta(hours=1))
    assert empty.conclusion == "no_candidates_in_coverage"
    assert empty.persons == [] and empty.unknown is None
    only_unknown = _trace(pool, unknown_parcel, base + timedelta(hours=1))
    assert only_unknown.conclusion == "only_unknown_events"
    assert only_unknown.persons == [] and only_unknown.unknown is not None


def test_icon_selection(client_and_pool):
    _, pool = client_and_pool
    suffix = _suffix()
    shelf = _shelf()
    with_frames = f"person-{suffix}-f"
    with_cover = f"person-{suffix}-c"
    bare = f"person-{suffix}-b"
    _insert_person(pool, with_frames, cover=False)
    _insert_person(pool, with_cover, cover=True)
    _insert_person(pool, bare, cover=False)
    base = _base()
    parcel_no = f"icon-{suffix}"
    _insert_parcel(pool, parcel_no, shelf, 2, base)
    _insert_event(pool, with_frames, base + timedelta(minutes=10), shelf, 2, frames=2)
    _insert_event(pool, with_frames, base + timedelta(minutes=20), shelf, 2, frames=3)
    _insert_event(pool, with_cover, base + timedelta(minutes=15), shelf, 2, frames=0)
    _insert_event(pool, bare, base + timedelta(minutes=17), shelf, 2, frames=0)
    first_unknown = _insert_event(pool, None, base + timedelta(minutes=5), shelf, 2, frames=2)
    _insert_event(pool, None, base + timedelta(minutes=40), shelf, 2, frames=1)

    first = _trace(pool, parcel_no, base + timedelta(hours=1))
    second = _trace(pool, parcel_no, base + timedelta(hours=1))
    by_id = {person.human_id: person for person in first.persons}
    assert by_id[with_frames].icon.source == "frame"
    assert by_id[with_frames].icon == second.persons[
        [person.human_id for person in second.persons].index(with_frames)
    ].icon
    frame_ids = {
        detail_id
        for person in first.persons if person.human_id == with_frames
        for event in person.events
        for detail_id in [event.thumbnail_action_detail_id]
    }
    assert by_id[with_frames].icon.event_id in {event.event_id for event in by_id[with_frames].events}
    assert by_id[with_cover].icon.source == "cover"
    assert by_id[bare].icon.source == "none" and by_id[bare].icon.action_detail_id is None
    assert first.unknown is not None
    assert first.unknown.icon.source == "frame"
    assert first.unknown.icon.event_id == first_unknown
    assert first.unknown.icon.action_detail_id == first.unknown.events[0].thumbnail_action_detail_id
    assert frame_ids  # the with_frames person really owns usable frames


def test_matches_lost_search(client_and_pool):
    client, pool = client_and_pool
    suffix = _suffix()
    shelf = _shelf()
    person_a, person_b = f"person-{suffix}-a", f"person-{suffix}-b"
    _insert_person(pool, person_a, cover=True)
    _insert_person(pool, person_b, cover=False)
    base = _base()
    outbound_at = base + timedelta(minutes=40)
    parcel_no = f"agree-{suffix}"
    _insert_parcel(pool, parcel_no, shelf, 2, base, outbound_at=outbound_at)
    _insert_event(pool, person_a, base + timedelta(minutes=10), shelf, 2, frames=1)
    _insert_event(pool, person_b, base + timedelta(minutes=30), shelf, 2, frames=2)
    _insert_event(pool, None, base + timedelta(minutes=35), shelf, 2, frames=0)
    _insert_event(pool, person_a, base + timedelta(minutes=50), shelf, 2, frames=1)  # after outbound
    as_of = base + timedelta(hours=1)

    trace = _trace(pool, parcel_no, as_of)
    response = client.post(
        "/api/v1/parcels/lost-search",
        json={"parcel_no": parcel_no, "as_of": format_timestamp(as_of)},
    )
    assert response.status_code == 200, response.text
    search = response.json()
    assert format_timestamp(trace.window_start) == search["window"]["window_start"]
    assert format_timestamp(trace.window_end) == search["window"]["window_end"]
    assert format_timestamp(trace.anchor_outbound_at) == search["anchor_outbound_at"]
    assert sorted(person.human_id for person in trace.persons) == sorted(
        candidate["human_id"] for candidate in search["candidates"]
    )
    assert (1 if trace.unknown else 0) == search["unknown_event_count"] and search["unknown_event_count"] == 1
    assert trace.conclusion == search["conclusion"] == "candidates_found"


def test_read_only(client_and_pool):
    _, pool = client_and_pool
    suffix = _suffix()
    shelf = _shelf()
    person = f"person-{suffix}"
    _insert_person(pool, person, cover=False)
    base = _base()
    parcel_no = f"ro-{suffix}"
    _insert_parcel(pool, parcel_no, shelf, 2, base)
    _insert_event(pool, person, base + timedelta(minutes=10), shelf, 2, frames=1)
    before = _table_counts(pool)
    trace = _trace(pool, parcel_no, base + timedelta(hours=1))
    assert _table_counts(pool) == before
    assert trace.note


def test_tool_summary_has_no_paths_or_urls(client_and_pool):
    _, pool = client_and_pool
    suffix = _suffix()
    shelf = _shelf()
    person = f"person-{suffix}"
    _insert_person(pool, person, cover=True)
    base = _base()
    parcel_no = f"tool-{suffix}"
    _insert_parcel(pool, parcel_no, shelf, 2, base)
    framed = _insert_event(pool, person, base + timedelta(minutes=10), shelf, 2, frames=2)
    bare = _insert_event(pool, None, base + timedelta(minutes=20), shelf, 2, frames=0)
    with pool.connection() as conn:
        summary = agent_tools.parcel_lost_search(conn, parcel_no, base + timedelta(hours=1))
        missing = agent_tools.parcel_lost_search(conn, f"missing-{suffix}", base)
    text = json.dumps(summary, ensure_ascii=False)
    for token in ("cover_path", "image_path", "file_path", "/api/v1/", "person-covers/", "action-details/", "recordings/"):
        assert token not in text, token
    assert summary["conclusion"] == "candidates_found"
    assert summary["anchor"]["inbound_at"] == format_timestamp(base)
    assert summary["window"]["window_end"] == format_timestamp(base + timedelta(hours=1))
    assert [entry["human_id"] for entry in summary["persons"]] == [person]
    events = summary["persons"][0]["events"]
    assert [event["event_id"] for event in events] == [framed]
    assert events[0]["frame_available"] is True and events[0]["started_at"] == format_timestamp(base + timedelta(minutes=10))
    assert [event["event_id"] for event in summary["unknown_events"]] == [bare]
    assert summary["unknown_events"][0]["frame_available"] is False
    assert summary["note"]
    assert missing == {
        "error": "parcel_not_registered",
        "message": f"parcel is not registered: missing-{suffix}",
    }


def _mcp_call(payloads: list[dict], trace_path, scope_path, scope: dict | None = None) -> dict:
    settings = Settings.from_env()
    scope_path.write_text(json.dumps(scope or {}), encoding="utf-8")
    env = {
        **os.environ,
        "PGHOST": settings.pg_host,
        "PGPORT": str(settings.pg_port),
        "PGDATABASE": settings.pg_database,
        "PGUSER": settings.pg_user,
        "PGPASSWORD": settings.pg_password,
        "AGENT_TOOL_TRACE": str(trace_path),
        "AGENT_SCOPE_FILE": str(scope_path),
    }
    script = Path(__file__).resolve().parents[1] / "tools" / "mcp_servers" / "bayhack_readonly.py"
    stdin = "".join(json.dumps(payload, ensure_ascii=False) + "\n" for payload in payloads)
    proc = subprocess.run(
        [sys.executable, str(script)],
        input=stdin,
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
        check=True,
    )
    return {json.loads(line)["id"]: json.loads(line) for line in proc.stdout.splitlines() if line.strip()}


def test_mcp_parcel_tool_registers_trace_ignoring_scope(client_and_pool, tmp_path):
    _, pool = client_and_pool
    suffix = _suffix()
    shelf = _shelf()
    person = f"person-{suffix}"
    _insert_person(pool, person, cover=False)
    # The MCP tool closes the window at "now", so the data must sit in the past;
    # the unique shelf keeps it isolated from the other suites.
    base = datetime(2020, 1, 1, tzinfo=timezone.utc)
    parcel_no = f"mcp-{suffix}"
    missing_no = f"mcp-missing-{suffix}"
    _insert_parcel(pool, parcel_no, shelf, 2, base)
    first = _insert_event(pool, person, base + timedelta(minutes=10), shelf, 2, frames=1)
    second = _insert_event(pool, person, base + timedelta(minutes=12), shelf, 2, frames=1)
    unidentified = _insert_event(pool, None, base + timedelta(minutes=15), shelf, 2, frames=0)
    trace_path, scope_path = tmp_path / "trace.jsonl", tmp_path / "scope.json"
    responses = _mcp_call(
        [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "bayhack_parcel_lost_search", "arguments": {"parcel_no": parcel_no}},
            },
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "bayhack_parcel_lost_search", "arguments": {"parcel_no": missing_no}},
            },
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {"name": "bayhack_parcel_lost_search", "arguments": {"parcel_no": ""}},
            },
        ],
        trace_path,
        scope_path,
        scope={"shelf_id": 1},  # a different shelf: must not restrict the parcel tool
    )
    assert "bayhack_parcel_lost_search" in [tool["name"] for tool in responses[2]["result"]["tools"]]
    found = json.loads(responses[3]["result"]["content"][0]["text"])
    assert responses[3]["result"]["isError"] is False
    assert found.get("conclusion") == "candidates_found", found
    assert [entry["human_id"] for entry in found["persons"]] == [person]
    missing = json.loads(responses[4]["result"]["content"][0]["text"])
    assert missing["error"] == "parcel_not_registered"
    assert responses[5]["result"]["isError"] is True
    lines = [json.loads(line) for line in trace_path.read_text(encoding="utf-8").splitlines()]
    assert {"parcel_no": parcel_no} in lines
    assert all(item.get("parcel_no") != missing_no for item in lines)
    assert {item["event_id"] for item in lines if "event_id" in item} == {first, second, unidentified}
    assert all(item["action_detail_id"] is None for item in lines if "event_id" in item)


@pytest.fixture
def database():
    base = Settings.from_env()
    settings = replace(base, pg_database="lost_trace_test_" + uuid.uuid4().hex)
    name = sql.Identifier(settings.pg_database)
    with psycopg.connect(base.conninfo("postgres"), autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(name))
        try:
            with psycopg.connect(settings.conninfo(), autocommit=True) as db:
                yield settings, db
        finally:
            admin.execute(sql.SQL("DROP DATABASE {}").format(name))


def test_migration_009_on_fresh_database(database):
    settings, db = database
    run_migrations(settings)
    run_migrations(settings)
    columns = db.execute(
        "SELECT column_name, data_type, column_default, is_nullable "
        "FROM information_schema.columns WHERE table_name = 'agent_messages' ORDER BY ordinal_position"
    ).fetchall()
    assert ("attachments", "jsonb", "'[]'::jsonb", "NO") in columns
    db.execute("INSERT INTO agent_sessions DEFAULT VALUES")
    db.execute("INSERT INTO agent_messages (session_id, role, content) VALUES (1, 'assistant', 'legacy')")
    assert db.execute("SELECT attachments FROM agent_messages").fetchone() == ([],)
    with pytest.raises(psycopg.errors.CheckViolation):
        db.execute(
            "INSERT INTO agent_messages (session_id, role, content, attachments) "
            "VALUES (1, 'assistant', 'bad', '{}'::jsonb)"
        )
    assert db.execute(
        "SELECT COUNT(*) FROM pg_constraint WHERE conname = 'agent_messages_attachments_array'"
    ).fetchone() == (1,)

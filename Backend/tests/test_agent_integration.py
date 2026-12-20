"""Agent conversation integration tests against a real PostgreSQL database.

Run inside the application container after migrations 001-004, e.g.:
    docker exec bayhack-backend python -m pytest tests/test_agent_integration.py -q
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

import pytest

from app.agent.parcel_precheck import FALLBACK_TEXT
from app.agent.runtime import FakeRuntime, TurnCancelled
from app.main import create_app
from app.domain.validation import feature_to_pgvector, timestamp_file_stem


def _suffix() -> str:
    return uuid.uuid4().hex[:8]


def _dt(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def client_and_pool():
    from fastapi.testclient import TestClient

    app = create_app(agent_runtime=FakeRuntime())
    with TestClient(app) as client:
        yield client, app.state.pool, app


def _insert_person(pool, human_id: str) -> None:
    with pool.connection() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO person_profiles (human_id, cover_path, first_seen_at) "
                    "VALUES (%s, NULL, %s)",
                    (human_id, _dt("2026-12-18T09:00:00Z")),
                )


def _insert_event(pool, human_id: str, shelf_id: int = 3, levels: int = 3) -> tuple[int, int]:
    stamp = timestamp_file_stem(_dt("2026-12-18T09:10:00Z"))
    with pool.connection() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO recordings (started_at, ended_at, human_id, action, file_path) "
                    "VALUES (%s, %s, %s, 'interaction', NULL) RETURNING id",
                    (_dt("2026-12-18T09:09:00Z"), _dt("2026-12-18T09:11:00Z"), human_id),
                )
                recording_id = cur.fetchone()[0]
                cur.execute(
                    "INSERT INTO events (human_id, action, camera_id, started_at, ended_at, recording_id, shelf_id, levels, review_reasons) "
                    "VALUES (%s, 'interaction', 'shelf-cam-1', %s, %s, %s, %s, %s, '{}'::text[]) RETURNING id",
                    (human_id, _dt("2026-12-18T09:10:00Z"), _dt("2026-12-18T09:10:30Z"), recording_id, shelf_id, levels),
                )
                event_id = cur.fetchone()[0]
                cur.execute(
                    "INSERT INTO action_details (event_id, shelf_id, levels, image_path) "
                    "VALUES (%s, %s, %s, %s) RETURNING id",
                    (event_id, shelf_id, levels, f"frames/{stamp}.jpg"),
                )
                detail_id = cur.fetchone()[0]
    return event_id, detail_id


def test_session_crud_and_cursor(client_and_pool):
    client, _, _ = client_and_pool
    created = client.post("/api/v1/agent/sessions", json={"title": "追溯 A"})
    assert created.status_code == 201
    first = created.json()
    assert first["title"] == "追溯 A"
    second = client.post("/api/v1/agent/sessions", json={}).json()
    assert second["title"] is None

    listing = client.get("/api/v1/agent/sessions", params={"limit": 1}).json()
    assert len(listing["items"]) == 1
    assert listing["next_cursor"] is not None
    page2 = client.get(
        "/api/v1/agent/sessions", params={"limit": 1, "cursor": listing["next_cursor"]}
    ).json()
    ids = {listing["items"][0]["id"], page2["items"][0]["id"]}
    assert {first["id"], second["id"]} <= ids

    detail = client.get(f"/api/v1/agent/sessions/{first['id']}")
    assert detail.status_code == 200 and detail.json()["title"] == "追溯 A"
    missing = client.get("/api/v1/agent/sessions/999999999")
    assert missing.status_code == 404 and missing.json()["code"] == "not_found"


def test_message_history_order_and_after_id(client_and_pool):
    client, pool, _ = client_and_pool
    session_id = client.post("/api/v1/agent/sessions", json={}).json()["id"]
    with pool.connection() as conn:
        with conn.cursor() as cur:
            for role, content in (("user", "快递单号 SFgate1234 丢了，第一问"), ("assistant", "第一答"), ("user", "快递单号 SFgate1234 丢了，第二问")):
                cur.execute(
                    "INSERT INTO agent_messages (session_id, role, content, citations) "
                    "VALUES (%s, %s, %s, '[]'::jsonb)",
                    (session_id, role, content),
                )
    history = client.get(f"/api/v1/agent/sessions/{session_id}/messages", params={"limit": 2})
    assert history.status_code == 200
    body = history.json()
    assert [m["content"] for m in body["items"]] == ["快递单号 SFgate1234 丢了，第一问", "第一答"]
    assert body["next_cursor"] is not None
    rest = client.get(
        f"/api/v1/agent/sessions/{session_id}/messages",
        params={"after_id": body["next_cursor"]},
    ).json()
    assert [m["content"] for m in rest["items"]] == ["快递单号 SFgate1234 丢了，第二问"]
    assert all(m["attachments"] == [] for m in body["items"] + rest["items"])
    assert client.get("/api/v1/agent/sessions/999999999/messages").status_code == 404


def test_agent_tables_exist_and_core_untouched(client_and_pool):
    _, pool, _ = client_and_pool
    with pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'public' ORDER BY table_name"
            )
            tables = {row[0] for row in cur.fetchall()}
            cur.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name = 'events' ORDER BY column_name"
            )
            event_columns = [row[0] for row in cur.fetchall()]
    assert {"agent_sessions", "agent_messages"} <= tables
    assert event_columns == [
        "action",
        "camera_id",
        "ended_at",
        "human_id",
        "id",
        "levels",
        "recording_id",
        "review_reasons",
        "shelf_id",
        "started_at",
    ]


def test_stateful_turn_persists_messages(client_and_pool):
    client, pool, app = client_and_pool

    def responder(history, user_message, scope, trace, cancel, emit):
        emit("窗口内共查到 1 次交互。")
        return "窗口内共查到 1 次交互。"

    app.state.agent_runtime.responder = responder
    session_id = client.post("/api/v1/agent/sessions", json={}).json()["id"]
    with client.stream(
        "POST", f"/api/v1/agent/sessions/{session_id}/chat", json={"message": "快递单号 SFgate1234 丢了，今天 E3 有哪些交互"}
    ) as response:
        body = "".join(response.iter_text())
    assert "event: delta" in body and "event: done" in body
    assert '"finish_reason":"stop"' in body and '"citation_count":0' in body
    assert f'"session_id":{session_id}' in body

    history = client.get(f"/api/v1/agent/sessions/{session_id}/messages").json()["items"]
    assert [m["role"] for m in history] == ["user", "assistant"]
    assert history[0]["content"] == "快递单号 SFgate1234 丢了，今天 E3 有哪些交互"
    assert history[1]["content"] == "窗口内共查到 1 次交互。"
    assert history[1]["citations"] == []
    detail = client.get(f"/api/v1/agent/sessions/{session_id}").json()
    assert detail["title"] == "快递单号 SFgate1234 丢了，今天 E3 有哪些交互"


def test_second_turn_replays_history(client_and_pool):
    client, _, app = client_and_pool
    seen: list[list[dict]] = []

    def responder(history, user_message, scope, trace, cancel, emit):
        seen.append(list(history))
        emit(f"回答 {len(seen)}")
        return f"回答 {len(seen)}"

    app.state.agent_runtime.responder = responder
    session_id = client.post("/api/v1/agent/sessions", json={}).json()["id"]
    client.post(f"/api/v1/agent/sessions/{session_id}/chat", json={"message": "快递单号 SFgate1234 丢了，第一问"})
    client.post(f"/api/v1/agent/sessions/{session_id}/chat", json={"message": "快递单号 SFgate1234 丢了，第二问"})
    assert seen[0] == []
    assert seen[1] == [
        {"role": "user", "content": "快递单号 SFgate1234 丢了，第一问"},
        {"role": "assistant", "content": "回答 1"},
    ]


def test_fabricated_citation_dropped(client_and_pool):
    client, pool, app = client_and_pool
    human_id = f"person-agent-{_suffix()}"
    _insert_person(pool, human_id)
    event_id, detail_id = _insert_event(pool, human_id)

    def responder(history, user_message, scope, trace, cancel, emit):
        trace.record(event_id, detail_id)
        emit(f"真实引用[[cite:event={event_id}:detail={detail_id}]]")
        emit("，伪造引用[[cite:event=999999999]]。")
        return ""

    app.state.agent_runtime.responder = responder
    session_id = client.post("/api/v1/agent/sessions", json={}).json()["id"]
    with client.stream(
        "POST", f"/api/v1/agent/sessions/{session_id}/chat", json={"message": "快递单号 SFgate1234 丢了，查一下"}
    ) as response:
        body = "".join(response.iter_text())
    assert body.count("event: citation") == 1
    assert f'"event_id":{event_id}' in body and f'"action_detail_id":{detail_id}' in body
    assert '"frame_index":1' in body and '"shelf_id":3' in body
    assert "999999999" not in body
    assert '"citation_count":1' in body
    stored = client.get(f"/api/v1/agent/sessions/{session_id}/messages").json()["items"]
    assistant = stored[1]
    assert assistant["content"] == "真实引用，伪造引用。"
    assert len(assistant["citations"]) == 1
    assert assistant["citations"][0]["event_id"] == event_id
    assert assistant["citations"][0]["shelf_id"] == 3
    # Teardown: remove inserted core rows so other suites' absolute counts stay clean.
    with pool.connection() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM action_details WHERE event_id IN "
                    "(SELECT id FROM events WHERE human_id = %s)",
                    (human_id,),
                )
                cur.execute("DELETE FROM events WHERE human_id = %s", (human_id,))
                cur.execute("DELETE FROM recordings WHERE human_id = %s", (human_id,))
                cur.execute("DELETE FROM person_profiles WHERE human_id = %s", (human_id,))


def _insert_lost_fixture(pool, human_id: str, parcel_no: str, shelf_id: int | None = None, levels: int = 3):
    """Person + inbound parcel + one framed interaction on that shelf level.

    The shelf defaults to a random id so other suites' rows on the shared
    database never fall inside this parcel's trace window.
    """
    shelf_id = shelf_id or (int(_suffix()[:6], 16) + 1)
    _insert_person(pool, human_id)
    started = _dt("2026-12-18T09:10:00Z")
    with pool.connection() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute("INSERT INTO parcels (parcel_no) VALUES (%s) RETURNING id", (parcel_no,))
                parcel_id = cur.fetchone()[0]
                cur.execute(
                    "INSERT INTO parcel_records (parcel_id, client_record_id, record_type, "
                    "pickup_code, shelf_id, levels, occurred_at) "
                    "VALUES (%s, %s, 'inbound', '8-3-1024', %s, %s, %s)",
                    (parcel_id, f"scan-{_suffix()}", shelf_id, levels, _dt("2026-12-18T09:00:00Z")),
                )
                cur.execute(
                    "INSERT INTO recordings (started_at, ended_at, human_id, action, file_path) "
                    "VALUES (%s, %s, %s, 'interaction', %s) RETURNING id",
                    (_dt("2026-12-18T09:09:00Z"), _dt("2026-12-18T09:11:00Z"), human_id, "recordings/x/source.mp4"),
                )
                recording_id = cur.fetchone()[0]
                cur.execute(
                    "INSERT INTO events (human_id, action, camera_id, started_at, ended_at, "
                    "recording_id, shelf_id, levels, review_reasons) "
                    "VALUES (%s, 'interaction', 'shelf-cam-1', %s, %s, %s, %s, %s, '{}'::text[]) "
                    "RETURNING id",
                    (human_id, started, _dt("2026-12-18T09:10:30Z"), recording_id, shelf_id, levels),
                )
                event_id = cur.fetchone()[0]
                cur.execute(
                    "INSERT INTO action_details (event_id, shelf_id, levels, image_path) "
                    "VALUES (%s, %s, %s, %s) RETURNING id",
                    (event_id, shelf_id, levels, f"frames/{event_id}.jpg"),
                )
                detail_id = cur.fetchone()[0]
    return shelf_id, recording_id, event_id, detail_id


def _delete_lost_fixture(pool, human_id: str, parcel_no: str):
    with pool.connection() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute("DELETE FROM action_details WHERE event_id IN (SELECT id FROM events WHERE human_id = %s)", (human_id,))
                cur.execute("DELETE FROM events WHERE human_id = %s", (human_id,))
                cur.execute("DELETE FROM recordings WHERE human_id = %s", (human_id,))
                cur.execute("DELETE FROM person_profiles WHERE human_id = %s", (human_id,))
                cur.execute("DELETE FROM parcel_records WHERE parcel_id IN (SELECT id FROM parcels WHERE parcel_no = %s)", (parcel_no,))
                cur.execute("DELETE FROM parcels WHERE parcel_no = %s", (parcel_no,))


def _parse_sse(body: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    name, data = None, []
    for line in body.splitlines():
        if line == "":
            if data:
                events.append((name, json.loads("\n".join(data))))
            name, data = None, []
        elif line.startswith("event: "):
            name = line[7:]
        elif line.startswith("data: "):
            data.append(line[6:])
    return events


def test_parcel_marker_yields_trace_and_persists(client_and_pool):
    client, pool, app = client_and_pool
    suffix = _suffix()
    human_id, parcel_no = f"person-lost-{suffix}", f"SF{suffix}"
    shelf, recording_id, event_id, detail_id = _insert_lost_fixture(pool, human_id, parcel_no)

    def responder(history, user_message, scope, trace, cancel, emit):
        trace.record_parcel(parcel_no)
        trace.record(event_id, detail_id)
        emit(f"包裹已定位[[cite:parcel={parcel_no}]]，有一次交互[[cite:event={event_id}:detail={detail_id}]]。")
        return ""

    app.state.agent_runtime.responder = responder
    session_id = client.post("/api/v1/agent/sessions", json={}).json()["id"]
    try:
        with client.stream(
            "POST",
            f"/api/v1/agent/sessions/{session_id}/chat",
            json={"message": f"快递 {parcel_no} 丢了", "scope": {"shelf_id": 1}},
        ) as response:
            body = "".join(response.iter_text())
        events = _parse_sse(body)
        kinds = [name for name, _ in events]
        assert kinds.count("done") == 1 and kinds[-1] == "done"
        assert kinds.index("trace") < kinds.index("citation") < kinds.index("done")
        assert "[[" not in body and "]]" not in body
        trace = next(payload["trace"] for name, payload in events if name == "trace")
        assert trace["type"] == "parcel_lost_trace" and trace["parcel_no"] == parcel_no
        assert trace["conclusion"] == "candidates_found"
        assert trace["anchor"]["shelf_id"] == shelf and trace["anchor"]["levels"] == 3
        assert trace["anchor"]["inbound_at"] == "2026-12-18T09:00:00.000Z"
        assert trace["anchor"]["pickup_code"] == "8-3-1024"
        assert trace["window"]["window_start"] == "2026-12-18T09:00:00.000Z"
        assert trace["window"]["window_source"] == "derived" and trace["window"]["anchor_outbound_at"] is None
        assert trace["unknown"] is None and trace["note"]
        assert [person["human_id"] for person in trace["persons"]] == [human_id]
        person = trace["persons"][0]
        assert person["event_count"] == 1 and person["icon_source"] == "frame"
        assert person["icon_url"] == f"/api/v1/events/{event_id}/action-details/{detail_id}/media"
        timeline = person["timeline"]
        assert [item["event_id"] for item in timeline] == [event_id]
        item = timeline[0]
        assert item["media_url"] == f"/api/v1/recordings/{recording_id}/media"
        assert item["thumbnail_url"] == f"/api/v1/events/{event_id}/action-details/{detail_id}/media"
        assert item["offset_seconds"] == 60 and item["started_at"] == "2026-12-18T09:10:00.000Z"
        done = next(payload for name, payload in events if name == "done")
        assert done["citation_count"] == 1 and done["attachment_count"] == 1
        stored = client.get(f"/api/v1/agent/sessions/{session_id}/messages").json()["items"]
        assistant = stored[1]
        assert assistant["content"] == ""
        assert [c["event_id"] for c in assistant["citations"]] == [event_id]
        assert assistant["attachments"] == [trace]
    finally:
        _delete_lost_fixture(pool, human_id, parcel_no)


def test_precheck_injects_result_and_delivers_trace_without_marker(client_and_pool):
    """Deterministic precheck: model answers without any marker, trace still sent."""
    client, pool, app = client_and_pool
    suffix = _suffix()
    human_id, parcel_no = f"person-precheck-{suffix}", f"SF{suffix}"
    shelf, recording_id, event_id, detail_id = _insert_lost_fixture(pool, human_id, parcel_no)
    seen: dict[str, str] = {}

    def responder(history, user_message, scope, trace, cancel, emit):
        seen["user_message"] = user_message
        # Simulate the bad path: plain narrative, no citation markers at all.
        emit("包裹已定位，时间窗内有一位人物在该货架层有过交互。")
        return ""

    app.state.agent_runtime.responder = responder
    session_id = client.post("/api/v1/agent/sessions", json={}).json()["id"]
    try:
        with client.stream(
            "POST",
            f"/api/v1/agent/sessions/{session_id}/chat",
            json={"message": f"快递单号 {parcel_no} 丢了，帮我找找接触过它的人"},
        ) as response:
            body = "".join(response.iter_text())
        events = _parse_sse(body)
        kinds = [name for name, _ in events]
        # The model saw the server-side lost-search result, not a bare question.
        assert "服务端已预检" in seen["user_message"]
        assert parcel_no in seen["user_message"]
        assert '"conclusion":"candidates_found"' in seen["user_message"]
        assert human_id in seen["user_message"]
        assert f'"event_id":{event_id}' in seen["user_message"]
        assert "没有快递单号字段" in seen["user_message"]
        # No marker from the model, yet exactly one trace attachment is delivered.
        assert kinds.count("trace") == 1 and kinds[-1] == "done" and "citation" not in kinds and "delta" not in kinds
        assert "[[" not in body and "]]" not in body
        trace = next(payload["trace"] for name, payload in events if name == "trace")
        assert trace["type"] == "parcel_lost_trace" and trace["parcel_no"] == parcel_no
        assert trace["conclusion"] == "candidates_found"
        done = next(payload for name, payload in events if name == "done")
        assert done["citation_count"] == 0 and done["attachment_count"] == 1
        stored = client.get(f"/api/v1/agent/sessions/{session_id}/messages").json()["items"]
        assistant = stored[1]
        assert assistant["content"] == ""
        assert assistant["citations"] == []
        assert assistant["attachments"] == [trace]
    finally:
        _delete_lost_fixture(pool, human_id, parcel_no)


def test_precheck_unregistered_number_relays_error_without_attachment(client_and_pool):
    """Unregistered number: error injected for relay, nothing registered or attached."""
    client, pool, app = client_and_pool
    suffix = _suffix()
    parcel_no = f"SFmissing{suffix}"
    seen: dict = {}

    def responder(history, user_message, scope, trace, cancel, emit):
        seen["user_message"] = user_message
        seen["allowed"] = trace.allowed_parcel(parcel_no)
        emit("该快递单号未登记，无法追溯。")
        return ""

    app.state.agent_runtime.responder = responder
    session_id = client.post("/api/v1/agent/sessions", json={}).json()["id"]
    with client.stream(
        "POST",
        f"/api/v1/agent/sessions/{session_id}/chat",
        json={"message": f"快递单号 {parcel_no} 丢了，帮我找找接触过它的人"},
    ) as response:
        body = "".join(response.iter_text())
    events = _parse_sse(body)
    kinds = [name for name, _ in events]
    assert "parcel_not_registered" in seen["user_message"]
    assert seen["allowed"] is False
    assert "trace" not in kinds
    done = next(payload for name, payload in events if name == "done")
    assert done["attachment_count"] == 0
    stored = client.get(f"/api/v1/agent/sessions/{session_id}/messages").json()["items"]
    assert stored[1]["attachments"] == []


def test_off_scope_question_returns_fallback_without_model(client_and_pool):
    """Requests outside lost-parcel traces never reach the model."""
    client, pool, app = client_and_pool
    calls_before = len(app.state.agent_runtime.calls)

    def responder(history, user_message, scope, trace, cancel, emit):
        emit("不应出现")
        return ""

    app.state.agent_runtime.responder = responder
    session_id = client.post("/api/v1/agent/sessions", json={}).json()["id"]
    with client.stream(
        "POST",
        f"/api/v1/agent/sessions/{session_id}/chat",
        json={"message": "最近有哪些事件？"},
    ) as response:
        body = "".join(response.iter_text())
    events = _parse_sse(body)
    kinds = [name for name, _ in events]
    assert len(app.state.agent_runtime.calls) == calls_before
    text = "".join(payload["text"] for name, payload in events if name == "delta")
    assert text == FALLBACK_TEXT
    assert "不应出现" not in body
    assert "trace" not in kinds and "citation" not in kinds
    done = next(payload for name, payload in events if name == "done")
    assert done["attachment_count"] == 0 and done["citation_count"] == 0
    stored = client.get(f"/api/v1/agent/sessions/{session_id}/messages").json()["items"]
    assert stored[1]["content"] == FALLBACK_TEXT
    assert stored[1]["attachments"] == [] and stored[1]["citations"] == []

def test_fabricated_and_duplicate_parcel_markers(client_and_pool):
    client, pool, app = client_and_pool
    suffix = _suffix()
    real, fake = f"SF-real-{suffix}", f"SF-fake-{suffix}"
    _, _, _, _ = _insert_lost_fixture(pool, f"person-dup-{suffix}", real)

    def responder(history, user_message, scope, trace, cancel, emit):
        trace.record_parcel(real)
        emit(f"真实[[cite:parcel={real}]]重复[[cite:parcel={real}]]伪造[[cite:parcel={fake}]]。")
        return ""

    app.state.agent_runtime.responder = responder
    session_id = client.post("/api/v1/agent/sessions", json={}).json()["id"]
    try:
        with client.stream(
            "POST", f"/api/v1/agent/sessions/{session_id}/chat", json={"message": f"{real} 和 {fake} 都丢了"}
        ) as response:
            body = "".join(response.iter_text())
        events = _parse_sse(body)
        kinds = [name for name, _ in events]
        assert kinds.count("trace") == 1 and kinds.count("done") == 1 and kinds[-1] == "done"
        deltas = "".join(payload["text"] for name, payload in events if name == "delta")
        assert deltas == ""
        assert "[[" not in body
        assert fake not in body
        trace = next(payload["trace"] for name, payload in events if name == "trace")
        assert trace["parcel_no"] == real
        done = next(payload for name, payload in events if name == "done")
        assert done["attachment_count"] == 1 and done["citation_count"] == 0
        stored = client.get(f"/api/v1/agent/sessions/{session_id}/messages").json()["items"][1]
        assert [item["parcel_no"] for item in stored["attachments"]] == [real]
        assert stored["citations"] == []
    finally:
        _delete_lost_fixture(pool, f"person-dup-{suffix}", real)


def test_stateless_chat_emits_trace_without_rows(client_and_pool):
    client, pool, app = client_and_pool
    suffix = _suffix()
    human_id, parcel_no = f"person-stateless-{suffix}", f"SF-stateless-{suffix}"
    _insert_lost_fixture(pool, human_id, parcel_no)

    def responder(history, user_message, scope, trace, cancel, emit):
        trace.record_parcel(parcel_no)
        emit(f"已定位[[cite:parcel={parcel_no}]]")
        return ""

    app.state.agent_runtime.responder = responder
    with pool.connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM agent_messages")
        before = cur.fetchone()[0]
    try:
        with client.stream(
            "POST", "/api/v1/agent/chat", json={"messages": [{"role": "user", "content": f"{parcel_no} 丢了"}]}
        ) as response:
            body = "".join(response.iter_text())
        events = _parse_sse(body)
        kinds = [name for name, _ in events]
        assert kinds.count("trace") == 1 and kinds[-1] == "done" and kinds.count("done") == 1
        done = next(payload for name, payload in events if name == "done")
        assert "session_id" not in done and "message_id" not in done and done["attachment_count"] == 1
        with pool.connection() as conn, conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM agent_messages")
            assert cur.fetchone()[0] == before
    finally:
        _delete_lost_fixture(pool, human_id, parcel_no)


def test_session_busy_rejects_concurrent_turn(client_and_pool):
    client, _, app = client_and_pool
    started = __import__("threading").Event()
    release = __import__("threading").Event()

    def responder(history, user_message, scope, trace, cancel, emit):
        started.set()
        release.wait(5)
        emit("完成")
        return "完成"

    app.state.agent_runtime.responder = responder
    session_id = client.post("/api/v1/agent/sessions", json={}).json()["id"]
    import threading

    result: dict = {}

    def first():
        result["first"] = client.post(
            f"/api/v1/agent/sessions/{session_id}/chat", json={"message": "快递单号 SFgate1234 丢了，慢问题"}
        ).text

    thread = threading.Thread(target=first)
    thread.start()
    assert started.wait(5)
    second = client.post(f"/api/v1/agent/sessions/{session_id}/chat", json={"message": "快递单号 SFgate1234 丢了，快问题"})
    release.set()
    thread.join(10)
    assert second.status_code == 409 and second.json()["code"] == "session_busy"
    assert "event: done" in result["first"]


def test_disconnect_persists_partial(client_and_pool):
    client, _, app = client_and_pool
    started = __import__("threading").Event()

    def responder(history, user_message, scope, trace, cancel, emit):
        emit("已生成部分")
        started.set()
        if not cancel.wait(5):
            emit("不应出现")
        raise TurnCancelled()

    app.state.agent_runtime.responder = responder
    session_id = client.post("/api/v1/agent/sessions", json={}).json()["id"]
    with client.stream(
        "POST", f"/api/v1/agent/sessions/{session_id}/chat", json={"message": "快递单号 SFgate1234 丢了，中断测试"}
    ) as response:
        for chunk in response.iter_text():
            if "已生成部分" in chunk:
                break
    assert started.wait(5)
    history = client.get(f"/api/v1/agent/sessions/{session_id}/messages").json()["items"]
    assert history[-1]["role"] == "assistant"
    assert history[-1]["content"] == "已生成部分"
    assert history[-1]["citations"] == []


def test_stateless_chat_leaves_no_rows(client_and_pool):
    client, pool, app = client_and_pool

    def responder(history, user_message, scope, trace, cancel, emit):
        emit(f"回放 {len(history)} 条后回答")
        return "回放后回答"

    app.state.agent_runtime.responder = responder
    with pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM agent_sessions")
            before = cur.fetchone()[0]
    response = client.post(
        "/api/v1/agent/chat",
        json={
            "messages": [
                {"role": "user", "content": "快递单号 SFgate1234 丢了，旧问题"},
                {"role": "assistant", "content": "旧回答"},
                {"role": "user", "content": "那这个人的录像呢？"},
            ],
            "scope": {"shelf_id": 3, "levels": 3},
        },
    )
    assert response.status_code == 200
    assert "回放 2 条后回答" in response.text
    assert '"session_id"' not in response.text
    assert app.state.agent_runtime.calls[-1]["history"] == [
        {"role": "user", "content": "快递单号 SFgate1234 丢了，旧问题"},
        {"role": "assistant", "content": "旧回答"},
    ]
    assert app.state.agent_runtime.calls[-1]["scope"] == {"shelf_id": 3, "levels": 3}
    with pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM agent_sessions")
            after = cur.fetchone()[0]
    assert after == before


def test_validation_errors(client_and_pool):
    client, _, _ = client_and_pool
    unknown = client.post("/api/v1/agent/sessions", json={"owner": "x"})
    assert unknown.status_code == 422 and unknown.json()["code"] == "validation_error"
    too_many = client.post(
        "/api/v1/agent/chat",
        json={"messages": [{"role": "user", "content": "x"}] * 51},
    )
    assert too_many.status_code == 413
    bad_scope = client.post(
        "/api/v1/agent/chat",
        json={"messages": [{"role": "user", "content": "x"}], "scope": {"parcel_no": "1"}},
    )
    assert bad_scope.status_code == 422
    not_user = client.post(
        "/api/v1/agent/chat",
        json={"messages": [{"role": "assistant", "content": "x"}]},
    )
    assert not_user.status_code == 422


def test_runtime_unavailable_keeps_reads(client_and_pool):
    client, _, app = client_and_pool
    session_id = client.post("/api/v1/agent/sessions", json={"title": "只读"}).json()["id"]

    class DownRuntime:
        def ensure_ready(self):
            from app.agent.runtime import RuntimeUnavailableError

            raise RuntimeUnavailableError("down")

    original = app.state.agent_runtime
    app.state.agent_runtime = DownRuntime()
    try:
        chat = client.post(f"/api/v1/agent/sessions/{session_id}/chat", json={"message": "你好"})
        assert chat.status_code == 503 and chat.json()["code"] == "dependency_unavailable"
        stateless = client.post(
            "/api/v1/agent/chat", json={"messages": [{"role": "user", "content": "你好"}]}
        )
        assert stateless.status_code == 503
        assert client.get(f"/api/v1/agent/sessions/{session_id}").status_code == 200
    finally:
        app.state.agent_runtime = original


def test_invalid_shelf_does_not_write_messages(client_and_pool):
    client, _, _ = client_and_pool
    session_id = client.post("/api/v1/agent/sessions", json={}).json()["id"]
    path = f"/api/v1/agent/sessions/{session_id}"
    for value in ("3", "E3", True, 1.0, 0, None, 2147483648):
        scope = {"shelf_id": value}
        for url, payload in ((path + "/chat", {"message": "查询"}),
                             ("/api/v1/agent/chat", {"messages": [{"role": "user", "content": "查询"}]})):
            resp = client.post(url, json={**payload, "scope": scope})
            assert resp.status_code == 422 and resp.json()["details"][0]["field"] == "scope.shelf_id"
    assert client.get(path + "/messages").json()["items"] == []

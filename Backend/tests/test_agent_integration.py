"""Agent conversation integration tests against a real PostgreSQL database.

Run inside the application container after migrations 001-004, e.g.:
    docker exec bayhack-backend python -m pytest tests/test_agent_integration.py -q
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest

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
            for role, content in (("user", "第一问"), ("assistant", "第一答"), ("user", "第二问")):
                cur.execute(
                    "INSERT INTO agent_messages (session_id, role, content, citations) "
                    "VALUES (%s, %s, %s, '[]'::jsonb)",
                    (session_id, role, content),
                )
    history = client.get(f"/api/v1/agent/sessions/{session_id}/messages", params={"limit": 2})
    assert history.status_code == 200
    body = history.json()
    assert [m["content"] for m in body["items"]] == ["第一问", "第一答"]
    assert body["next_cursor"] is not None
    rest = client.get(
        f"/api/v1/agent/sessions/{session_id}/messages",
        params={"after_id": body["next_cursor"]},
    ).json()
    assert [m["content"] for m in rest["items"]] == ["第二问"]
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
        "POST", f"/api/v1/agent/sessions/{session_id}/chat", json={"message": "今天 E3 有哪些交互"}
    ) as response:
        body = "".join(response.iter_text())
    assert "event: delta" in body and "event: done" in body
    assert '"finish_reason":"stop"' in body and '"citation_count":0' in body
    assert f'"session_id":{session_id}' in body

    history = client.get(f"/api/v1/agent/sessions/{session_id}/messages").json()["items"]
    assert [m["role"] for m in history] == ["user", "assistant"]
    assert history[0]["content"] == "今天 E3 有哪些交互"
    assert history[1]["content"] == "窗口内共查到 1 次交互。"
    assert history[1]["citations"] == []
    detail = client.get(f"/api/v1/agent/sessions/{session_id}").json()
    assert detail["title"] == "今天 E3 有哪些交互"


def test_second_turn_replays_history(client_and_pool):
    client, _, app = client_and_pool
    seen: list[list[dict]] = []

    def responder(history, user_message, scope, trace, cancel, emit):
        seen.append(list(history))
        emit(f"回答 {len(seen)}")
        return f"回答 {len(seen)}"

    app.state.agent_runtime.responder = responder
    session_id = client.post("/api/v1/agent/sessions", json={}).json()["id"]
    client.post(f"/api/v1/agent/sessions/{session_id}/chat", json={"message": "第一问"})
    client.post(f"/api/v1/agent/sessions/{session_id}/chat", json={"message": "第二问"})
    assert seen[0] == []
    assert seen[1] == [
        {"role": "user", "content": "第一问"},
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
        "POST", f"/api/v1/agent/sessions/{session_id}/chat", json={"message": "查一下"}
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
            f"/api/v1/agent/sessions/{session_id}/chat", json={"message": "慢问题"}
        ).text

    thread = threading.Thread(target=first)
    thread.start()
    assert started.wait(5)
    second = client.post(f"/api/v1/agent/sessions/{session_id}/chat", json={"message": "快问题"})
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
        "POST", f"/api/v1/agent/sessions/{session_id}/chat", json={"message": "中断测试"}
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
                {"role": "user", "content": "旧问题"},
                {"role": "assistant", "content": "旧回答"},
                {"role": "user", "content": "新问题"},
            ],
            "scope": {"shelf_id": 3, "levels": 3},
        },
    )
    assert response.status_code == 200
    assert "回放 2 条后回答" in response.text
    assert '"session_id"' not in response.text
    assert app.state.agent_runtime.calls[-1]["history"] == [
        {"role": "user", "content": "旧问题"},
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

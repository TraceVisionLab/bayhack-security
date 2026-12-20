"""Agent conversation routes: persistent sessions + stateless/stateful chat.

Both chat entrances share one pipeline: readiness pre-check -> (stateful)
persist the user row -> worker thread streams raw model text -> citation
markers are verified against this turn's tool trace and rebuilt from the
database -> SSE forwards ``delta``/``citation`` -> exactly one terminal
event (``done``/``error``); client disconnect sets the cancel event, stops
generation and (stateful) persists the partial answer.  All routes hang off
the shared ``admit`` gate; MVP performs no authentication (single-user
deployment on a trusted network only).
"""

from __future__ import annotations

import asyncio
import json
import queue
import threading
from pathlib import Path

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, StreamingResponse

from ..agent import tools as agent_tools
from ..agent.parcel_precheck import (
    FALLBACK_TEXT,
    ParcelPrecheck,
    augment_message,
    candidate_tokens,
    history_parcel_tokens,
    is_lost_trace_request,
    run_precheck,
)
from ..core.admission import admit
from ..agent.runtime import (
    CitationMarkerParser,
    RuntimeUnavailableError,
    TurnCancelled,
    TurnTrace,
)
from ..core.errors import ApiError, get_request_id
from ..domain.derive import cover_url, frame_media_url, offset_seconds, recording_media_url
from ..domain.lost_trace import LostTrace, TraceEntry, TraceEvent, lost_trace
from ..domain.validation import (
    extract_query_params,
    format_timestamp,
    forbid_unknown_fields,
    parse_ascii_int,
    parse_limit,
    parse_positive_id,
    parse_timestamp,
    require_fields,
    validate_id_text,
    validate_shelf_id,
)

router = APIRouter(
    prefix="/api/v1/agent", tags=["agent-conversation"], dependencies=[Depends(admit)]
)

_MAX_BODY_BYTES = 256 * 1024
_MAX_STATELESS_MESSAGES = 50
_MAX_MESSAGE_CHARS = 16000
_SCOPE_FIELDS = {
    "human_id",
    "action",
    "camera_id",
    "shelf_id",
    "levels",
    "recording_id",
    "time_from",
    "time_to",
}
_ACTIONS = ("in", "out", "interaction")
_SESSION_COLUMNS = "id, title, created_at, updated_at"
_MESSAGE_COLUMNS = "id, role, content, citations, attachments, created_at"


def _validation(message: str, field: str, reason: str) -> ApiError:
    return ApiError(
        422, "validation_error", message, details=[{"field": field, "reason": reason}]
    )


def _pool(request: Request):
    pool = getattr(request.app.state, "pool", None)
    if pool is None:
        raise ApiError(503, "dependency_unavailable", "database unavailable")
    return pool


def _not_found() -> ApiError:
    return ApiError(
        404,
        "not_found",
        "session_id not found",
        details=[{"field": "session_id", "reason": "not_found"}],
    )


def _fmt(value) -> str | None:
    return format_timestamp(value) if value is not None else None


def _session_item(row) -> dict:
    return {
        "id": row[0],
        "title": row[1],
        "created_at": _fmt(row[2]),
        "updated_at": _fmt(row[3]),
    }


def _message_item(row) -> dict:
    return {
        "id": row[0],
        "role": row[1],
        "content": row[2],
        "citations": row[3] if isinstance(row[3], list) else [],
        "attachments": row[4] if isinstance(row[4], list) else [],
        "created_at": _fmt(row[5]),
    }


def _parse_json(raw: bytes) -> dict:
    if not raw.strip():
        return {}
    try:
        body = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise _validation("request body must be valid JSON", "body", "invalid_json") from None
    if not isinstance(body, dict):
        raise _validation("request body must be a JSON object", "body", "invalid_type")
    return body


async def _body_json(request: Request) -> dict:
    return _parse_json(await request.body())


# --------------------------------------------------------------------------
# Sessions
# --------------------------------------------------------------------------


@router.post("/sessions", status_code=201)
async def create_session(request: Request) -> JSONResponse:
    pool = _pool(request)
    body = await _body_json(request)
    forbid_unknown_fields(body, {"title"}, "")
    title = body.get("title")
    if title is not None:
        if not isinstance(title, str):
            raise _validation("title must be a string", "title", "invalid_type")
        if len(title) > 200:
            raise _validation("title must be at most 200 characters", "title", "out_of_range")
        if title == "":
            title = None
    with pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"INSERT INTO agent_sessions (title) VALUES (%s) "
                f"RETURNING {_SESSION_COLUMNS}",
                (title,),
            )
            row = cur.fetchone()
    return JSONResponse(status_code=201, content=_session_item(row))


@router.get("/sessions")
async def list_sessions(request: Request) -> JSONResponse:
    pool = _pool(request)
    query = extract_query_params(request.query_params, {"cursor", "limit"})
    cursor = parse_ascii_int(query["cursor"], "cursor", minimum=0) if "cursor" in query else None
    limit = parse_limit(query)
    conditions: list[str] = []
    params: list = []
    if cursor is not None:
        conditions.append("id < %s")
        params.append(cursor)
    where = (" WHERE " + " AND ".join(conditions)) if conditions else ""
    params.append(limit + 1)
    with pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"SELECT {_SESSION_COLUMNS} FROM agent_sessions{where} "
                "ORDER BY id DESC LIMIT %s",
                params,
            )
            rows = cur.fetchall()
    has_next = len(rows) > limit
    page = rows[:limit] if has_next else rows
    return JSONResponse(
        {
            "items": [_session_item(row) for row in page],
            "next_cursor": str(page[-1][0]) if has_next and page else None,
        }
    )


@router.get("/sessions/{session_id}")
async def get_session(request: Request, session_id: str) -> JSONResponse:
    pool = _pool(request)
    parsed_id = parse_positive_id(session_id, "session_id")
    with pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"SELECT {_SESSION_COLUMNS} FROM agent_sessions WHERE id = %s",
                (parsed_id,),
            )
            row = cur.fetchone()
    if row is None:
        raise _not_found()
    return JSONResponse(_session_item(row))


@router.get("/sessions/{session_id}/messages")
async def list_messages(request: Request, session_id: str) -> JSONResponse:
    pool = _pool(request)
    parsed_id = parse_positive_id(session_id, "session_id")
    query = extract_query_params(request.query_params, {"after_id", "limit"})
    after_id = (
        parse_ascii_int(query["after_id"], "after_id", minimum=0)
        if "after_id" in query
        else 0
    )
    limit = parse_limit(query, default=100)
    with pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM agent_sessions WHERE id = %s", (parsed_id,))
            if cur.fetchone() is None:
                raise _not_found()
            cur.execute(
                f"SELECT {_MESSAGE_COLUMNS} FROM agent_messages "
                "WHERE session_id = %s AND id > %s ORDER BY id ASC LIMIT %s",
                (parsed_id, after_id, limit + 1),
            )
            rows = cur.fetchall()
    has_next = len(rows) > limit
    page = rows[:limit] if has_next else rows
    return JSONResponse(
        {
            "items": [_message_item(row) for row in page],
            "next_cursor": str(page[-1][0]) if has_next and page else None,
        }
    )


# --------------------------------------------------------------------------
# Chat validation
# --------------------------------------------------------------------------


def _validate_scope(raw) -> tuple[dict, dict]:
    """Return (parsed scope for tools, raw scope for the runtime prompt)."""
    if raw is None:
        return {}, {}
    if not isinstance(raw, dict):
        raise _validation("scope must be an object", "scope", "invalid_type")
    forbid_unknown_fields(raw, _SCOPE_FIELDS, "scope")
    parsed: dict = {}
    if "shelf_id" in raw:
        parsed["shelf_id"] = validate_shelf_id(raw["shelf_id"], "scope.shelf_id")
    for field in ("human_id", "camera_id"):
        if field in raw:
            parsed[field] = validate_id_text(raw[field], field)
    if "action" in raw:
        if raw["action"] not in _ACTIONS:
            raise _validation(
                "action must be one of in, out, interaction", "action", "invalid_action"
            )
        parsed["action"] = raw["action"]
    if "levels" in raw:
        value = raw["levels"]
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 20:
            raise _validation("levels must be between 1 and 20", "levels", "out_of_range")
        parsed["levels"] = value
    if "recording_id" in raw:
        value = raw["recording_id"]
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise _validation(
                "recording_id must be a positive integer", "recording_id", "out_of_range"
            )
        parsed["recording_id"] = value
    for field in ("time_from", "time_to"):
        if field in raw:
            parsed[field] = parse_timestamp(raw[field], field)
    if (
        parsed.get("time_from") is not None
        and parsed.get("time_to") is not None
        and parsed["time_to"] <= parsed["time_from"]
    ):
        raise _validation("time_to must be after time_from", "time_to", "invalid_window")
    return parsed, raw


def _validate_messages(raw) -> list[dict]:
    if not isinstance(raw, list) or not raw:
        raise _validation("messages must be a non-empty array", "messages", "required")
    if len(raw) > _MAX_STATELESS_MESSAGES:
        raise ApiError(413, "payload_too_large", "too many messages")
    messages: list[dict] = []
    for item in raw:
        if not isinstance(item, dict):
            raise _validation("each message must be an object", "messages", "invalid_type")
        forbid_unknown_fields(item, {"role", "content"}, "messages[]")
        require_fields(item, {"role", "content"}, "messages[]")
        if item["role"] not in ("user", "assistant"):
            raise _validation("role must be user or assistant", "role", "invalid_role")
        if not isinstance(item["content"], str):
            raise _validation("content must be a string", "content", "invalid_type")
        messages.append({"role": item["role"], "content": item["content"]})
    if messages[-1]["role"] != "user":
        raise _validation("last message must be user", "messages", "invalid_role")
    return messages


def _sse(name: str, payload: dict) -> str:
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return f"event: {name}\ndata: {data}\n\n"


def _active_state(request: Request) -> tuple[set, threading.Lock]:
    lock = getattr(request.app.state, "agent_active_lock", None)
    active = getattr(request.app.state, "agent_active_sessions", None)
    if lock is None or active is None:
        lock = threading.Lock()
        active = set()
        request.app.state.agent_active_lock = lock
        request.app.state.agent_active_sessions = active
    return active, lock


def _validate_marker(pool, trace: TurnTrace, event_id: int, detail_id: int | None):
    allowed = False
    for _ in range(3):
        if trace.allowed(event_id, detail_id):
            allowed = True
            break
        threading.Event().wait(0.1)
    if not allowed:
        return None
    with pool.connection() as conn:
        return agent_tools.build_citation(conn, event_id, detail_id)


def _trace_event_item(event: TraceEvent) -> dict:
    thumbnail_id = event.thumbnail_action_detail_id
    return {
        "event_id": event.event_id,
        "action": event.action,
        "started_at": _fmt(event.started_at),
        "recording_id": event.recording_id,
        "camera_id": event.camera_id,
        "shelf_id": event.shelf_id,
        "levels": event.levels,
        "media_url": recording_media_url(event.recording_id, event.recording_file_path),
        "offset_seconds": offset_seconds(event.started_at, event.recording_started_at),
        "thumbnail_url": (
            frame_media_url(event.event_id, thumbnail_id, event.thumbnail_image_path)
            if thumbnail_id is not None
            else None
        ),
    }


def _trace_person_item(person: TraceEntry) -> dict:
    icon = person.icon
    icon_url = None
    if icon.source == "frame":
        icon_url = frame_media_url(icon.event_id, icon.action_detail_id, icon.image_path)
    elif icon.source == "cover" and person.human_id is not None:
        icon_url = cover_url(person.human_id, person.cover_path)
    return {
        "human_id": person.human_id,
        "event_count": len(person.events),
        "first_interacted_at": _fmt(person.events[0].started_at),
        "last_interacted_at": _fmt(person.events[-1].started_at),
        "icon_url": icon_url,
        "icon_source": icon.source,
        "timeline": [_trace_event_item(event) for event in person.events],
    }


def _trace_attachment(result: LostTrace) -> dict:
    """Frontend projection of a lost trace: media URLs derived from row keys."""
    return {
        "type": "parcel_lost_trace",
        "parcel_no": result.parcel_no,
        "conclusion": result.conclusion,
        "anchor": {
            "shelf_id": result.anchor["shelf_id"],
            "levels": result.anchor["levels"],
            "pickup_code": result.anchor["pickup_code"],
            "inbound_at": _fmt(result.anchor["inbound_at"]),
        },
        "window": {
            "window_start": _fmt(result.window_start),
            "window_end": _fmt(result.window_end),
            "window_source": result.window_source,
            "anchor_outbound_at": _fmt(result.anchor_outbound_at),
        },
        "persons": [_trace_person_item(person) for person in result.persons],
        "unknown": _trace_person_item(result.unknown) if result.unknown is not None else None,
        "note": result.note,
    }


def _validate_parcel(pool, trace: TurnTrace, parcel_no: str) -> dict | None:
    allowed = False
    for _ in range(3):
        if trace.allowed_parcel(parcel_no):
            allowed = True
            break
        threading.Event().wait(0.1)
    if not allowed:
        return None
    with pool.connection() as conn:
        try:
            return _trace_attachment(lost_trace(conn, parcel_no))
        except ApiError:
            return None


# --------------------------------------------------------------------------
# Chat pipeline
# --------------------------------------------------------------------------


async def _start_chat(
    request: Request,
    *,
    session_id: int | None,
    history: list[dict],
    user_message: str,
    scope_raw: dict,
) -> StreamingResponse:
    pool = _pool(request)
    runtime = getattr(request.app.state, "agent_runtime", None)
    if runtime is None:
        raise ApiError(503, "dependency_unavailable", "agent runtime unavailable")
    try:
        await asyncio.to_thread(runtime.ensure_ready)
    except RuntimeUnavailableError:
        raise ApiError(503, "dependency_unavailable", "agent runtime unavailable") from None
    except Exception:
        raise ApiError(503, "dependency_unavailable", "agent runtime unavailable") from None

    active, active_lock = _active_state(request)
    if session_id is not None:
        with pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1 FROM agent_sessions WHERE id = %s", (session_id,))
                if cur.fetchone() is None:
                    raise _not_found()
        with active_lock:
            if session_id in active:
                raise ApiError(
                    409,
                    "session_busy",
                    "session is busy",
                    details=[{"field": "session_id", "reason": "session_busy"}],
                )
            active.add(session_id)
        try:
            with pool.connection() as conn:
                with conn.transaction():
                    with conn.cursor() as cur:
                        cur.execute(
                            "INSERT INTO agent_messages (session_id, role, content, citations) "
                            "VALUES (%s, 'user', %s, '[]'::jsonb)",
                            (session_id, user_message),
                        )
                        cur.execute(
                            "UPDATE agent_sessions SET title = COALESCE(title, %s), "
                            "updated_at = now() WHERE id = %s",
                            (user_message[:50], session_id),
                        )
        except Exception:
            with active_lock:
                active.discard(session_id)
            raise

    settings = request.app.state.settings
    trace_dir = Path(settings.agent_data_root) / "trace"
    try:
        trace_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    trace = TurnTrace(trace_dir / "current.jsonl")
    # Scope gate: this agent only handles lost-parcel traces.  Anything else
    # returns the fallback text without calling the model.
    history_user_texts = [
        str(item.get("content") or "") for item in history if item.get("role") == "user"
    ]
    allowed = is_lost_trace_request(user_message, history_user_texts)
    # Deterministic lost-parcel precheck: numbers in this message are resolved
    # server-side (registered in the trace, injected into the model prompt)
    # so the answer never depends on the model choosing the right tool.
    precheck = ParcelPrecheck()
    if allowed:
        precheck_text = user_message
        if not candidate_tokens(user_message):
            precheck_text = (
                user_message + " " + " ".join(history_parcel_tokens(history_user_texts))
            )
        try:
            with pool.connection() as conn:
                precheck = run_precheck(conn, trace, precheck_text)
        except Exception:
            precheck = ParcelPrecheck()
    model_message = augment_message(user_message, precheck) if allowed else user_message
    # A successful lookup delivers evidence cards only: the model's narrative
    # text is neither streamed nor persisted.
    suppress_text = bool(precheck.traces)
    cancel = threading.Event()
    queue_: queue.Queue = queue.Queue(maxsize=1024)
    parser = CitationMarkerParser()
    visible_parts: list[str] = []
    sent_parts: list[str] = []
    citations: list[dict] = []
    attachments: list[dict] = []

    def _put(item) -> bool:
        while not cancel.is_set():
            try:
                queue_.put(item, timeout=0.25)
                return True
            except queue.Full:
                continue
        return False

    def _put_terminal(item) -> None:
        for _ in range(8):
            try:
                queue_.put(item, timeout=0.25)
                return
            except queue.Full:
                continue

    def emit_raw(chunk: str) -> None:
        if cancel.is_set() or not chunk:
            return
        visible, markers = parser.feed(chunk)
        if visible and not suppress_text:
            visible_parts.append(visible)
            _put(("delta", visible))
        for marker in markers:
            if marker.kind == "parcel":
                parcel_no = marker.parcel_no or ""
                if any(item.get("parcel_no") == parcel_no for item in attachments):
                    continue
                attachment = _validate_parcel(pool, trace, parcel_no)
                if attachment is not None:
                    attachments.append(attachment)
                    _put(("trace", attachment))
                continue
            citation = _validate_marker(pool, trace, marker.event_id, marker.action_detail_id)
            if citation is not None:
                citations.append(citation)
                _put(("citation", citation))

    def _insert_assistant(content: str, items: list[dict], attached: list[dict]) -> int | None:
        with pool.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(
                        "INSERT INTO agent_messages (session_id, role, content, citations, attachments) "
                        "VALUES (%s, 'assistant', %s, %s::jsonb, %s::jsonb) RETURNING id",
                        (
                            session_id,
                            content,
                            json.dumps(items, ensure_ascii=False),
                            json.dumps(attached, ensure_ascii=False),
                        ),
                    )
                    new_id = cur.fetchone()[0]
                    cur.execute(
                        "UPDATE agent_sessions SET updated_at = now() WHERE id = %s",
                        (session_id,),
                    )
        return new_id

    def worker() -> None:
        error: tuple[str, str] | None = None
        cancelled = False
        try:
            if allowed:
                runtime.run_turn(history, model_message, scope_raw, trace, cancel, emit_raw)
            else:
                emit_raw(FALLBACK_TEXT)
        except TurnCancelled:
            cancelled = True
        except RuntimeUnavailableError:
            error = ("dependency_unavailable", "agent runtime unavailable")
        except Exception:
            error = ("dependency_unavailable", "agent runtime failed")
        if cancel.is_set():
            cancelled = True
        if not cancelled and error is None:
            tail = parser.flush()
            if tail and not suppress_text:
                visible_parts.append(tail)
                _put(("delta", tail))
        if not cancelled and error is None:
            # Attachment guarantee: the model may have answered from the
            # injected precheck without emitting [[cite:parcel=…]]; the
            # structured trace is still delivered (and persisted) once.
            for parcel_no, lost in precheck.traces.items():
                if any(item.get("parcel_no") == parcel_no for item in attachments):
                    continue
                attachment = _trace_attachment(lost)
                attachments.append(attachment)
                _put(("trace", attachment))
        visible_all = "".join(visible_parts)
        sent_all = "".join(sent_parts)
        assistant_id = None
        persist_failed = False
        if session_id is not None:
            try:
                if cancelled:
                    if sent_all.strip():
                        _insert_assistant(sent_all, [], [])
                elif error is None:
                    assistant_id = _insert_assistant(visible_all, citations, attachments)
            except Exception:
                persist_failed = True
            with active_lock:
                active.discard(session_id)
        if cancelled:
            _put_terminal(("closed", None))
        elif error is not None or persist_failed:
            _put_terminal(
                (
                    "error",
                    {
                        "code": "dependency_unavailable",
                        "message": error[1] if error else "agent runtime failed",
                        "request_id": get_request_id(),
                    },
                )
            )
        else:
            payload: dict = {
                "finish_reason": "stop",
                "citation_count": len(citations),
                "attachment_count": len(attachments),
            }
            if session_id is not None:
                payload["session_id"] = session_id
                payload["message_id"] = assistant_id
            _put_terminal(("done", payload))

    async def generate():
        terminal = False
        try:
            while True:
                if await request.is_disconnected():
                    cancel.set()
                    break
                try:
                    kind, payload = await asyncio.wait_for(
                        asyncio.to_thread(queue_.get, timeout=0.25), timeout=1.0
                    )
                except (asyncio.TimeoutError, queue.Empty):
                    continue
                if kind == "delta":
                    sent_parts.append(payload)
                    yield _sse("delta", {"text": payload})
                elif kind == "citation":
                    yield _sse("citation", {"citation": payload})
                elif kind == "trace":
                    yield _sse("trace", {"trace": payload})
                elif kind == "done":
                    yield _sse("done", payload)
                    terminal = True
                    break
                elif kind == "error":
                    yield _sse("error", payload)
                    terminal = True
                    break
                elif kind == "closed":
                    terminal = True
                    break
        finally:
            if not terminal:
                cancel.set()

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/chat")
async def stateless_chat(request: Request) -> StreamingResponse:
    raw = await request.body()
    if len(raw) > _MAX_BODY_BYTES:
        raise ApiError(413, "payload_too_large", "request body too large")
    body = _parse_json(raw)
    forbid_unknown_fields(body, {"messages", "scope"}, "")
    require_fields(body, {"messages"}, "")
    messages = _validate_messages(body["messages"])
    _, scope_raw = _validate_scope(body.get("scope"))
    return await _start_chat(
        request,
        session_id=None,
        history=messages[:-1],
        user_message=messages[-1]["content"],
        scope_raw=scope_raw,
    )


@router.post("/sessions/{session_id}/chat")
async def stateful_chat(request: Request, session_id: str) -> StreamingResponse:
    pool = _pool(request)
    parsed_id = parse_positive_id(session_id, "session_id")
    body = await _body_json(request)
    forbid_unknown_fields(body, {"message", "scope"}, "")
    require_fields(body, {"message"}, "")
    message = body["message"]
    if not isinstance(message, str) or not message:
        raise _validation("message must be a non-empty string", "message", "required")
    if len(message) > _MAX_MESSAGE_CHARS:
        raise _validation(
            "message is too long", "message", "out_of_range"
        )
    _, scope_raw = _validate_scope(body.get("scope"))
    with pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM agent_sessions WHERE id = %s", (parsed_id,))
            if cur.fetchone() is None:
                raise _not_found()
            cur.execute(
                "SELECT role, content FROM agent_messages WHERE session_id = %s "
                "ORDER BY id DESC LIMIT 200",
                (parsed_id,),
            )
            rows = cur.fetchall()
    history = [{"role": r[0], "content": r[1]} for r in reversed(rows)]
    return await _start_chat(
        request,
        session_id=parsed_id,
        history=history,
        user_message=message,
        scope_raw=scope_raw,
    )

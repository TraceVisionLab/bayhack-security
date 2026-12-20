#!/usr/bin/env python3
"""Read-only MCP stdio server exposing the three BayHack trace tools.

Launched by DeepSeek Harness as an MCP subprocess. Speaker: newline-delimited
JSON-RPC 2.0 (MCP stdio transport). Only SELECT statements run; the caller's
``scope`` (written per turn to ``AGENT_SCOPE_FILE``) is intersected with any
model-supplied filters, and every returned citable row key is appended to the
turn trace file ``AGENT_TOOL_TRACE`` (JSONL) so the backend can verify that
``citation`` events only reference rows this turn actually fetched.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import psycopg  # noqa: E402

from app.agent import tools as agent_tools  # noqa: E402
from app.core.config import Settings  # noqa: E402
from app.core.errors import ApiError  # noqa: E402
from app.domain.validation import (  # noqa: E402
    MAX_SHELF_ID,
    format_timestamp,
    parse_timestamp,
    validate_id_text,
    validate_shelf_id,
)

SERVER_NAME = "bayhack-readonly"
SERVER_VERSION = "0.1.0"
_PROTOCOL_FALLBACK = "2024-11-05"

_FILTER_FIELDS = ("human_id", "action", "camera_id", "shelf_id", "levels", "recording_id")

TOOLS = [
    {
        "name": "bayhack_list_events",
        "description": (
            "List security events newest-first, optionally filtered. "
            "Filters are intersected with the caller-mandated scope; the "
            "scope always wins. Returns event id, human_id, action, "
            "camera_id, times, recording_id, shelf_id and levels."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "human_id": {"type": "string"},
                "action": {"type": "string", "enum": ["in", "out", "interaction"]},
                "camera_id": {"type": "string"},
                "shelf_id": {"type": "integer", "minimum": 1, "maximum": MAX_SHELF_ID},
                "levels": {"type": "integer", "minimum": 1, "maximum": 20},
                "recording_id": {"type": "integer", "minimum": 1},
                "time_from": {"type": "string", "description": "ISO 8601 UTC, inclusive"},
                "time_to": {"type": "string", "description": "ISO 8601 UTC, exclusive"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
            },
        },
    },
    {
        "name": "bayhack_event_detail",
        "description": (
            "One event with its recording summary, up to 5 key frames "
            "(id, shelf_id, levels, frame_index, captured_at) and person "
            "cover availability. Returns null fields when the event does "
            "not exist or lies outside the caller-mandated scope."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"event_id": {"type": "integer", "minimum": 1}},
            "required": ["event_id"],
        },
    },
    {
        "name": "bayhack_person",
        "description": (
            "Person profile by human_id (never includes the feature "
            "vector): id, first_seen_at, cover availability and the "
            "latest-event triple (event_id, action, started_at)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"human_id": {"type": "string"}},
            "required": ["human_id"],
        },
    },
    {
        "name": "bayhack_parcel_lost_search",
        "description": (
            "Lost-parcel trace by exact parcel number: the latest inbound "
            "anchor (shelf, level, inbound time), the window up to now "
            "(truncated by the next outbound), every identified person who "
            "interacted with that shelf level inside the window with their "
            "event times, and the merged unidentified events. Not restricted "
            "by the caller scope. Returns {error, message} when the parcel "
            "is not registered or was never inbound."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"parcel_no": {"type": "string", "minLength": 1, "maxLength": 100}},
            "required": ["parcel_no"],
        },
    },
]

_conn = None


def _connection():
    global _conn
    if _conn is None:
        _conn = psycopg.connect(Settings.from_env().conninfo(), connect_timeout=5)
    return _conn


def _parse_scope(raw: dict) -> dict:
    parsed: dict = {}
    for field in _FILTER_FIELDS:
        if field == "shelf_id" and field in raw:
            parsed[field] = validate_shelf_id(raw[field])
        elif raw.get(field) is not None:
            parsed[field] = raw[field]
    for field in ("time_from", "time_to"):
        if raw.get(field) is not None:
            value = raw[field]
            parsed[field] = parse_timestamp(value, field) if isinstance(value, str) else value
    return parsed


def _forced_scope() -> dict:
    path = os.environ.get("AGENT_SCOPE_FILE", "")
    if not path:
        return {}
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return _parse_scope(raw if isinstance(raw, dict) else {})


def _intersect(requested: dict, forced: dict) -> dict | None:
    """Merge model filters with the forced scope; None means empty intersection."""
    merged = dict(requested)
    for field in _FILTER_FIELDS:
        if field in forced:
            if field in merged and merged[field] != forced[field]:
                return None
            merged[field] = forced[field]
    start = max(
        (v for v in (requested.get("time_from"), forced.get("time_from")) if v is not None),
        default=None,
    )
    end = min(
        (v for v in (requested.get("time_to"), forced.get("time_to")) if v is not None),
        default=None,
    )
    if start is not None and end is not None and start >= end:
        return None
    if start is not None:
        merged["time_from"] = start
    if end is not None:
        merged["time_to"] = end
    return merged


def _trace_write(item: dict) -> None:
    path = os.environ.get("AGENT_TOOL_TRACE", "")
    if not path:
        return
    try:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(item, separators=(",", ":"), ensure_ascii=False) + "\n")
    except OSError:
        pass


def _trace(event_id: int, action_detail_id: int | None) -> None:
    _trace_write({"event_id": event_id, "action_detail_id": action_detail_id})


def _trace_parcel(parcel_no: str) -> None:
    _trace_write({"parcel_no": parcel_no})


def _within_scope(event: dict, forced: dict) -> bool:
    checks = {
        "human_id": event.get("human_id"),
        "action": event.get("action"),
        "camera_id": event.get("camera_id"),
        "shelf_id": event.get("shelf_id"),
        "levels": event.get("levels"),
        "recording_id": event.get("recording_id"),
    }
    for field, want in forced.items():
        if field == "time_from":
            if event["started_at"] is None or event["started_at"] < format_timestamp(want):
                return False
        elif field == "time_to":
            if event["started_at"] is None or event["started_at"] >= format_timestamp(want):
                return False
        elif checks.get(field) != want:
            return False
    return True


def _result(payload, is_error: bool = False) -> dict:
    text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


def _call_tool(name: str, args: dict) -> dict:
    if not isinstance(args, dict):
        args = {}
    conn = _connection()
    forced = _forced_scope()
    if name == "bayhack_list_events":
        requested = _parse_scope(args)
        effective = _intersect(requested, forced)
        if effective is None:
            return _result({"items": [], "note": "filters conflict with caller scope"})
        limit = args.get("limit", 20)
        if isinstance(limit, bool) or not isinstance(limit, int):
            return _result("limit must be an integer", is_error=True)
        rows = agent_tools.list_events(conn, effective, limit=max(1, min(limit, 100)))
        for row in rows:
            _trace(row["id"], None)
        return _result({"items": rows})
    if name == "bayhack_event_detail":
        event_id = args.get("event_id")
        if isinstance(event_id, bool) or not isinstance(event_id, int) or event_id < 1:
            return _result("event_id must be a positive integer", is_error=True)
        detail = agent_tools.event_detail(conn, event_id)
        if detail is None or not _within_scope(detail["event"], forced):
            return _result({"event": None, "recording": None, "action_details": [], "person": None})
        _trace(event_id, None)
        for frame in detail["action_details"]:
            _trace(event_id, frame["id"])
        return _result(detail)
    if name == "bayhack_person":
        human_id = args.get("human_id")
        if not isinstance(human_id, str) or not human_id:
            return _result("human_id must be a non-empty string", is_error=True)
        return _result(agent_tools.get_person(conn, human_id))
    if name == "bayhack_parcel_lost_search":
        parcel_no = args.get("parcel_no")
        if not isinstance(parcel_no, str) or not parcel_no:
            return _result("parcel_no must be a non-empty string", is_error=True)
        try:
            validate_id_text(parcel_no, "parcel_no")
        except ApiError:
            return _result("parcel_no must be 1-100 characters without control characters", is_error=True)
        summary = agent_tools.parcel_lost_search(conn, parcel_no)
        if "error" not in summary:
            # Not intersected with the forced scope: the anchor and window come
            # from the parcel records. Returned rows stay citable like any tool.
            _trace_parcel(parcel_no)
            for person in summary["persons"]:
                for event in person["events"]:
                    _trace(event["event_id"], None)
            for event in summary["unknown_events"]:
                _trace(event["event_id"], None)
        return _result(summary)
    return _result(f"unknown tool: {name}", is_error=True)


def _handle(message: dict):
    method = message.get("method")
    request_id = message.get("id")
    params = message.get("params") if isinstance(message.get("params"), dict) else {}
    if method == "initialize":
        result = {
            "protocolVersion": params.get("protocolVersion") or _PROTOCOL_FALLBACK,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        try:
            result = _call_tool(params.get("name", ""), params.get("arguments") or {})
        except Exception as exc:  # never leak internals to the model beyond class
            result = _result(f"tool call failed ({type(exc).__name__})", is_error=True)
    elif request_id is None:
        return None  # notification, e.g. notifications/initialized
    else:
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "error": {"code": -32601, "message": f"method not found: {method}"},
        }
    if request_id is None:
        return None
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def main() -> int:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if not isinstance(message, dict):
            continue
        response = _handle(message)
        if response is not None:
            print(json.dumps(response, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

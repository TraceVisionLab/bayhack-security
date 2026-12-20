"""Read-only query tools backing the conversation Agent.

Every function only SELECTs from the four core tables and never returns
``feature``, ``cover_path``, ``image_path`` or ``file_path`` values; media
exposure is limited to availability booleans, mirroring the frontend read API.
``scope`` here is the already-validated filter dict (datetimes for the time
window); unknown keys are ignored.
"""

from __future__ import annotations

from datetime import datetime, timezone

from ..core.errors import ApiError
from ..domain.derive import availability, parse_captured_at
from ..domain.lost_trace import lost_trace
from ..domain.validation import format_timestamp

_EVENT_COLUMNS = (
    "e.id, e.human_id, e.action, e.camera_id, e.started_at, e.ended_at, "
    "e.recording_id, COALESCE(e.shelf_id, d.shelf_id), "
    "COALESCE(e.levels, d.levels), COALESCE(e.review_reasons, '{}'::text[])"
)
_EVENT_FROM = (
    "FROM events e LEFT JOIN LATERAL ("
    "SELECT shelf_id, levels FROM action_details "
    "WHERE event_id = e.id ORDER BY id LIMIT 1"
    ") d ON TRUE"
)


def _fmt(value: datetime | None) -> str | None:
    return format_timestamp(value) if value is not None else None


def _event_item(row) -> dict:
    return {
        "id": row[0],
        "human_id": row[1],
        "action": row[2],
        "camera_id": row[3],
        "started_at": _fmt(row[4]),
        "ended_at": _fmt(row[5]),
        "recording_id": row[6],
        "shelf_id": row[7],
        "levels": row[8],
        "review_reasons": list(row[9] or []),
    }


def list_events(conn, scope: dict, limit: int = 20) -> list[dict]:
    """Events matching ``scope``, newest first (max 100 rows)."""
    limit = max(1, min(int(limit), 100))
    conditions: list[str] = []
    params: list = []
    if scope.get("human_id") is not None:
        conditions.append("e.human_id = %s")
        params.append(scope["human_id"])
    if scope.get("action") is not None:
        conditions.append("e.action = %s")
        params.append(scope["action"])
    if scope.get("camera_id") is not None:
        conditions.append("e.camera_id = %s")
        params.append(scope["camera_id"])
    if scope.get("shelf_id") is not None:
        conditions.append("COALESCE(e.shelf_id, d.shelf_id) = %s")
        params.append(scope["shelf_id"])
    if scope.get("levels") is not None:
        conditions.append("COALESCE(e.levels, d.levels) = %s")
        params.append(scope["levels"])
    if scope.get("time_from") is not None:
        conditions.append("e.started_at >= %s")
        params.append(scope["time_from"])
    if scope.get("time_to") is not None:
        conditions.append("e.started_at < %s")
        params.append(scope["time_to"])
    if scope.get("recording_id") is not None:
        conditions.append("e.recording_id = %s")
        params.append(scope["recording_id"])
    where = (" WHERE " + " AND ".join(conditions)) if conditions else ""
    with conn.cursor() as cur:
        cur.execute(
            f"SELECT {_EVENT_COLUMNS} {_EVENT_FROM}{where} "
            "ORDER BY e.id DESC LIMIT %s",
            (*params, limit),
        )
        return [_event_item(row) for row in cur.fetchall()]


def event_detail(conn, event_id: int) -> dict | None:
    """One event with its recording row, up to 5 frames and person availability."""
    with conn.cursor() as cur:
        cur.execute(
            f"SELECT {_EVENT_COLUMNS} {_EVENT_FROM} WHERE e.id = %s",
            (event_id,),
        )
        row = cur.fetchone()
        if row is None:
            return None
        event = _event_item(row)
        cur.execute(
            "SELECT id, started_at, ended_at, file_path, annotated_file_path "
            "FROM recordings WHERE id = %s",
            (event["recording_id"],),
        )
        rec = cur.fetchone()
        recording = (
            {
                "id": rec[0],
                "started_at": _fmt(rec[1]),
                "ended_at": _fmt(rec[2]),
                "media_available": availability(rec[3]),
                "annotated_media_available": availability(rec[4]),
            }
            if rec is not None
            else None
        )
        cur.execute(
            "SELECT id, shelf_id, levels, image_path, annotated_image_path, captured_at "
            "FROM action_details "
            "WHERE event_id = %s ORDER BY id ASC LIMIT 5",
            (event_id,),
        )
        frames = [
            {
                "id": frow[0],
                "shelf_id": frow[1] if frow[1] is not None else event["shelf_id"],
                "levels": frow[2] if frow[2] is not None else event["levels"],
                "frame_index": index,
                "captured_at": _fmt(frow[5] or parse_captured_at(frow[3])),
                "image_available": availability(frow[3]),
                "annotated_image_available": availability(frow[4]),
            }
            for index, frow in enumerate(cur.fetchall(), start=1)
        ]
        person = None
        if event["human_id"] is not None:
            cur.execute(
                "SELECT cover_path FROM person_profiles WHERE human_id = %s",
                (event["human_id"],),
            )
            prow = cur.fetchone()
            person = {
                "human_id": event["human_id"],
                "cover_available": availability(prow[0] if prow else None),
            }
    return {
        "event": event,
        "recording": recording,
        "action_details": frames,
        "person": person,
    }


def _trace_event_summary(event) -> dict:
    return {
        "event_id": event.event_id,
        "action": event.action,
        "started_at": _fmt(event.started_at),
        "camera_id": event.camera_id,
        "shelf_id": event.shelf_id,
        "levels": event.levels,
        "recording_id": event.recording_id,
        "frame_available": event.thumbnail_action_detail_id is not None,
    }


def parcel_lost_search(conn, parcel_no: str, as_of: datetime | None = None) -> dict:
    """Lost-parcel summary for the model: anchor, window, per-person event times.

    Never includes storage paths or media URLs; the chat route rebuilds the
    structured attachment from the same domain function and derives URLs.
    Registration errors come back as ``{"error": code, "message": …}`` so
    the model can relay them instead of citing the parcel.
    """
    try:
        trace = lost_trace(conn, parcel_no, as_of or datetime.now(timezone.utc))
    except ApiError as exc:
        return {"error": exc.code, "message": exc.message}
    anchor = dict(trace.anchor)
    anchor["inbound_at"] = _fmt(anchor["inbound_at"])
    return {
        "parcel_no": trace.parcel_no,
        "conclusion": trace.conclusion,
        "anchor": anchor,
        "window": {
            "window_start": _fmt(trace.window_start),
            "window_end": _fmt(trace.window_end),
            "window_source": trace.window_source,
            "anchor_outbound_at": _fmt(trace.anchor_outbound_at),
        },
        "persons": [
            {
                "human_id": person.human_id,
                "event_count": len(person.events),
                "first_interacted_at": _fmt(person.events[0].started_at),
                "last_interacted_at": _fmt(person.events[-1].started_at),
                "events": [_trace_event_summary(event) for event in person.events],
            }
            for person in trace.persons
        ],
        "unknown_events": (
            [_trace_event_summary(event) for event in trace.unknown.events]
            if trace.unknown is not None
            else []
        ),
        "note": trace.note,
    }


def get_person(conn, human_id: str) -> dict | None:
    """Person profile (never the feature vector) plus latest-event triple."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT p.id, p.human_id, p.first_seen_at, p.cover_path, "
            "x.id, x.action, x.started_at "
            "FROM person_profiles p LEFT JOIN LATERAL ("
            "SELECT id, action, started_at FROM events "
            "WHERE human_id = p.human_id ORDER BY id DESC LIMIT 1"
            ") x ON TRUE WHERE p.human_id = %s",
            (human_id,),
        )
        row = cur.fetchone()
    if row is None:
        return None
    recent = None
    if row[4] is not None:
        recent = {
            "event_id": row[4],
            "action": row[5],
            "started_at": _fmt(row[6]),
        }
    return {
        "id": row[0],
        "human_id": row[1],
        "first_seen_at": _fmt(row[2]),
        "cover_available": availability(row[3]),
        "recent_event": recent,
    }


def build_citation(conn, event_id: int, action_detail_id: int | None) -> dict | None:
    """Canonical citation rebuilt from core-table rows, or None if ids don't resolve.

    With ``action_detail_id`` the frame-level fields come from that exact
    ``action_details`` row (which must belong to the event); without it the
    event-level fields come from the event and its first action detail.
    """
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id, human_id, action, started_at, recording_id, shelf_id, levels "
            "FROM events WHERE id = %s",
            (event_id,),
        )
        ev = cur.fetchone()
        if ev is None:
            return None
        shelf_id = ev[5]
        levels = ev[6]
        frame_index = None
        captured_at = None
        if action_detail_id is not None:
            cur.execute(
                "SELECT id, shelf_id, levels, image_path, captured_at FROM action_details "
                "WHERE id = %s AND event_id = %s",
                (action_detail_id, event_id),
            )
            det = cur.fetchone()
            if det is None:
                return None
            if det[1] is not None:
                shelf_id = det[1]
            if det[2] is not None:
                levels = det[2]
            captured_at = _fmt(det[4] or parse_captured_at(det[3]))
            cur.execute(
                "SELECT COUNT(*) FROM action_details "
                "WHERE event_id = %s AND id < %s",
                (event_id, action_detail_id),
            )
            frame_index = cur.fetchone()[0] + 1
        else:
            if shelf_id is None or levels is None:
                cur.execute(
                    "SELECT shelf_id, levels FROM action_details "
                    "WHERE event_id = %s ORDER BY id LIMIT 1",
                    (event_id,),
                )
                det = cur.fetchone()
                if det is not None:
                    if shelf_id is None:
                        shelf_id = det[0]
                    if levels is None:
                        levels = det[1]
    return {
        "event_id": ev[0],
        "recording_id": ev[4],
        "action_detail_id": action_detail_id,
        "human_id": ev[1],
        "action": ev[2],
        "started_at": _fmt(ev[3]),
        "shelf_id": shelf_id,
        "levels": levels,
        "frame_index": frame_index,
        "captured_at": captured_at,
    }

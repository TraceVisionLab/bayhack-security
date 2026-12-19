from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from ..core.admission import admit
from ..domain.derive import (
    availability,
    cover_url,
    duration_ms,
    frame_media_url,
    offset_seconds,
    parse_captured_at,
    recording_media_url,
)
from ..core.errors import ApiError
from ..domain.validation import (
    extract_query_params,
    format_timestamp,
    parse_action_filter,
    MAX_SHELF_ID,
    parse_ascii_int,
    parse_levels_filter,
    parse_optional_id_text,
    parse_pagination,
    parse_positive_id,
    parse_time_window,
    validate_id_text,
)

router = APIRouter(
    prefix="/api/v1", tags=["frontend-read"], dependencies=[Depends(admit)]
)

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
_PERSON_COLUMNS = (
    "p.id, p.human_id, p.first_seen_at, p.cover_path, "
    "x.id, x.action, x.started_at, "
    "(SELECT COUNT(*) FROM events WHERE human_id = p.human_id)"
)
_PERSON_FROM = (
    "FROM person_profiles p LEFT JOIN LATERAL ("
    "SELECT id, action, started_at FROM events "
    "WHERE human_id = p.human_id ORDER BY id DESC LIMIT 1"
    ") x ON TRUE"
)


def _dependency_error() -> ApiError:
    return ApiError(503, "dependency_unavailable", "database unavailable")


def _not_found(field: str) -> ApiError:
    return ApiError(
        404,
        "not_found",
        f"{field} not found",
        details=[{"field": field, "reason": "not_found"}],
    )


def _pool(request: Request):
    pool = request.app.state.pool
    if pool is None:
        raise _dependency_error()
    return pool


def _fmt(value: datetime | None) -> str | None:
    return format_timestamp(value) if value is not None else None


def _event_item(row) -> dict:
    (
        event_id,
        human_id,
        action,
        camera_id,
        started_at,
        ended_at,
        recording_id,
        shelf_id,
        levels,
        review_reasons,
    ) = row
    return {
        "id": event_id,
        "human_id": human_id,
        "action": action,
        "camera_id": camera_id,
        "started_at": _fmt(started_at),
        "ended_at": _fmt(ended_at),
        "recording_id": recording_id,
        "shelf_id": shelf_id,
        "levels": levels,
        "review_reasons": list(review_reasons or []),
        "duration_ms": duration_ms(started_at, ended_at),
    }


def _person_item(row) -> dict:
    (
        profile_id,
        human_id,
        first_seen_at,
        cover_path,
        latest_event_id,
        latest_action,
        latest_started_at,
        event_count,
    ) = row
    return {
        "id": profile_id,
        "human_id": human_id,
        "first_seen_at": _fmt(first_seen_at),
        "cover_available": availability(cover_path),
        "cover_url": cover_url(human_id, cover_path),
        "latest_event_id": latest_event_id,
        "latest_action": latest_action,
        "latest_started_at": _fmt(latest_started_at),
        "event_count": event_count,
    }


def _fetch_event_rows(pool, conditions: list[str], params: list, limit: int):
    where = (" WHERE " + " AND ".join(conditions)) if conditions else ""
    sql = (
        f"SELECT {_EVENT_COLUMNS} {_EVENT_FROM}{where} "
        "ORDER BY e.id DESC LIMIT %s"
    )
    with pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, [*params, limit])
            return cur.fetchall()


def _page(rows, limit: int, builder) -> dict:
    has_next = len(rows) > limit
    page = rows[:limit] if has_next else rows
    return {
        "items": [builder(r) for r in page],
        "next_cursor": str(page[-1][0]) if has_next and page else None,
    }


@router.get("/events")
async def list_events(request: Request) -> JSONResponse:
    pool = _pool(request)
    query = extract_query_params(
        request.query_params,
        {
            "human_id",
            "action",
            "camera_id",
            "shelf_id",
            "levels",
            "time_from",
            "time_to",
            "recording_id",
            "cursor",
            "limit",
        },
    )
    cursor, limit = parse_pagination(query)
    conditions: list[str] = []
    params: list = []
    human_id = parse_optional_id_text(query, "human_id")
    if human_id is not None:
        conditions.append("e.human_id = %s")
        params.append(human_id)
    action = parse_action_filter(query)
    if action is not None:
        conditions.append("e.action = %s")
        params.append(action)
    camera_id = parse_optional_id_text(query, "camera_id")
    if camera_id is not None:
        conditions.append("e.camera_id = %s")
        params.append(camera_id)
    shelf_id = (
        parse_ascii_int(query["shelf_id"], "shelf_id", minimum=1, maximum=MAX_SHELF_ID)
        if "shelf_id" in query else None
    )
    levels = parse_levels_filter(query)
    if shelf_id is not None:
        conditions.append("COALESCE(e.shelf_id, d.shelf_id) = %s")
        params.append(shelf_id)
    if levels is not None:
        conditions.append("COALESCE(e.levels, d.levels) = %s")
        params.append(levels)
    time_from, time_to = parse_time_window(query)
    if time_from is not None:
        conditions.append("e.started_at >= %s")
        params.append(time_from)
    if time_to is not None:
        conditions.append("e.started_at < %s")
        params.append(time_to)
    if "recording_id" in query:
        conditions.append("e.recording_id = %s")
        params.append(parse_positive_id(query["recording_id"], "recording_id"))
    if cursor is not None:
        conditions.append("e.id < %s")
        params.append(cursor)
    rows = _fetch_event_rows(pool, conditions, params, limit + 1)
    return JSONResponse(_page(rows, limit, _event_item))


def _video_analysis(cur, event_id: int) -> dict | None:
    cur.execute(
        "SELECT status,description,interaction_review,error_code,finished_at "
        "FROM video_analyses WHERE event_id=%s", (event_id,),
    )
    row = cur.fetchone()
    if not row:
        return None
    status, description, review, error, finished_at = row
    if review is not None:
        review = {
            "verdict": review["verdict"],
            "checks": {
                key: {field: review["checks"][key][field] for field in ("verdict", "reason")}
                for key in ("action", "time_window", "shelf_id", "levels")
            },
            "observed": {key: review["observed"][key] for key in
                         ("contact", "shelf_id", "levels", "start_ms", "end_ms")},
            "evidence": [
                {key: part[key] for key in ("start_ms", "end_ms", "note", "frame_indices")}
                for part in review["evidence"]
            ],
        }
    return {
        "status": status, "description": description, "interaction_review": review,
        "error_code": error, "finished_at": _fmt(finished_at),
    }


@router.get("/events/{event_id}")
async def get_event_detail(request: Request, event_id: str) -> JSONResponse:
    pool = _pool(request)
    parsed_id = parse_positive_id(event_id, "event_id")
    with pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"SELECT {_EVENT_COLUMNS} {_EVENT_FROM} WHERE e.id = %s",
                (parsed_id,),
            )
            event_row = cur.fetchone()
            if event_row is None:
                raise _not_found("event_id")
            event = _event_item(event_row)
            recording_id = event_row[6]
            event_started_at = event_row[4]
            cur.execute(
                "SELECT id, started_at, ended_at, human_id, action, file_path, "
                "annotated_file_path FROM recordings WHERE id = %s",
                (recording_id,),
            )
            rec_row = cur.fetchone()
            if rec_row is None:
                raise _not_found("recording_id")
            (
                rec_id,
                rec_started_at,
                rec_ended_at,
                rec_human_id,
                rec_action,
                rec_file_path,
                rec_annotated_path,
            ) = rec_row
            recording = {
                "id": rec_id,
                "started_at": _fmt(rec_started_at),
                "ended_at": _fmt(rec_ended_at),
                "human_id": rec_human_id,
                "action": rec_action,
                "duration_ms": duration_ms(rec_started_at, rec_ended_at),
                "media_available": availability(rec_file_path),
                "media_url": recording_media_url(rec_id, rec_file_path),
                "annotated_media_available": availability(rec_annotated_path),
                "annotated_media_url": recording_media_url(
                    rec_id, rec_annotated_path, variant="annotated"
                ),
                "offset_seconds": offset_seconds(event_started_at, rec_started_at),
            }
            cur.execute(
                "SELECT id, event_id, shelf_id, levels, image_path, "
                "annotated_image_path, captured_at "
                "FROM action_details WHERE event_id = %s ORDER BY id ASC",
                (parsed_id,),
            )
            frames = []
            for index, frow in enumerate(cur.fetchall(), start=1):
                fid, fevent_id, fshelf, flevels, fimage, fann_image, fstored_at = frow
                captured_at = fstored_at or parse_captured_at(fimage)
                frames.append(
                    {
                        "id": fid,
                        "event_id": fevent_id,
                        "frame_index": index,
                        "shelf_id": fshelf,
                        "levels": flevels,
                        "captured_at": _fmt(captured_at),
                        "frame_offset_seconds": offset_seconds(
                            captured_at, rec_started_at
                        ),
                        "image_available": availability(fimage),
                        "image_url": frame_media_url(fevent_id, fid, fimage),
                        "annotated_image_available": availability(fann_image),
                        "annotated_image_url": frame_media_url(
                            fevent_id, fid, fann_image, variant="annotated"
                        ),
                    }
                )
            human_id = event_row[1]
            person = None
            if human_id is not None:
                cur.execute(
                    "SELECT cover_path FROM person_profiles WHERE human_id = %s",
                    (human_id,),
                )
                prow = cur.fetchone()
                cpath = prow[0] if prow is not None else None
                person = {
                    "human_id": human_id,
                    "cover_available": availability(cpath),
                    "cover_url": cover_url(human_id, cpath),
                }
            analysis = _video_analysis(cur, parsed_id)
    return JSONResponse({
        "event": event, "recording": recording, "frames": frames, "person": person,
        "video_analysis": analysis,
    })


@router.get("/person-profiles")
async def list_person_profiles(request: Request) -> JSONResponse:
    pool = _pool(request)
    query = extract_query_params(
        request.query_params, {"cursor", "limit", "human_id"}
    )
    cursor, limit = parse_pagination(query)
    conditions: list[str] = []
    params: list = []
    human_id = parse_optional_id_text(query, "human_id")
    if human_id is not None:
        conditions.append("p.human_id = %s")
        params.append(human_id)
    if cursor is not None:
        conditions.append("p.id < %s")
        params.append(cursor)
    where = (" WHERE " + " AND ".join(conditions)) if conditions else ""
    sql = (
        f"SELECT {_PERSON_COLUMNS} {_PERSON_FROM}{where} "
        "ORDER BY p.id DESC LIMIT %s"
    )
    with pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, [*params, limit + 1])
            rows = cur.fetchall()
    return JSONResponse(_page(rows, limit, _person_item))


@router.get("/person-profiles/")
async def get_person_profile_empty(request: Request) -> JSONResponse:
    validate_id_text("", "human_id")
    raise _not_found("human_id")  # unreachable; validate always raises


@router.get("/person-profiles/{human_id:path}")
async def get_person_profile(request: Request, human_id: str) -> JSONResponse:
    pool = _pool(request)
    validate_id_text(human_id, "human_id")
    with pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"SELECT {_PERSON_COLUMNS} {_PERSON_FROM} WHERE p.human_id = %s",
                (human_id,),
            )
            row = cur.fetchone()
            if row is None:
                raise _not_found("human_id")
            item = _person_item(row)
    recent_rows = _fetch_event_rows(pool, ["e.human_id = %s"], [human_id], 10)
    item["recent_events"] = [_event_item(r) for r in recent_rows]
    return JSONResponse(item)


@router.get("/home/summary")
async def get_home_summary(request: Request) -> JSONResponse:
    pool = _pool(request)
    query = extract_query_params(request.query_params, {"time_from", "time_to"})
    time_from, time_to = parse_time_window(query, require_both=True)
    now = datetime.now(timezone.utc)
    if time_from is None:
        time_from = now.replace(hour=0, minute=0, second=0, microsecond=0)
        time_to = time_from + timedelta(days=1)
    with pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT action, COUNT(*) FROM events "
                "WHERE started_at >= %s AND started_at < %s GROUP BY action",
                (time_from, time_to),
            )
            counts = {row[0]: row[1] for row in cur.fetchall()}
            cur.execute("SELECT MAX(started_at) FROM events")
            latest_event_at = cur.fetchone()[0]
    recent_rows = _fetch_event_rows(pool, [], [], 10)
    in_count = counts.get("in", 0)
    out_count = counts.get("out", 0)
    interaction_count = counts.get("interaction", 0)
    return JSONResponse(
        {
            "window": {
                "time_from": _fmt(time_from),
                "time_to": _fmt(time_to),
            },
            "in_count": in_count,
            "out_count": out_count,
            "interaction_count": interaction_count,
            "total_count": in_count + out_count + interaction_count,
            "latest_event_at": _fmt(latest_event_at),
            "recent_events": [_event_item(r) for r in recent_rows],
            "generated_at": format_timestamp(now),
        }
    )

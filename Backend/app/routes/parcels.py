from __future__ import annotations

import json
from datetime import datetime, timezone
from urllib.parse import quote

import psycopg
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from ..core.admission import admit
from ..core.errors import ApiError
from ..domain.validation import (
    forbid_unknown_fields,
    format_timestamp,
    parse_timestamp,
    require_fields,
    require_object,
    validate_id_text,
)

router = APIRouter(prefix="/api/v1", tags=["parcels"], dependencies=[Depends(admit)])

_RECORD_TYPES = ("inbound", "outbound")
_LOST_SEARCH_NOTE = "候选人仅表示在锚点货架/层数与时间窗内有过交互的已知人物，不证明其取走目标包裹。"


def _too_large(field: str) -> ApiError:
    return ApiError(
        413,
        "payload_too_large",
        f"{field} exceeds the size limit",
        details=[{"field": field, "reason": "too_large"}],
    )


def _validation(message: str, field: str, reason: str) -> ApiError:
    return ApiError(
        422,
        "validation_error",
        message,
        details=[{"field": field, "reason": reason}],
    )


def _dependency_error() -> ApiError:
    return ApiError(503, "dependency_unavailable", "database is unavailable")


def _parcel_not_registered(parcel_no: str) -> ApiError:
    return ApiError(
        404,
        "parcel_not_registered",
        f"parcel is not registered: {parcel_no}",
        details=[{"field": "parcel_no", "reason": "not_registered"}],
    )


def _invalid_window(message: str) -> ApiError:
    return ApiError(
        422,
        "invalid_window",
        message,
        details=[{"field": "window", "reason": "invalid_window"}],
    )


async def _read_json_object(request: Request) -> dict:
    settings = request.app.state.settings
    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            if int(content_length) > settings.max_json_bytes:
                raise _too_large("body")
        except ValueError:
            pass
    body = await request.body()
    if len(body) > settings.max_json_bytes:
        raise _too_large("body")
    try:
        parsed = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise _validation("body must be valid JSON", "body", "invalid_json") from None
    return require_object(parsed, "body")


def _validate_levels(value: object, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not (1 <= value <= 20):
        raise _validation(f"{field} must be an integer between 1 and 20", field, "out_of_range")
    return value


def _derived_state(cur, parcel_id: int) -> dict:
    cur.execute(
        "SELECT record_type, shelf_id, levels FROM parcel_records "
        "WHERE parcel_id = %s ORDER BY occurred_at DESC, id DESC LIMIT 1",
        (parcel_id,),
    )
    latest = cur.fetchone()
    cur.execute(
        "SELECT pickup_code FROM parcel_records "
        "WHERE parcel_id = %s AND record_type = 'inbound' "
        "ORDER BY occurred_at DESC, id DESC LIMIT 1",
        (parcel_id,),
    )
    inbound_row = cur.fetchone()
    pickup_code = inbound_row[0] if inbound_row is not None else None
    if latest is None:
        return {
            "status": "pending",
            "current_shelf_id": None,
            "current_levels": None,
            "current_pickup_code": pickup_code,
        }
    if latest[0] == "inbound":
        return {
            "status": "in_stock",
            "current_shelf_id": latest[1],
            "current_levels": latest[2],
            "current_pickup_code": pickup_code,
        }
    return {
        "status": "outbound",
        "current_shelf_id": None,
        "current_levels": None,
        "current_pickup_code": pickup_code,
    }


def _record_content(row, derived: dict) -> dict:
    return {
        "record_id": row[0],
        "client_record_id": row[1],
        "record_type": row[2],
        "pickup_code": row[3],
        "shelf_id": row[4],
        "levels": row[5],
        "occurred_at": format_timestamp(row[6]),
        "status": derived["status"],
        "current_shelf_id": derived["current_shelf_id"],
        "current_levels": derived["current_levels"],
        "current_pickup_code": derived["current_pickup_code"],
    }


@router.post("/parcels/scan-records")
async def scan_parcel_record(request: Request) -> JSONResponse:
    pool = request.app.state.pool
    if pool is None:
        raise _dependency_error()
    payload = await _read_json_object(request)
    forbid_unknown_fields(
        payload,
        {"client_record_id", "parcel_no", "record_type", "pickup_code", "shelf_id", "levels", "occurred_at"},
        "",
    )
    require_fields(payload, ["client_record_id", "parcel_no", "record_type", "occurred_at"], "")
    client_record_id = validate_id_text(payload["client_record_id"], "client_record_id")
    parcel_no = validate_id_text(payload["parcel_no"], "parcel_no")
    record_type = payload["record_type"]
    if record_type not in _RECORD_TYPES:
        raise _validation("record_type must be inbound or outbound", "record_type", "invalid_record_type")
    occurred_at = parse_timestamp(payload["occurred_at"], "occurred_at")

    if record_type == "inbound":
        require_fields(payload, ["pickup_code", "shelf_id", "levels"], "")
        if payload["pickup_code"] is None or payload["shelf_id"] is None or payload["levels"] is None:
            raise _validation("inbound requires pickup_code, shelf_id and levels", "pickup_code", "required")
        pickup_code = validate_id_text(payload["pickup_code"], "pickup_code")
        shelf_id = validate_id_text(payload["shelf_id"], "shelf_id")
        levels = _validate_levels(payload["levels"], "levels")
    else:
        for field in ("pickup_code", "shelf_id", "levels"):
            if payload.get(field) is not None:
                raise _validation(f"outbound must not carry {field}", field, "unexpected_field")
        pickup_code = None
        shelf_id = None
        levels = None

    scan_payload = (parcel_no, record_type, pickup_code, shelf_id, levels, occurred_at)

    for attempt in range(2):
        try:
            result_status = 201
            result_content: dict | None = None
            with pool.connection() as conn:
                with conn.transaction():
                    with conn.cursor() as cur:
                        cur.execute(
                            "SELECT r.id, r.client_record_id, r.record_type, r.pickup_code, "
                            "r.shelf_id, r.levels, r.occurred_at, r.parcel_id, p.parcel_no "
                            "FROM parcel_records r JOIN parcels p ON p.id = r.parcel_id "
                            "WHERE r.client_record_id = %s",
                            (client_record_id,),
                        )
                        existing = cur.fetchone()
                        if existing is not None:
                            existing_payload = (
                                existing[8],
                                existing[2],
                                existing[3],
                                existing[4],
                                existing[5],
                                existing[6],
                            )
                            if existing_payload != scan_payload:
                                raise ApiError(
                                    409,
                                    "parcel_record_conflict",
                                    f"client_record_id already exists with different payload: {client_record_id}",
                                    details=[{"field": "client_record_id", "reason": "conflict"}],
                                )
                            derived = _derived_state(cur, existing[7])
                            content = _record_content(existing[:7], derived)
                            content["parcel_id"] = existing[7]
                            content["parcel_no"] = existing[8]
                            result_status = 200
                            result_content = content
                        else:
                            cur.execute(
                                "SELECT id FROM parcels WHERE parcel_no = %s",
                                (parcel_no,),
                            )
                            parcel_row = cur.fetchone()
                            if parcel_row is None:
                                if record_type == "outbound":
                                    raise _parcel_not_registered(parcel_no)
                                cur.execute(
                                    "INSERT INTO parcels (parcel_no) VALUES (%s) RETURNING id",
                                    (parcel_no,),
                                )
                                parcel_id = cur.fetchone()[0]
                            else:
                                parcel_id = parcel_row[0]
                            cur.execute(
                                "INSERT INTO parcel_records "
                                "(parcel_id, client_record_id, record_type, pickup_code, shelf_id, levels, occurred_at) "
                                "VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id",
                                (parcel_id, client_record_id, record_type, pickup_code, shelf_id, levels, occurred_at),
                            )
                            record_id = cur.fetchone()[0]
                            derived = _derived_state(cur, parcel_id)
                            result_content = {
                                "parcel_id": parcel_id,
                                "parcel_no": parcel_no,
                                "record_id": record_id,
                                "client_record_id": client_record_id,
                                "record_type": record_type,
                                "pickup_code": pickup_code,
                                "shelf_id": shelf_id,
                                "levels": levels,
                                "occurred_at": format_timestamp(occurred_at),
                                "status": derived["status"],
                                "current_shelf_id": derived["current_shelf_id"],
                                "current_levels": derived["current_levels"],
                                "current_pickup_code": derived["current_pickup_code"],
                            }
            return JSONResponse(status_code=result_status, content=result_content)
        except ApiError:
            raise
        except psycopg.errors.UniqueViolation:
            if attempt == 1:
                raise ApiError(
                    409,
                    "parcel_record_conflict",
                    f"client_record_id already exists: {client_record_id}",
                    details=[{"field": "client_record_id", "reason": "conflict"}],
                ) from None
            continue
        except psycopg.Error:
            raise _dependency_error() from None
    raise _dependency_error()


@router.get("/parcels/{parcel_no}")
async def get_parcel(parcel_no: str, request: Request) -> JSONResponse:
    pool = request.app.state.pool
    if pool is None:
        raise _dependency_error()
    parcel_no = validate_id_text(parcel_no, "parcel_no")
    try:
        with pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, parcel_no, created_at FROM parcels WHERE parcel_no = %s",
                    (parcel_no,),
                )
                parcel = cur.fetchone()
                if parcel is None:
                    raise _parcel_not_registered(parcel_no)
                parcel_id = parcel[0]
                derived = _derived_state(cur, parcel_id)
                cur.execute(
                    "SELECT id, client_record_id, record_type, pickup_code, shelf_id, levels, occurred_at, created_at "
                    "FROM parcel_records WHERE parcel_id = %s ORDER BY occurred_at ASC, id ASC",
                    (parcel_id,),
                )
                records = [
                    {
                        "record_id": row[0],
                        "client_record_id": row[1],
                        "record_type": row[2],
                        "pickup_code": row[3],
                        "shelf_id": row[4],
                        "levels": row[5],
                        "occurred_at": format_timestamp(row[6]),
                        "created_at": format_timestamp(row[7]),
                    }
                    for row in cur.fetchall()
                ]
    except ApiError:
        raise
    except psycopg.Error:
        raise _dependency_error() from None

    return JSONResponse(
        content={
            "parcel_id": parcel_id,
            "parcel_no": parcel[1],
            "status": derived["status"],
            "pickup_code": derived["current_pickup_code"],
            "current_shelf_id": derived["current_shelf_id"],
            "current_levels": derived["current_levels"],
            "created_at": format_timestamp(parcel[2]),
            "records": records,
        }
    )


@router.post("/parcels/lost-search")
async def lost_search_parcel(request: Request) -> JSONResponse:
    pool = request.app.state.pool
    if pool is None:
        raise _dependency_error()
    payload = await _read_json_object(request)
    forbid_unknown_fields(
        payload,
        {"parcel_no", "as_of", "window_start", "window_end", "include_unknown_events"},
        "",
    )
    require_fields(payload, ["parcel_no"], "")
    parcel_no = validate_id_text(payload["parcel_no"], "parcel_no")

    as_of_raw = payload.get("as_of")
    as_of = parse_timestamp(as_of_raw, "as_of") if as_of_raw is not None else datetime.now(timezone.utc)

    include_unknown = payload.get("include_unknown_events", True)
    if include_unknown is None:
        include_unknown = True
    elif not isinstance(include_unknown, bool):
        raise _validation("include_unknown_events must be a boolean", "include_unknown_events", "invalid_type")

    window_start_raw = payload.get("window_start")
    window_end_raw = payload.get("window_end")
    manual_start: datetime | None = None
    manual_end: datetime | None = None
    if (window_start_raw is None) != (window_end_raw is None):
        raise _invalid_window("window_start and window_end must be provided together")
    if window_start_raw is not None:
        manual_start = parse_timestamp(window_start_raw, "window_start")
        manual_end = parse_timestamp(window_end_raw, "window_end")
        if manual_start >= manual_end or manual_end > as_of:
            raise _invalid_window("window_start must be before window_end and window_end must not be after as_of")

    try:
        with pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT id FROM parcels WHERE parcel_no = %s", (parcel_no,))
                parcel_row = cur.fetchone()
                if parcel_row is None:
                    raise _parcel_not_registered(parcel_no)
                parcel_id = parcel_row[0]

                cur.execute(
                    "SELECT id, pickup_code, shelf_id, levels, occurred_at FROM parcel_records "
                    "WHERE parcel_id = %s AND record_type = 'inbound' AND occurred_at <= %s "
                    "ORDER BY occurred_at DESC, id DESC LIMIT 1",
                    (parcel_id, as_of),
                )
                anchor = cur.fetchone()
                if anchor is None:
                    raise ApiError(
                        422,
                        "parcel_never_inbound",
                        f"parcel has no inbound record: {parcel_no}",
                        details=[{"field": "parcel_no", "reason": "never_inbound"}],
                    )
                anchor_record_id, anchor_pickup, anchor_shelf, anchor_levels, anchor_at = anchor

                if manual_start is not None and manual_end is not None:
                    window_start, window_end, window_source = manual_start, manual_end, "manual"
                else:
                    window_start, window_end, window_source = anchor_at, as_of, "derived"

                generated_at = datetime.now(timezone.utc)
                anchor_content = {
                    "record_id": anchor_record_id,
                    "shelf_id": anchor_shelf,
                    "levels": anchor_levels,
                    "pickup_code": anchor_pickup,
                    "inbound_at": format_timestamp(anchor_at),
                }

                if anchor_shelf is None or anchor_levels is None:
                    cur.execute(
                        "SELECT COUNT(DISTINCT recording_id) FROM events "
                        "WHERE action = 'interaction' AND started_at >= %s AND started_at < %s",
                        (window_start, window_end),
                    )
                    published = cur.fetchone()[0]
                    return JSONResponse(
                        content={
                            "parcel_id": parcel_id,
                            "parcel_no": parcel_no,
                            "conclusion": "location_incomplete",
                            "anchor": anchor_content,
                            "window": {
                                "window_start": format_timestamp(window_start),
                                "window_end": format_timestamp(window_end),
                                "window_source": window_source,
                                "as_of": format_timestamp(as_of),
                            },
                            "anchor_outbound_at": None,
                            "coverage": {
                                "published_recording_count": published,
                                "uncovered_recording_count": 0,
                                "matched_event_count": 0,
                            },
                            "candidates": [],
                            "unknown_events": [],
                            "unknown_event_count": 0,
                            "unknown_level_events": [],
                            "unknown_level_event_count": 0,
                            "note": _LOST_SEARCH_NOTE,
                            "generated_at": format_timestamp(generated_at),
                        }
                    )

                cur.execute(
                    "SELECT occurred_at FROM parcel_records "
                    "WHERE parcel_id = %s AND record_type = 'outbound' AND occurred_at <= %s "
                    "AND (occurred_at, id) > (%s, %s) "
                    "ORDER BY occurred_at ASC, id ASC LIMIT 1",
                    (parcel_id, as_of, anchor_at, anchor_record_id),
                )
                outbound_row = cur.fetchone()
                anchor_outbound_at = None
                if outbound_row is not None and outbound_row[0] < window_end:
                    window_end = outbound_row[0]
                    anchor_outbound_at = format_timestamp(outbound_row[0])

                cur.execute(
                    "SELECT COUNT(DISTINCT recording_id) FROM events "
                    "WHERE action = 'interaction' AND started_at >= %s AND started_at < %s",
                    (window_start, window_end),
                )
                published = cur.fetchone()[0]
                _eff_shelf = (
                    "COALESCE(e.shelf_id, (SELECT d.shelf_id FROM action_details d "
                    "WHERE d.event_id = e.id ORDER BY d.id LIMIT 1))"
                )
                _eff_levels = (
                    "COALESCE(e.levels, (SELECT d.levels FROM action_details d "
                    "WHERE d.event_id = e.id ORDER BY d.id LIMIT 1))"
                )
                cur.execute(
                    "SELECT COUNT(DISTINCT e.recording_id) FROM events e "
                    "WHERE e.action = 'interaction' AND e.started_at IS NULL "
                    f"AND {_eff_shelf} = %s AND {_eff_levels} = %s",
                    (anchor_shelf, anchor_levels),
                )
                uncovered = cur.fetchone()[0]

                cur.execute(
                    "SELECT e.id, e.human_id, e.recording_id, e.camera_id, e.started_at, p.cover_path "
                    "FROM events e LEFT JOIN person_profiles p ON p.human_id = e.human_id "
                    "WHERE e.action = 'interaction' AND e.started_at >= %s AND e.started_at < %s "
                    f"AND {_eff_shelf} = %s AND {_eff_levels} = %s "
                    "ORDER BY e.started_at ASC, e.id ASC",
                    (window_start, window_end, anchor_shelf, anchor_levels),
                )
                matched_rows = cur.fetchall()
                cur.execute(
                    "SELECT e.id, e.human_id, e.recording_id, e.camera_id, e.started_at "
                    "FROM events e "
                    "WHERE e.action = 'interaction' AND e.started_at >= %s AND e.started_at < %s "
                    f"AND {_eff_shelf} = %s AND {_eff_levels} = -1 "
                    "ORDER BY e.started_at ASC, e.id ASC",
                    (window_start, window_end, anchor_shelf),
                )
                unknown_level_rows = cur.fetchall()
    except ApiError:
        raise
    except psycopg.Error:
        raise _dependency_error() from None

    groups: dict[str, dict] = {}
    unknown_internal: list[dict] = []
    for event_id, human_id, recording_id, camera_id, started_at, cover_path in matched_rows:
        if human_id is None:
            unknown_internal.append(
                {
                    "event_id": event_id,
                    "human_id": None,
                    "recording_id": recording_id,
                    "camera_id": camera_id,
                    "started_at": format_timestamp(started_at),
                }
            )
            continue
        group = groups.get(human_id)
        if group is None:
            group = {
                "human_id": human_id,
                "tier": "B",
                "event_ids": [],
                "event_count": 0,
                "first_interacted_at": format_timestamp(started_at),
                "last_interacted_at": format_timestamp(started_at),
                "cover_available": cover_path not in (None, ""),
                "cover_url": (
                    f"/api/v1/person-profiles/{quote(human_id, safe='')}/cover/media"
                    if cover_path not in (None, "")
                    else None
                ),
                "_last_dt": started_at,
            }
            groups[human_id] = group
        group["event_ids"].append(event_id)
        group["event_count"] += 1
        group["last_interacted_at"] = format_timestamp(started_at)
        group["_last_dt"] = started_at

    candidates = sorted(groups.values(), key=lambda c: c["human_id"])
    candidates.sort(key=lambda c: c["_last_dt"], reverse=True)
    for candidate in candidates:
        del candidate["_last_dt"]

    unknown_count = len(unknown_internal)
    unknown_level_events = [
        {
            "event_id": r[0],
            "human_id": r[1],
            "recording_id": r[2],
            "camera_id": r[3],
            "started_at": format_timestamp(r[4]),
        }
        for r in unknown_level_rows
    ]
    unknown_level_count = len(unknown_level_events)
    if candidates:
        conclusion = "candidates_found"
    elif unknown_count > 0:
        conclusion = "only_unknown_events"
    elif unknown_level_count > 0:
        conclusion = "only_unknown_level_events"
    else:
        conclusion = "no_candidates_in_coverage"

    return JSONResponse(
        content={
            "parcel_id": parcel_id,
            "parcel_no": parcel_no,
            "conclusion": conclusion,
            "anchor": anchor_content,
            "window": {
                "window_start": format_timestamp(window_start),
                "window_end": format_timestamp(window_end),
                "window_source": window_source,
                "as_of": format_timestamp(as_of),
            },
            "anchor_outbound_at": anchor_outbound_at,
            "coverage": {
                "published_recording_count": published,
                "uncovered_recording_count": uncovered,
                "matched_event_count": len(matched_rows),
            },
            "candidates": candidates,
            "unknown_events": unknown_internal if include_unknown else [],
            "unknown_event_count": unknown_count,
            "unknown_level_events": unknown_level_events,
            "unknown_level_event_count": unknown_level_count,
            "note": _LOST_SEARCH_NOTE,
            "generated_at": format_timestamp(generated_at),
        }
    )

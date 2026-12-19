from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response, StreamingResponse

from ..core.admission import admit
from ..domain.derive import content_type_for_key, parse_range
from ..domain.storage import resolve_media
from ..core.errors import ApiError
from ..domain.validation import parse_positive_id, validate_id_text

router = APIRouter(
    prefix="/api/v1", tags=["media-delivery"], dependencies=[Depends(admit)]
)

_CHUNK_SIZE = 64 * 1024


def _dependency_error() -> ApiError:
    return ApiError(503, "dependency_unavailable", "database unavailable")


def _not_found(field: str) -> ApiError:
    return ApiError(
        404,
        "not_found",
        f"{field} not found",
        details=[{"field": field, "reason": "not_found"}],
    )


def _media_missing(field: str) -> ApiError:
    return ApiError(
        404,
        "media_missing",
        f"{field} media is unavailable",
        details=[{"field": field, "reason": "media_missing"}],
    )


def _variant(request: Request) -> str:
    value = request.query_params.get("variant")
    if value is None or value == "original":
        return "original"
    if value == "annotated":
        return "annotated"
    raise ApiError(
        422,
        "validation_error",
        "variant must be original or annotated",
        details=[{"field": "variant", "reason": "invalid_variant"}],
    )


def _pool(request: Request):
    pool = request.app.state.pool
    if pool is None:
        raise _dependency_error()
    return pool


def _resolve_inside(request: Request, key: object, field: str) -> Path:
    candidate = resolve_media(request.app.state.settings.media_root, key)
    if candidate is None:
        raise _media_missing(field)
    return candidate


def _stream(path: Path, start: int, length: int):
    remaining = length
    with path.open("rb") as handle:
        handle.seek(start)
        while remaining > 0:
            chunk = handle.read(min(_CHUNK_SIZE, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk


def _serve_file(
    request: Request,
    path: Path,
    key: str,
    *,
    cache_control: str,
    allow_range: bool,
    field: str,
) -> Response:
    size = path.stat().st_size
    headers = {
        "Content-Type": content_type_for_key(key),
        "Cache-Control": cache_control,
        "Accept-Ranges": "bytes",
    }
    byte_range = None
    if allow_range:
        byte_range = parse_range(request.headers.get("range"), size)
    if request.method == "HEAD":
        if byte_range is not None:
            start, end = byte_range
            headers["Content-Range"] = f"bytes {start}-{end}/{size}"
            headers["Content-Length"] = str(end - start + 1)
            return Response(status_code=206, headers=headers)
        headers["Content-Length"] = str(size)
        return Response(status_code=200, headers=headers)
    if byte_range is not None:
        start, end = byte_range
        length = end - start + 1
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
        headers["Content-Length"] = str(length)
        return StreamingResponse(
            _stream(path, start, length), status_code=206, headers=headers
        )
    headers["Content-Length"] = str(size)
    return StreamingResponse(
        _stream(path, 0, size), status_code=200, headers=headers
    )


@router.api_route("/recordings/{recording_id}/media", methods=["GET", "HEAD"])
async def get_recording_media(request: Request, recording_id: str) -> Response:
    pool = _pool(request)
    parsed_id = parse_positive_id(recording_id, "recording_id")
    variant = _variant(request)
    with pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT file_path, annotated_file_path FROM recordings WHERE id = %s",
                (parsed_id,),
            )
            row = cur.fetchone()
    if row is None:
        raise _not_found("recording_id")
    key = row[1] if variant == "annotated" else row[0]
    path = _resolve_inside(request, key, "recording_id")
    return _serve_file(
        request,
        path,
        key,
        cache_control="private, max-age=0",
        allow_range=True,
        field="recording_id",
    )


@router.api_route("/events/{event_id}/action-details/{action_detail_id}/media", methods=["GET", "HEAD"])
async def get_frame_media(
    request: Request, event_id: str, action_detail_id: str
) -> Response:
    pool = _pool(request)
    parsed_event = parse_positive_id(event_id, "event_id")
    parsed_detail = parse_positive_id(action_detail_id, "action_detail_id")
    variant = _variant(request)
    with pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT image_path, annotated_image_path FROM action_details "
                "WHERE id = %s AND event_id = %s",
                (parsed_detail, parsed_event),
            )
            row = cur.fetchone()
    if row is None:
        raise _not_found("action_detail_id")
    key = row[1] if variant == "annotated" else row[0]
    path = _resolve_inside(request, key, "action_detail_id")
    return _serve_file(
        request,
        path,
        key,
        cache_control="private, max-age=300",
        allow_range=False,
        field="action_detail_id",
    )


@router.api_route("/person-profiles/{human_id:path}/cover/media", methods=["GET", "HEAD"])
async def get_cover_media(request: Request, human_id: str) -> Response:
    pool = _pool(request)
    validate_id_text(human_id, "human_id")
    with pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT cover_path FROM person_profiles WHERE human_id = %s",
                (human_id,),
            )
            row = cur.fetchone()
    if row is None:
        raise _not_found("human_id")
    key = row[0]
    path = _resolve_inside(request, key, "human_id")
    return _serve_file(
        request,
        path,
        key,
        cache_control="private, max-age=300",
        allow_range=False,
        field="human_id",
    )

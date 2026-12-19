from __future__ import annotations

import json
from urllib.parse import quote

import psycopg
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from starlette.datastructures import UploadFile

from ..core.admission import admit
from ..core.errors import ApiError
from ..domain.media import validate_image, validate_safe_basename
from ..domain.storage import cleanup_paths, finalize_files, new_staging_dir, remove_staging, write_staged
from ..domain.validation import (
    feature_to_pgvector,
    forbid_unknown_fields,
    format_timestamp,
    parse_timestamp,
    require_fields,
    require_object,
    validate_feature,
    validate_id_text,
    validate_threshold,
)

router = APIRouter(
    prefix="/api/v1", tags=["person-profiles"], dependencies=[Depends(admit)]
)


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


async def _part_bytes(part: object, max_bytes: int, field: str) -> bytes:
    if isinstance(part, UploadFile):
        data = await part.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise _too_large(field)
        return data
    if isinstance(part, str):
        data = part.encode("utf-8")
        if len(data) > max_bytes:
            raise _too_large(field)
        return data
    raise _validation(f"{field} is required", field, "required")


def _parse_json_object(data: bytes, field: str) -> dict:
    try:
        parsed = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise _validation(f"{field} must be valid JSON", field, "invalid_json") from None
    return require_object(parsed, field)


def _dependency_error() -> ApiError:
    return ApiError(503, "dependency_unavailable", "database is unavailable")


@router.post("/person-profiles", status_code=201)
async def create_person_profile(request: Request) -> JSONResponse:
    settings = request.app.state.settings
    pool = request.app.state.pool
    if pool is None:
        raise _dependency_error()
    form = await request.form()
    unknown = sorted(set(form.keys()) - {"profile", "cover"})
    if unknown:
        raise _validation(f"unknown field: {unknown[0]}", unknown[0], "unknown_field")
    if "profile" not in form:
        raise _validation("profile is required", "profile", "required")
    profile_data = _parse_json_object(
        await _part_bytes(form["profile"], settings.max_json_bytes, "profile"),
        "profile",
    )
    forbid_unknown_fields(
        profile_data, {"human_id", "feature", "first_seen_at"}, "profile"
    )
    require_fields(
        profile_data, ["human_id", "feature", "first_seen_at"], "profile"
    )
    human_id = validate_id_text(profile_data["human_id"], "profile.human_id")
    feature = validate_feature(profile_data["feature"], "profile.feature")
    first_seen_at = parse_timestamp(
        profile_data["first_seen_at"], "profile.first_seen_at"
    )

    cover_part = form.get("cover")
    cover_bytes: bytes | None = None
    cover_ext: str | None = None
    cover_path: str | None = None
    if cover_part is not None and not (isinstance(cover_part, str) and cover_part == ""):
        if isinstance(cover_part, UploadFile) and cover_part.filename:
            validate_safe_basename(cover_part.filename, "cover.file_name")
        cover_bytes = await _part_bytes(
            cover_part, settings.max_cover_bytes, "cover"
        )
        cover_ext = validate_image(cover_bytes)
        cover_path = f"person-covers/{quote(human_id, safe='')}.{cover_ext}"

    staging_dir = new_staging_dir(settings.media_root)
    staged_cover = None
    try:
        if cover_bytes is not None:
            staged_cover = write_staged(staging_dir, "cover.bin", cover_bytes)
        try:
            with pool.connection() as conn:
                with conn.transaction():
                    with conn.cursor() as cur:
                        cur.execute(
                            "INSERT INTO person_profiles "
                            "(human_id, feature, cover_path, first_seen_at) "
                            "VALUES (%s, %s::vector, %s, %s) RETURNING id",
                            (
                                human_id,
                                feature_to_pgvector(feature),
                                cover_path,
                                first_seen_at,
                            ),
                        )
                        profile_id = cur.fetchone()[0]
        except psycopg.errors.UniqueViolation:
            raise ApiError(
                409,
                "person_conflict",
                f"human_id already exists: {human_id}",
                details=[{"field": "human_id", "reason": "already_exists"}],
            ) from None
        except psycopg.Error:
            raise _dependency_error() from None

        if staged_cover is not None and cover_path is not None:
            try:
                finalize_files(settings.media_root, [(staged_cover, cover_path)])
            except OSError:
                # Compensate: remove the just-created profile row and files.
                try:
                    with pool.connection() as conn:
                        with conn.transaction():
                            with conn.cursor() as cur:
                                cur.execute(
                                    "DELETE FROM person_profiles WHERE id = %s",
                                    (profile_id,),
                                )
                except psycopg.Error:
                    pass
                cleanup_paths([staged_cover])
                raise _dependency_error() from None
    finally:
        remove_staging(staging_dir)

    return JSONResponse(
        status_code=201,
        content={
            "id": profile_id,
            "human_id": human_id,
            "first_seen_at": format_timestamp(first_seen_at),
            "cover_available": cover_path is not None,
        },
    )


@router.post("/person-profiles/exists")
async def check_person_exists(request: Request) -> JSONResponse:
    settings = request.app.state.settings
    pool = request.app.state.pool
    if pool is None:
        raise _dependency_error()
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
    payload = _parse_json_object(body, "body")
    forbid_unknown_fields(payload, {"feature", "similarity_threshold"}, "")
    require_fields(payload, ["feature", "similarity_threshold"], "")
    feature = validate_feature(payload["feature"], "feature")
    threshold = validate_threshold(payload["similarity_threshold"])

    vector_text = feature_to_pgvector(feature)
    try:
        with pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT human_id, 1 - (feature <=> %s::vector) AS similarity "
                    "FROM person_profiles "
                    "ORDER BY feature <=> %s::vector ASC, id ASC LIMIT 1",
                    (vector_text, vector_text),
                )
                row = cur.fetchone()
    except psycopg.Error:
        raise _dependency_error() from None

    if row is None:
        similarity = None
        matched_human_id = None
        exists = False
    else:
        similarity = max(-1.0, min(1.0, float(row[1])))
        exists = similarity >= threshold
        matched_human_id = row[0] if exists else None

    return JSONResponse(
        content={
            "exists": exists,
            "human_id": matched_human_id,
            "similarity": similarity,
            "similarity_threshold": threshold,
            "metric": "cosine",
        }
    )

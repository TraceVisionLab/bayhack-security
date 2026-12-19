from __future__ import annotations

import json
import uuid
from urllib.parse import quote

import psycopg
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from starlette.datastructures import UploadFile

from ..core.admission import admit
from ..core.errors import ApiError
from ..domain.media import validate_image_info, validate_safe_basename
from ..domain.reid import OccupancyRegistry, door_decide, shelf_decide
from ..domain.storage import cleanup_paths, finalize_files, new_staging_dir, remove_staging, write_staged
from ..domain.validation import (
    feature_to_pgvector,
    format_timestamp,
    parse_reid_probe,
    parse_threshold_overrides,
    parse_timestamp,
    require_object,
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


def _occupancy(request: Request, settings) -> OccupancyRegistry:
    registry = getattr(request.app.state, "reid_occupancy", None)
    if registry is None:
        registry = OccupancyRegistry(ttl_seconds=settings.occupancy_ttl_seconds)
        request.app.state.reid_occupancy = registry
    return registry


def _load_gallery(pool, model_version: str) -> dict[str, list[list[float]]]:
    gallery: dict[str, list[list[float]]] = {}
    with pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT p.human_id, t.feature "
                "FROM person_templates t "
                "JOIN person_profiles p ON p.id = t.profile_id "
                "WHERE t.model_version = %s "
                "ORDER BY p.id ASC, t.slot ASC",
                (model_version,),
            )
            for human_id, feature in cur.fetchall():
                if isinstance(feature, str):
                    values = [float(v) for v in feature.strip("[]").split(",") if v]
                else:
                    values = [float(v) for v in feature]
                gallery.setdefault(human_id, []).append(values)
    return gallery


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
        await _part_bytes(form["profile"], settings.max_reid_json_bytes, "profile"),
        "profile",
    )
    if "thresholds" in profile_data:
        raise _validation(
            "profile.thresholds is not allowed", "profile.thresholds", "unexpected_field"
        )
    probe = parse_reid_probe(profile_data, "profile")
    if probe["action"] != "in":
        raise _validation("profile.action must be in", "profile.action", "invalid_action")
    if "first_seen_at" not in profile_data:
        raise _validation(
            "profile.first_seen_at is required", "profile.first_seen_at", "required"
        )
    first_seen_at = parse_timestamp(
        profile_data["first_seen_at"], "profile.first_seen_at"
    )
    if first_seen_at < probe["started_at"] or first_seen_at > probe["ended_at"]:
        raise _validation(
            "profile.first_seen_at must lie within the window",
            "profile.first_seen_at",
            "out_of_window",
        )

    cover_part = form.get("cover")
    cover_bytes: bytes | None = None
    cover_ext: str | None = None
    if cover_part is not None and not (isinstance(cover_part, str) and cover_part == ""):
        if isinstance(cover_part, UploadFile) and cover_part.filename:
            validate_safe_basename(cover_part.filename, "cover.file_name")
        cover_bytes = await _part_bytes(cover_part, settings.max_cover_bytes, "cover")
        cover_ext = validate_image_info(cover_bytes)[0]

    staging_dir = new_staging_dir(settings.media_root)
    staged_cover = None
    profile_id = 0
    human_id = ""
    try:
        if cover_bytes is not None:
            staged_cover = write_staged(staging_dir, "cover.bin", cover_bytes)
        try:
            with pool.connection() as conn:
                with conn.transaction():
                    with conn.cursor() as cur:
                        placeholder = f"pending-{uuid.uuid4().hex}"
                        cur.execute(
                            "INSERT INTO person_profiles "
                            "(human_id, cover_path, first_seen_at) "
                            "VALUES (%s, NULL, %s) RETURNING id",
                            (placeholder, first_seen_at),
                        )
                        profile_id = cur.fetchone()[0]
                        human_id = f"H{profile_id}"
                        cover_path = (
                            f"person-covers/{quote(human_id, safe='')}.{cover_ext}"
                            if cover_ext is not None
                            else None
                        )
                        cur.execute(
                            "UPDATE person_profiles SET human_id = %s, cover_path = %s "
                            "WHERE id = %s",
                            (human_id, cover_path, profile_id),
                        )
                        for slot, (feature, captured_at) in enumerate(
                            zip(probe["features"], probe["captured_at"]), start=1
                        ):
                            cur.execute(
                                "INSERT INTO person_templates "
                                "(profile_id, slot, feature, captured_at, model_version) "
                                "VALUES (%s, %s, %s::vector, %s, %s)",
                                (
                                    profile_id,
                                    slot,
                                    feature_to_pgvector(feature),
                                    captured_at,
                                    settings.reid_model_version,
                                ),
                            )
        except psycopg.Error:
            raise _dependency_error() from None

        if staged_cover is not None and cover_ext is not None:
            cover_path = f"person-covers/{quote(human_id, safe='')}.{cover_ext}"
            try:
                finalize_files(settings.media_root, [(staged_cover, cover_path)])
            except OSError:
                # Compensate: remove the just-created profile (templates cascade).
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
            "cover_available": cover_ext is not None,
        },
    )


@router.post("/person-profiles/exists")
async def check_person_exists(request: Request) -> JSONResponse:
    settings = request.app.state.settings
    pool = request.app.state.pool
    if pool is None:
        raise _dependency_error()
    limit = settings.max_reid_json_bytes
    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            if int(content_length) > limit:
                raise _too_large("body")
        except ValueError:
            pass
    body = await request.body()
    if len(body) > limit:
        raise _too_large("body")
    payload = _parse_json_object(body, "body")
    probe = parse_reid_probe(payload)
    if "first_seen_at" in payload:
        raise _validation(
            "first_seen_at is not allowed", "first_seen_at", "unexpected_field"
        )
    if probe["action"] == "interaction":
        defaults = settings.shelf_thresholds()
    else:
        defaults = settings.door_thresholds()
    thresholds = parse_threshold_overrides(payload.get("thresholds"), probe["action"], defaults)

    try:
        gallery = _load_gallery(pool, settings.reid_model_version)
    except psycopg.Error:
        raise _dependency_error() from None

    if probe["action"] == "interaction":
        decision = shelf_decide(
            probe["features"], probe["captured_at"], probe["peers"], gallery, thresholds
        )
    else:
        registry = _occupancy(request, settings)
        decision = door_decide(
            probe["features"],
            gallery,
            thresholds,
            occupancy=registry,
            camera_id=probe["camera_id"],
            started_at=probe["started_at"],
            ended_at=probe["ended_at"],
        )
        if decision.exists and decision.human_id is not None:
            registry.bind(
                probe["camera_id"],
                decision.human_id,
                probe["started_at"],
                probe["ended_at"],
            )

    return JSONResponse(
        content={
            "exists": decision.exists,
            "human_id": decision.human_id if decision.exists else None,
            "similarity": decision.similarity,
            "metric": "cosine",
            "decision": decision.decision,
        }
    )

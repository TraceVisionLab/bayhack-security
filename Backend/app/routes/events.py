from __future__ import annotations

import json
from pathlib import Path

import psycopg
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from starlette.datastructures import UploadFile

from ..core.admission import admit
from ..core.errors import ApiError
from ..domain.manifest import ManifestSpec, parse_manifest
from ..domain.media import probe_video_info, validate_image_info, validate_safe_basename
from ..domain.storage import (
    cleanup_paths,
    finalize_files,
    new_staging_dir,
    remove_staging,
    write_staged,
)

router = APIRouter(prefix="/api/v1", tags=["edge"], dependencies=[Depends(admit)])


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
    return ApiError(503, "dependency_unavailable", "database or storage is unavailable")


def _invalid_media(message: str, field: str, reason: str) -> ApiError:
    return ApiError(
        422,
        "invalid_media",
        message,
        details=[{"field": field, "reason": reason}],
    )


async def _read_upload(part: UploadFile, remaining: int, field: str) -> bytes:
    data = await part.read(remaining + 1)
    if len(data) > remaining:
        raise _too_large(field)
    return data


def _commit_status(pool, xid: str, event_id: int) -> str:
    """Never unlink files based on an absent row alone while COMMIT is in flight."""
    try:
        with pool.connection() as conn:
            state, present = conn.execute(
                "SELECT pg_xact_status(%s::xid8), EXISTS "
                "(SELECT 1 FROM video_analyses WHERE event_id=%s)",
                (xid, event_id),
            ).fetchone()
            if state == "aborted" and not present:
                return "aborted"
            if state == "committed" and present:
                return "committed"
    except psycopg.Error:
        pass
    return "unknown"


@router.post("/edge/recordings", status_code=201)
async def upload_edge_recording(request: Request) -> JSONResponse:
    settings = request.app.state.settings
    pool = request.app.state.pool
    if pool is None:
        raise _dependency_error()

    form = await request.form()
    unknown = sorted(set(form.keys()) - {"manifest", "original_files", "annotated_files"})
    if unknown:
        raise _validation(f"unknown field: {unknown[0]}", unknown[0], "unknown_field")
    if "manifest" not in form:
        raise _validation("manifest is required", "manifest", "required")

    manifest_part = form["manifest"]
    if isinstance(manifest_part, UploadFile):
        manifest_bytes = await manifest_part.read(settings.max_manifest_bytes + 1)
        if len(manifest_bytes) > settings.max_manifest_bytes:
            raise _too_large("manifest")
    elif isinstance(manifest_part, str):
        manifest_bytes = manifest_part.encode("utf-8")
        if len(manifest_bytes) > settings.max_manifest_bytes:
            raise _too_large("manifest")
    else:
        raise _validation("manifest is required", "manifest", "required")

    try:
        manifest_raw = json.loads(manifest_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise _validation("manifest must be valid JSON", "manifest", "invalid_json") from None
    spec: ManifestSpec = parse_manifest(manifest_raw)

    required_names = [spec.recording_file_name]
    if spec.action_detail is not None:
        required_names.extend(img.file_name for img in spec.action_detail.images)

    groups: dict[str, dict[str, bytes]] = {}
    total_read = 0
    for group in ("original", "annotated"):
        field = f"{group}_files"
        collected: dict[str, bytes] = {}
        for part in form.getlist(field):
            if not isinstance(part, UploadFile):
                raise _validation(f"{field} must be file uploads", field, "invalid_type")
            file_name = validate_safe_basename(part.filename or "", f"{field}.file_name")
            if file_name in collected:
                raise ApiError(
                    422,
                    "invalid_filename",
                    f"duplicate file name: {file_name}",
                    details=[{"field": f"{field}.file_name", "reason": "duplicate"}],
                )
            remaining = settings.max_media_total_bytes - total_read
            if remaining < 0:
                raise _too_large(field)
            data = await _read_upload(part, remaining, field)
            total_read += len(data)
            collected[file_name] = data
        if set(collected.keys()) != set(required_names):
            missing = sorted(set(required_names) - set(collected.keys()))
            extra = sorted(set(collected.keys()) - set(required_names))
            details = [{"field": field, "reason": f"missing:{name}"} for name in missing]
            details += [{"field": field, "reason": f"extra:{name}"} for name in extra]
            raise ApiError(
                422,
                "file_set_mismatch",
                "uploaded files do not match the manifest",
                details=details,
            )
        groups[group] = collected

    declared_ms = (
        spec.recording_ended_at - spec.recording_started_at
    ).total_seconds() * 1000.0
    tolerance_ms = settings.recording_duration_tolerance_ms
    for group in ("original", "annotated"):
        field = f"{group}_files.file_name"
        ext, duration = probe_video_info(
            groups[group][spec.recording_file_name], spec.recording_file_name
        )
        if ext != "mp4":
            raise _invalid_media("video must be MP4", field, "unsupported_format")
        if abs(duration * 1000.0 - declared_ms) > tolerance_ms:
            raise _invalid_media(
                "video duration differs from the declared duration beyond tolerance",
                field,
                "duration_mismatch",
            )

    if spec.action_detail is not None:
        for index, img in enumerate(spec.action_detail.images):
            _, orig_w, orig_h = validate_image_info(groups["original"][img.file_name])
            _, ann_w, ann_h = validate_image_info(groups["annotated"][img.file_name])
            if (orig_w, orig_h) != (ann_w, ann_h):
                raise _invalid_media(
                    "paired images must share resolution",
                    f"action_detail.images[{index}].file_name",
                    "resolution_mismatch",
                )

    staging_dir = None
    xid = None
    published = False
    destinations: list[Path] = []
    moves: list = []
    recording_id: int
    event_id: int
    action_detail_ids: list[int] = []
    try:
        staging_dir = new_staging_dir(settings.media_root)
        staged_orig_video = write_staged(
            staging_dir, "original_video.bin", groups["original"][spec.recording_file_name]
        )
        staged_ann_video = write_staged(
            staging_dir, "annotated_video.bin", groups["annotated"][spec.recording_file_name]
        )
        staged_manifest = write_staged(staging_dir, "manifest.json", manifest_bytes)
        staged_orig_images = []
        staged_ann_images = []
        if spec.action_detail is not None:
            for idx, img in enumerate(spec.action_detail.images):
                staged_orig_images.append(
                    write_staged(staging_dir, f"orig_img{idx}.bin", groups["original"][img.file_name])
                )
                staged_ann_images.append(
                    write_staged(staging_dir, f"ann_img{idx}.bin", groups["annotated"][img.file_name])
                )
        try:
            with pool.connection() as conn:
                with conn.transaction():
                    with conn.cursor() as cur:
                        if spec.human_id is not None:
                            cur.execute(
                                "SELECT 1 FROM person_profiles WHERE human_id = %s",
                                (spec.human_id,),
                            )
                            if cur.fetchone() is None:
                                raise ApiError(
                                    422,
                                    "person_not_enrolled",
                                    f"human_id is not enrolled: {spec.human_id}",
                                    details=[
                                        {
                                            "field": "event.human_id",
                                            "reason": "not_enrolled",
                                        }
                                    ],
                                )
                        cur.execute(
                            "INSERT INTO recordings "
                            "(started_at, ended_at, human_id, action, file_path, annotated_file_path) "
                            "VALUES (%s, %s, %s, %s, '', '') RETURNING id",
                            (
                                spec.recording_started_at,
                                spec.recording_ended_at,
                                spec.human_id,
                                spec.action,
                            ),
                        )
                        recording_id = cur.fetchone()[0]
                        detail = spec.action_detail
                        cur.execute(
                            "INSERT INTO events "
                            "(human_id, action, camera_id, started_at, ended_at, recording_id, "
                            "shelf_id, levels, review_reasons) "
                            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::text[]) RETURNING id",
                            (
                                spec.human_id,
                                spec.action,
                                spec.camera_id,
                                spec.event_started_at,
                                spec.event_ended_at,
                                recording_id,
                                detail.shelf_id if detail else None,
                                detail.levels if detail else None,
                                detail.review_reasons if detail else [],
                            ),
                        )
                        event_id = cur.fetchone()[0]
                        orig_video_path = (
                            f"events/{event_id}/original/videos/{spec.recording_file_name}"
                        )
                        ann_video_path = (
                            f"events/{event_id}/annotated/videos/{spec.recording_file_name}"
                        )
                        manifest_path = f"events/{event_id}/manifest.json"
                        cur.execute(
                            "UPDATE recordings SET file_path = %s, annotated_file_path = %s "
                            "WHERE id = %s",
                            (orig_video_path, ann_video_path, recording_id),
                        )
                        image_moves = []
                        if detail is not None:
                            for img, staged_orig, staged_ann in zip(
                                detail.images, staged_orig_images, staged_ann_images
                            ):
                                orig_image_path = (
                                    f"events/{event_id}/original/keyframes/{img.file_name}"
                                )
                                ann_image_path = (
                                    f"events/{event_id}/annotated/keyframes/{img.file_name}"
                                )
                                cur.execute(
                                    "INSERT INTO action_details "
                                    "(event_id, shelf_id, levels, image_path, annotated_image_path, captured_at) "
                                    "VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
                                    (
                                        event_id,
                                        detail.shelf_id,
                                        detail.levels,
                                        orig_image_path,
                                        ann_image_path,
                                        img.captured_at,
                                    ),
                                )
                                action_detail_ids.append(cur.fetchone()[0])
                                image_moves.append((staged_orig, orig_image_path))
                                image_moves.append((staged_ann, ann_image_path))
                        moves = [
                            (staged_orig_video, orig_video_path),
                            (staged_ann_video, ann_video_path),
                            (staged_manifest, manifest_path),
                            *image_moves,
                        ]
                        destinations = [Path(settings.media_root) / key for _, key in moves]
                        if settings.video_analysis_enabled:
                            cur.execute(
                                "INSERT INTO video_analyses(event_id,kind,model) VALUES (%s,%s,%s) "
                                "RETURNING pg_current_xact_id()::text",
                                (event_id, "interaction" if spec.action_detail else "description",
                                 settings.video.model),
                            )
                            xid = cur.fetchone()[0]
                            finalize_files(settings.media_root, moves)
                            published = True
        except ApiError:
            raise
        except psycopg.errors.ForeignKeyViolation:
            raise ApiError(
                422,
                "person_not_enrolled",
                f"human_id is not enrolled: {spec.human_id}",
                details=[{"field": "event.human_id", "reason": "not_enrolled"}],
            ) from None
        except psycopg.Error:
            if not published:
                raise _dependency_error() from None
            state = _commit_status(pool, xid, event_id)
            if state == "aborted":
                cleanup_paths(destinations)
            if state != "committed":
                raise _dependency_error() from None

        if not settings.video_analysis_enabled:
            # Preserve the original publication order when analysis is disabled.
            try:
                finalize_files(settings.media_root, moves)
            except OSError:
                try:
                    with pool.connection() as conn:
                        conn.execute("DELETE FROM action_details WHERE event_id=%s", (event_id,))
                        conn.execute("DELETE FROM events WHERE id=%s", (event_id,))
                        conn.execute("DELETE FROM recordings WHERE id=%s", (recording_id,))
                except psycopg.Error:
                    pass
                raise
    except OSError:
        if not published:
            cleanup_paths(destinations)
        raise _dependency_error() from None
    finally:
        if staging_dir is not None:
            remove_staging(staging_dir)

    return JSONResponse(
        status_code=201,
        content={
            "recording_id": recording_id,
            "event_id": event_id,
            "action": spec.action,
            "action_detail_ids": action_detail_ids,
        },
    )

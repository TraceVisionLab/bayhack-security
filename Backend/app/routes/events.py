from __future__ import annotations

import json

import psycopg
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from starlette.datastructures import UploadFile

from ..core.admission import admit
from ..core.errors import ApiError
from ..domain.manifest import ManifestSpec, parse_manifest
from ..domain.media import probe_video, validate_image, validate_safe_basename
from ..domain.storage import (
    cleanup_paths,
    finalize_files,
    new_staging_dir,
    remove_staging,
    write_staged,
)
from ..domain.validation import timestamp_file_stem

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


async def _read_upload(part: UploadFile, remaining: int, field: str) -> bytes:
    data = await part.read(remaining + 1)
    if len(data) > remaining:
        raise _too_large(field)
    return data


@router.post("/edge/recordings", status_code=201)
async def upload_edge_recording(request: Request) -> JSONResponse:
    settings = request.app.state.settings
    pool = request.app.state.pool
    if pool is None:
        raise _dependency_error()

    form = await request.form()
    unknown = sorted(set(form.keys()) - {"manifest", "files"})
    if unknown:
        raise _validation(f"unknown field: {unknown[0]}", unknown[0], "unknown_field")
    if "manifest" not in form or "files" not in form:
        raise _validation("manifest and files are required", "files", "required")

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

    file_parts = form.getlist("files")
    files_by_name: dict[str, bytes] = {}
    names_seen: list[str] = []
    total_read = 0
    for part in file_parts:
        if not isinstance(part, UploadFile):
            raise _validation("files must be file uploads", "files", "invalid_type")
        file_name = validate_safe_basename(part.filename or "", "files.file_name")
        if file_name in files_by_name:
            raise ApiError(
                422,
                "invalid_filename",
                f"duplicate file name: {file_name}",
                details=[{"field": "files.file_name", "reason": "duplicate"}],
            )
        remaining = settings.max_media_total_bytes - total_read
        if remaining < 0:
            raise _too_large("files")
        data = await _read_upload(part, remaining, "files")
        total_read += len(data)
        files_by_name[file_name] = data
        names_seen.append(file_name)

    required_names = [spec.recording_file_name]
    if spec.action_detail is not None:
        required_names.extend(img.file_name for img in spec.action_detail.images)
    if set(files_by_name.keys()) != set(required_names):
        missing = sorted(set(required_names) - set(files_by_name.keys()))
        extra = sorted(set(files_by_name.keys()) - set(required_names))
        details = [{"field": "files", "reason": f"missing:{name}"} for name in missing]
        details += [{"field": "files", "reason": f"extra:{name}"} for name in extra]
        raise ApiError(
            422,
            "file_set_mismatch",
            "uploaded files do not match the manifest",
            details=details,
        )

    video_bytes = files_by_name[spec.recording_file_name]
    video_ext = probe_video(video_bytes, spec.recording_file_name)

    image_exts: list[str] = []
    if spec.action_detail is not None:
        for img in spec.action_detail.images:
            image_exts.append(validate_image(files_by_name[img.file_name]))

    staging_dir = new_staging_dir(settings.media_root)
    staged_video = write_staged(staging_dir, "video.bin", video_bytes)
    staged_images: list = []
    if spec.action_detail is not None:
        for idx, img in enumerate(spec.action_detail.images):
            staged_images.append(
                write_staged(staging_dir, f"img{idx}.bin", files_by_name[img.file_name])
            )

    recording_id: int
    event_id: int
    action_detail_ids: list[int] = []
    video_path: str
    image_paths: list[str] = []
    try:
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
                            "(started_at, ended_at, human_id, action, file_path) "
                            "VALUES (%s, %s, %s, %s, '') RETURNING id",
                            (
                                spec.recording_started_at,
                                spec.recording_ended_at,
                                spec.human_id,
                                spec.action,
                            ),
                        )
                        recording_id = cur.fetchone()[0]
                        video_path = f"recordings/{recording_id}/source.{video_ext}"
                        cur.execute(
                            "UPDATE recordings SET file_path = %s WHERE id = %s",
                            (video_path, recording_id),
                        )
                        cur.execute(
                            "INSERT INTO events "
                            "(human_id, action, camera_id, started_at, ended_at, recording_id) "
                            "VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
                            (
                                spec.human_id,
                                spec.action,
                                spec.camera_id,
                                spec.event_started_at,
                                spec.event_ended_at,
                                recording_id,
                            ),
                        )
                        event_id = cur.fetchone()[0]
                        if spec.action_detail is not None:
                            for img, ext in zip(spec.action_detail.images, image_exts):
                                image_path = (
                                    f"action-details/{event_id}/"
                                    f"{timestamp_file_stem(img.captured_at)}.{ext}"
                                )
                                image_paths.append(image_path)
                                cur.execute(
                                    "INSERT INTO action_details "
                                    "(event_id, shelf_id, levels, image_path) "
                                    "VALUES (%s, %s, %s, %s) RETURNING id",
                                    (
                                        event_id,
                                        spec.action_detail.shelf_id,
                                        spec.action_detail.levels,
                                        image_path,
                                    ),
                                )
                                action_detail_ids.append(cur.fetchone()[0])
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
            raise _dependency_error() from None

        moves: list[tuple] = [(staged_video, video_path)]
        for staged, rel in zip(staged_images, image_paths):
            moves.append((staged, rel))
        try:
            finalize_files(settings.media_root, moves)
        except OSError:
            # Compensate in DB, then remove any moved files.
            try:
                with pool.connection() as conn:
                    with conn.transaction():
                        with conn.cursor() as cur:
                            if action_detail_ids:
                                cur.execute(
                                    "DELETE FROM action_details WHERE event_id = %s",
                                    (event_id,),
                                )
                            cur.execute(
                                "DELETE FROM events WHERE id = %s", (event_id,)
                            )
                            cur.execute(
                                "DELETE FROM recordings WHERE id = %s",
                                (recording_id,),
                            )
            except psycopg.Error:
                pass
            from pathlib import Path as _Path

            cleanup_paths([_Path(settings.media_root) / p for p in [video_path, *image_paths]])
            raise _dependency_error() from None
    finally:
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

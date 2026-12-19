from __future__ import annotations

import os
import shutil
import uuid
from pathlib import Path


def resolve_media(root: str, key: object) -> Path | None:
    if not isinstance(key, str) or not key or Path(key).is_absolute():
        return None
    try:
        base = Path(root).resolve()
        candidate = (base / key).resolve()
        if candidate.is_relative_to(base) and candidate.is_file():
            return candidate
    except (OSError, RuntimeError, ValueError):
        pass
    return None


def new_staging_dir(media_root: str) -> Path:
    staging = Path(media_root) / ".staging" / uuid.uuid4().hex
    staging.mkdir(parents=True, exist_ok=True)
    return staging


def write_staged(staging_dir: Path, name: str, data: bytes) -> Path:
    path = staging_dir / name
    path.write_bytes(data)
    return path


def finalize_files(media_root: str, moves: list[tuple[Path, str]]) -> list[Path]:
    root = Path(media_root)
    moved: list[Path] = []
    for src, relDest in moves:
        dest = root / relDest
        dest.parent.mkdir(parents=True, exist_ok=True)
        os.replace(src, dest)
        moved.append(dest)
    return moved


def cleanup_paths(paths: list[Path]) -> None:
    for path in paths:
        try:
            if path.is_dir():
                shutil.rmtree(path, ignore_errors=True)
            elif path.exists():
                path.unlink()
        except OSError:
            pass


def remove_staging(staging_dir: Path) -> None:
    shutil.rmtree(staging_dir, ignore_errors=True)
    parent = staging_dir.parent
    try:
        if parent.exists() and not any(parent.iterdir()):
            parent.rmdir()
    except OSError:
        pass

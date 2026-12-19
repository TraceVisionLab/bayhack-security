from __future__ import annotations

import os
import re
from dataclasses import dataclass, field


def _int_env(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    return int(raw)


def _float_env(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    try:
        return float(raw)
    except ValueError:
        return default


@dataclass(frozen=True)
class VideoConfig:
    api_key: str = field(default="", repr=False)
    base_url: str = ""
    model: str = "qwen4-max"
    fps: int = 4
    description_fps: int = 2
    request_bytes: int = 9_000_000
    workers: int = 1
    prep_seconds: int = 30
    http_seconds: int = 60
    lease_seconds: int = 120
    max_attempts: int = 3
    tolerance_ms: int = 500

    @classmethod
    def from_env(cls) -> VideoConfig:
        # Invalid analysis settings must not prevent API startup.
        try:
            return cls(
                api_key=os.getenv("DASHSCOPE_API_KEY", "").strip(),
                base_url=os.getenv("QWEN_BASE_URL", "").rstrip("/"),
                model=os.getenv("QWEN_MODEL", cls.model),
                fps=_int_env("VIDEO_ANALYSIS_FPS", cls.fps),
                description_fps=_int_env("VIDEO_DESCRIPTION_FPS", cls.description_fps),
                request_bytes=_int_env("VIDEO_REQUEST_BYTES", cls.request_bytes),
                workers=_int_env("VIDEO_WORKERS", cls.workers),
                prep_seconds=_int_env("VIDEO_PREP_SECONDS", cls.prep_seconds),
                http_seconds=_int_env("VIDEO_HTTP_SECONDS", cls.http_seconds),
                lease_seconds=_int_env("VIDEO_LEASE_SECONDS", cls.lease_seconds),
                max_attempts=_int_env("VIDEO_MAX_ATTEMPTS", cls.max_attempts),
                tolerance_ms=_int_env("VIDEO_TOLERANCE_MS", cls.tolerance_ms),
            )
        except ValueError:
            return cls()

    def valid(self) -> bool:
        return bool(
            re.fullmatch(r"[!-~]+", self.api_key)
            and re.fullmatch(
                r"https://(?:[a-z0-9-]+\.[a-z0-9-]+\.maas\.aliyuncs\.com"
                r"|dashscope(?:-intl|-us)?\.aliyuncs\.com)/compatible-mode/v1",
                self.base_url,
            )
            and self.model == "qwen4-max"
            and 1 <= self.fps <= 10 and 1 <= self.description_fps <= 10
            and 0 < self.request_bytes < 10_000_000 and 1 <= self.workers <= 8
            and min(self.prep_seconds, self.http_seconds) > 0
            and self.prep_seconds + self.http_seconds < self.lease_seconds <= 3600
            and 1 <= self.max_attempts <= 10 and 0 <= self.tolerance_ms <= 1000
        )


@dataclass(frozen=True)
class Settings:
    pg_host: str = "127.0.0.1"
    pg_port: int = 5432
    pg_database: str = "bayhack"
    pg_user: str = "postgres"
    pg_password: str = ""
    media_root: str = "/data/media"
    migrations_dir: str = "/app/migrations"
    run_migrations: bool = True
    max_json_bytes: int = 64 * 1024
    max_cover_bytes: int = 5 * 1024 * 1024
    max_manifest_bytes: int = 2 * 1024 * 1024
    max_media_total_bytes: int = 64 * 1024 * 1024
    reid_model_version: str = "osnet_x0_5_msmt17"
    max_reid_json_bytes: int = 1024 * 1024
    recording_duration_tolerance_ms: int = 1000
    occupancy_ttl_seconds: int = 600
    door_best_score: float = 0.75
    door_no_match_below: float = 0.60
    door_margin: float = 0.10
    door_support_score: float = 0.70
    door_min_support_frames: int = 3
    shelf_match_score: float = 0.65
    shelf_margin: float = 0.08
    shelf_hold_score: float = 0.55
    shelf_min_bound_observations: int = 3
    shelf_min_coverage: float = 0.60
    video_analysis_enabled: bool = False
    video: VideoConfig = field(default_factory=VideoConfig)
    deepseek_api_key: str = ""
    deepseek_base_url: str = "https://api.deepseek.com/anthropic"
    agent_provider: str = "deepseek-official"
    agent_model: str = "deepseek-flash"
    agent_profile: str = "sdk"
    agent_data_root: str = "/data/agent"
    agent_turn_timeout_seconds: int = 180
    agent_max_history_messages: int = 50
    agent_max_history_chars: int = 60000

    @classmethod
    def from_env(cls) -> "Settings":
        run_migrations = os.environ.get("RUN_MIGRATIONS", "1").lower() not in (
            "0",
            "false",
            "no",
        )
        return cls(
            pg_host=os.environ.get("PGHOST", "127.0.0.1"),
            video_analysis_enabled=os.getenv("VIDEO_ANALYSIS_ENABLED", "").lower()
            in ("true", "yes", "1"),
            video=VideoConfig.from_env(),
            pg_port=_int_env("PGPORT", 5432),
            pg_database=os.environ.get("PGDATABASE", "bayhack"),
            pg_user=os.environ.get("PGUSER", "postgres"),
            pg_password=os.environ.get("PGPASSWORD", ""),
            media_root=os.environ.get("MEDIA_ROOT", "/data/media"),
            migrations_dir=os.environ.get("MIGRATIONS_DIR", "/app/migrations"),
            run_migrations=run_migrations,
            max_json_bytes=_int_env("MAX_JSON_BYTES", 64 * 1024),
            max_cover_bytes=_int_env("MAX_COVER_BYTES", 5 * 1024 * 1024),
            max_manifest_bytes=_int_env("MAX_MANIFEST_BYTES", 2 * 1024 * 1024),
            max_media_total_bytes=_int_env(
                "MAX_MEDIA_TOTAL_BYTES", 64 * 1024 * 1024
            ),
            reid_model_version=os.environ.get(
                "REID_MODEL_VERSION", "osnet_x0_5_msmt17"
            ),
            max_reid_json_bytes=_int_env("MAX_REID_JSON_BYTES", 1024 * 1024),
            recording_duration_tolerance_ms=_int_env(
                "RECORDING_DURATION_TOLERANCE_MS", 1000
            ),
            occupancy_ttl_seconds=_int_env("REID_OCCUPANCY_TTL_SECONDS", 600),
            door_best_score=_float_env("REID_DOOR_BEST_SCORE", 0.75),
            door_no_match_below=_float_env("REID_DOOR_NO_MATCH_BELOW", 0.60),
            door_margin=_float_env("REID_DOOR_MARGIN", 0.10),
            door_support_score=_float_env("REID_DOOR_SUPPORT_SCORE", 0.70),
            door_min_support_frames=_int_env("REID_DOOR_MIN_SUPPORT_FRAMES", 3),
            shelf_match_score=_float_env("REID_SHELF_MATCH_SCORE", 0.65),
            shelf_margin=_float_env("REID_SHELF_MARGIN", 0.08),
            shelf_hold_score=_float_env("REID_SHELF_HOLD_SCORE", 0.55),
            shelf_min_bound_observations=_int_env(
                "REID_SHELF_MIN_BOUND_OBSERVATIONS", 3
            ),
            shelf_min_coverage=_float_env("REID_SHELF_MIN_COVERAGE", 0.60),
            deepseek_api_key=os.environ.get("DEEPSEEK_API_KEY", ""),
            deepseek_base_url=os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com/anthropic"),
            agent_provider=os.environ.get("AGENT_PROVIDER", "deepseek-official"),
            agent_model=os.environ.get("AGENT_MODEL", "deepseek-flash"),
            agent_profile=os.environ.get("AGENT_PROFILE", "sdk"),
            agent_data_root=os.environ.get("AGENT_DATA_ROOT", "/data/agent"),
            agent_turn_timeout_seconds=_int_env(
                "AGENT_TURN_TIMEOUT_SECONDS", 180
            ),
            agent_max_history_messages=_int_env(
                "AGENT_MAX_HISTORY_MESSAGES", 50
            ),
            agent_max_history_chars=_int_env(
                "AGENT_MAX_HISTORY_CHARS", 60000
            ),
        )

    def door_thresholds(self) -> dict:
        return {
            "best_score": self.door_best_score,
            "no_match_below": self.door_no_match_below,
            "margin": self.door_margin,
            "support_score": self.door_support_score,
            "min_support_frames": self.door_min_support_frames,
        }

    def shelf_thresholds(self) -> dict:
        return {
            "match_score": self.shelf_match_score,
            "margin": self.shelf_margin,
            "hold_score": self.shelf_hold_score,
            "min_bound_observations": self.shelf_min_bound_observations,
            "min_coverage": self.shelf_min_coverage,
        }

    def conninfo(self, database: str | None = None) -> str:
        parts = [
            f"host={self.pg_host}",
            f"port={self.pg_port}",
            f"dbname={database or self.pg_database}",
            f"user={self.pg_user}",
        ]
        if self.pg_password:
            parts.append(f"password={self.pg_password}")
        return " ".join(parts)


def get_settings() -> Settings:
    return Settings.from_env()

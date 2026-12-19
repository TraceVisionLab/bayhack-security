import os
from dataclasses import dataclass


def _int_env(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    return int(raw)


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

from __future__ import annotations

import time
from pathlib import Path

import psycopg
from psycopg_pool import ConnectionPool

from .config import Settings
from .errors import ApiError

MIGRATION_TABLE_DDL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version TEXT PRIMARY KEY,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
)
"""


def _split_sql(text: str) -> list[str]:
    statements = []
    for chunk in text.split(";"):
        stmt = chunk.strip()
        # Drop pure comment lines left by splitting.
        lines = [ln for ln in stmt.splitlines() if not ln.strip().startswith("--")]
        stmt = "\n".join(lines).strip()
        if stmt:
            statements.append(stmt)
    return statements


def _database_exists(conninfo: str, database: str) -> bool:
    with psycopg.connect(conninfo, connect_timeout=5) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (database,))
            return cur.fetchone() is not None


def ensure_database(settings: Settings) -> None:
    base_conninfo = settings.conninfo("postgres")
    with psycopg.connect(base_conninfo, connect_timeout=5, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT 1 FROM pg_database WHERE datname = %s",
                (settings.pg_database,),
            )
            if cur.fetchone() is None:
                # Database names here come from trusted env config, quoted identifier.
                cur.execute(f'CREATE DATABASE "{settings.pg_database}"')


def run_migrations(settings: Settings) -> None:
    migrations_dir = Path(settings.migrations_dir)
    files = [p for p in sorted(migrations_dir.glob("*.sql")) if "rollback" not in p.name]
    with psycopg.connect(settings.conninfo(), connect_timeout=5) as conn:
        with conn.cursor() as cur:
            cur.execute(MIGRATION_TABLE_DDL)
        conn.commit()
        applied: set[str] = set()
        with conn.cursor() as cur:
            cur.execute("SELECT version FROM schema_migrations")
            applied = {row[0] for row in cur.fetchall()}
        for path in files:
            version = path.name
            if version in applied:
                continue
            sql_text = path.read_text(encoding="utf-8")
            with conn.cursor() as cur:
                for stmt in _split_sql(sql_text):
                    cur.execute(stmt)
                cur.execute(
                    "INSERT INTO schema_migrations (version) VALUES (%s) "
                    "ON CONFLICT (version) DO NOTHING",
                    (version,),
                )
            conn.commit()


def wait_for_database_and_migrate(settings: Settings, attempts: int = 60) -> None:
    last_error: Exception | None = None
    for _ in range(attempts):
        try:
            ensure_database(settings)
            run_migrations(settings)
            return
        except Exception as exc:  # noqa: BLE001 - retry until DB ready at boot
            last_error = exc
            time.sleep(1)
    raise ApiError(
        503,
        "dependency_unavailable",
        f"database is not ready: {type(last_error).__name__ if last_error else 'unknown'}",
    )


def create_pool(settings: Settings) -> ConnectionPool:
    return ConnectionPool(
        conninfo=settings.conninfo(),
        min_size=1,
        max_size=10,
        open=True,
    )

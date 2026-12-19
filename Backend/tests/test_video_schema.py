import shutil
import uuid
from dataclasses import replace
from pathlib import Path

import psycopg
from psycopg import sql
import pytest

from app.core.config import Settings
from app.core.db import run_migrations


def test_upgrade_from_004(tmp_path):
    base = Settings.from_env()
    dbname = "video_test_" + uuid.uuid4().hex
    settings = replace(base, pg_database=dbname)
    for path in Path(base.migrations_dir).glob("00[1-4]_*.sql"):
        shutil.copy(path, tmp_path)
    name = sql.Identifier(dbname)
    with psycopg.connect(base.conninfo("postgres"), autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(name))
        try:
            run_migrations(replace(settings, migrations_dir=str(tmp_path)))
            with psycopg.connect(settings.conninfo(), autocommit=True) as db:
                db.execute("INSERT INTO recordings DEFAULT VALUES")
                db.execute("INSERT INTO events(action,recording_id) VALUES ('interaction',1)")
                db.execute("INSERT INTO parcels(parcel_no) VALUES ('001')")
                db.execute("INSERT INTO agent_sessions(title) VALUES ('old')")
                run_migrations(settings)
                columns = """SELECT table_name,column_name,data_type,is_nullable
                    FROM information_schema.columns WHERE table_schema='public'
                    AND table_name <> 'video_analyses' ORDER BY 1,2"""
                before = db.execute(columns).fetchall()
                run_migrations(settings)
                assert db.execute(columns).fetchall() == before, "migrations must be idempotent"
                present = {(t, c) for t, c, _, _ in before}
                # 006/007 deltas are expected core changes on top of 004.
                assert {
                    ("person_templates", "feature"),
                    ("recordings", "annotated_file_path"),
                    ("events", "shelf_id"),
                    ("events", "levels"),
                    ("events", "review_reasons"),
                    ("action_details", "annotated_image_path"),
                    ("action_details", "captured_at"),
                } <= present
                assert ("person_profiles", "feature") not in present
                for table in ("events", "recordings", "parcels", "agent_sessions"):
                    assert db.execute(f"SELECT count(*) FROM {table}").fetchone() == (1,)
                assert db.execute("SELECT * FROM video_analyses").fetchall() == []
                assert db.execute("SELECT count(*) FROM pg_indexes WHERE tablename='video_analyses' "
                                  "AND indexdef LIKE '%WHERE%'").fetchone() == (2,)
                insert = "INSERT INTO video_analyses(event_id,kind,model) VALUES (%s,'interaction','qwen4-max')"
                db.execute(insert, (1,))
                for event_id in (1, 2):
                    with pytest.raises(psycopg.IntegrityError):
                        db.execute(insert, (event_id,))
                for invalid in ("attempts=-1", "status='running'", "status='failed',finished_at=now()",
                                "status='completed',finished_at=now()", "worker_id='stale'",
                                "status='completed',finished_at=now(),description='x',interaction_review='{}'"):
                    with pytest.raises(psycopg.errors.CheckViolation):
                        db.execute("UPDATE video_analyses SET " + invalid)
                db.execute("DELETE FROM events WHERE id=1")
                assert not db.execute("SELECT * FROM video_analyses").fetchall()
        finally:
            admin.execute(sql.SQL("DROP DATABASE {}").format(name))

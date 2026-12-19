import shutil
import uuid
from dataclasses import replace
from pathlib import Path

import psycopg
import pytest
from psycopg import sql
from psycopg.types.json import Jsonb

from app.core.config import Settings
from app.core.db import run_migrations


@pytest.fixture
def database():
    base = Settings.from_env()
    settings = replace(base, pg_database="shelf_test_" + uuid.uuid4().hex)
    name = sql.Identifier(settings.pg_database)
    with psycopg.connect(base.conninfo("postgres"), autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(name))
        try:
            with psycopg.connect(settings.conninfo(), autocommit=True) as db:
                yield settings, db
        finally:
            admin.execute(sql.SQL("DROP DATABASE {}").format(name))


def test_fresh_database(database):
    settings, db = database
    run_migrations(settings)
    run_migrations(settings)
    assert db.execute("""SELECT data_type, count(*) FROM information_schema.columns
        WHERE table_schema='public' AND column_name IN ('shelf_id', 'levels')
        GROUP BY data_type ORDER BY data_type""").fetchall() == [("integer", 3), ("smallint", 3)]
    assert db.execute("SELECT count(*) FROM pg_indexes WHERE indexname IN "
                      "('idx_events_shelf_levels_started','idx_action_details_shelf_levels_event_id')").fetchone() == (2,)
    db.execute("INSERT INTO parcels(parcel_no) VALUES ('001')")
    for bad in (0, -1, 2147483648):
        with pytest.raises((psycopg.errors.CheckViolation, psycopg.errors.NumericValueOutOfRange)):
            db.execute("""INSERT INTO parcel_records
                (parcel_id,client_record_id,record_type,pickup_code,shelf_id,levels,occurred_at)
                VALUES (1,'a','inbound','001',%s,1,now())""", (bad,))


def test_upgrade_from_007(database, tmp_path):
    settings, db = database
    for path in Path(settings.migrations_dir).glob("00[1-7]_*.sql"):
        shutil.copy(path, tmp_path)
    run_migrations(replace(settings, migrations_dir=str(tmp_path)))
    db.execute("INSERT INTO recordings DEFAULT VALUES")
    db.execute("INSERT INTO events(action,recording_id,shelf_id,levels) VALUES ('interaction',1,'3',2)")
    db.execute("INSERT INTO action_details(event_id,shelf_id,levels) VALUES (1,'3',2)")
    db.execute("INSERT INTO agent_sessions DEFAULT VALUES")
    db.execute("INSERT INTO agent_messages(session_id,role,content) VALUES (1,'assistant','ok')")
    review = {"observed": {"shelf_id": "3", "levels": 2}, "checks": {"shelf_id": {"verdict": "consistent"}},
              "verdict": "consistent", "evidence": []}
    db.execute("""INSERT INTO video_analyses
        (event_id, kind, model, status, description, finished_at, interaction_review)
        VALUES (1,'interaction','test','completed','ok',now(),%s)""", (Jsonb(review),))
    for bad in ("E3", "03", "2147483648", "0", " 3", -1, True, 1.5):
        db.execute("UPDATE agent_messages SET citations=%s", (Jsonb([{"shelf_id": bad}]),))
        with pytest.raises((psycopg.errors.CheckViolation, psycopg.errors.NumericValueOutOfRange)):
            run_migrations(settings)
        assert db.execute("SELECT shelf_id FROM events").fetchone() == ("3",)
        assert not db.execute("SELECT version FROM schema_migrations WHERE version LIKE '008%'").fetchall()
    citations = [{"shelf_id": "3", "event_id": 1}, {}, {"shelf_id": None}, {"shelf_id": 4}]
    db.execute("UPDATE agent_messages SET citations=%s", (Jsonb(citations),))
    run_migrations(settings)
    citations[0]["shelf_id"] = review["observed"]["shelf_id"] = 3
    assert db.execute("SELECT citations FROM agent_messages").fetchone() == (citations,)
    assert db.execute("SELECT interaction_review FROM video_analyses").fetchone() == (review,)
    assert db.execute("SELECT e.shelf_id,d.shelf_id FROM events e JOIN action_details d ON d.event_id=e.id").fetchone() == (3, 3)

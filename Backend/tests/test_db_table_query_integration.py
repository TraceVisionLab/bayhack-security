"""Generic table query API integration tests against a real PostgreSQL database.

Run inside the application container after migrations, e.g.:
    docker exec bayhack-backend python -m pytest tests/test_db_table_query_integration.py -q
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone
from urllib.parse import quote

import pytest

from app.main import app
from app.domain.validation import feature_to_pgvector

_TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")


def _suffix() -> str:
    return uuid.uuid4().hex[:8]


def _dt(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def client_and_pool():
    from fastapi.testclient import TestClient

    with TestClient(app) as client:
        yield client, app.state.pool


def _insert_parcel(pool, parcel_no: str) -> int:
    with pool.connection() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO parcels (parcel_no) VALUES (%s) RETURNING id",
                    (parcel_no,),
                )
                return cur.fetchone()[0]


def _delete_parcels(pool, prefix: str) -> None:
    with pool.connection() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute("DELETE FROM parcels WHERE parcel_no LIKE %s", (prefix + "%",))


def _get_table(client, table_name: str):
    return client.get(f"/api/v1/db/tables/{quote(table_name, safe='')}")


def test_query_all_rows_structure_and_order(client_and_pool):
    client, pool = client_and_pool
    prefix = f"dbq{_suffix()}-"
    ids = [_insert_parcel(pool, f"{prefix}P{i}") for i in range(3)]
    try:
        resp = _get_table(client, "parcels")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["table"] == "parcels"
        assert "created_at" in body["columns"]
        assert body["count"] == len(body["items"])
        mine = [it for it in body["items"] if it["parcel_no"].startswith(prefix)]
        assert [it["id"] for it in mine] == sorted(ids)
        for item in body["items"]:
            assert set(item.keys()) == set(body["columns"])
        assert _TS_RE.match(mine[0]["created_at"])
    finally:
        _delete_parcels(pool, prefix)


def test_empty_table_returns_columns(client_and_pool):
    client, pool = client_and_pool
    with pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DROP TABLE IF EXISTS db_query_probe_empty")
            cur.execute("CREATE TABLE db_query_probe_empty (id INT PRIMARY KEY, note TEXT)")
        conn.commit()
    try:
        resp = _get_table(client, "db_query_probe_empty")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["columns"] == ["id", "note"]
        assert body["items"] == []
        assert body["count"] == 0
    finally:
        with pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("DROP TABLE IF EXISTS db_query_probe_empty")
            conn.commit()


def test_unknown_table_rejected(client_and_pool):
    client, _pool = client_and_pool
    resp = _get_table(client, f"no_such_table_{_suffix()}")
    assert resp.status_code == 422, resp.text
    body = resp.json()
    assert body["code"] == "validation_error"
    assert body["details"][0]["field"] == "table_name"


@pytest.mark.parametrize(
    "bad_name",
    ["Parcels", "123parcels", "parcels; DROP TABLE parcels", "parcels--x", "parcels table"],
)
def test_invalid_and_injection_names_rejected(client_and_pool, bad_name):
    client, _pool = client_and_pool
    resp = _get_table(client, bad_name)
    assert resp.status_code == 422, resp.text
    assert resp.json()["code"] == "validation_error"
    assert resp.json()["details"][0]["field"] == "table_name"


def test_tables_intact_after_injection_attempts(client_and_pool):
    client, _pool = client_and_pool
    resp = _get_table(client, "parcels")
    assert resp.status_code == 200, resp.text


def test_migrations_table_excluded(client_and_pool):
    client, _pool = client_and_pool
    resp = _get_table(client, "schema_migrations")
    assert resp.status_code == 422, resp.text
    assert resp.json()["details"][0]["field"] == "table_name"


def test_feature_column_never_returned(client_and_pool):
    client, pool = client_and_pool
    human_id = f"DBQ{_suffix().upper()}"
    vec = [0.0] * 512
    vec[0] = 1.0
    with pool.connection() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO person_profiles (human_id, cover_path, first_seen_at) "
                    "VALUES (%s, NULL, %s) RETURNING id",
                    (human_id, _dt("2026-12-17T08:00:00Z")),
                )
                profile_id = cur.fetchone()[0]
                cur.execute(
                    "INSERT INTO person_templates (profile_id, slot, feature, captured_at, model_version) "
                    "VALUES (%s, 1, %s, %s, 'osnet_x0_5_msmt17')",
                    (profile_id, feature_to_pgvector(vec), _dt("2026-12-17T08:00:01Z")),
                )
    try:
        resp = _get_table(client, "person_templates")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert "feature" not in body["columns"]
        assert all("feature" not in item for item in body["items"])
        mine = [it for it in body["items"] if it["profile_id"] == profile_id]
        assert len(mine) == 1
        assert mine[0]["model_version"] == "osnet_x0_5_msmt17"
        assert _TS_RE.match(mine[0]["captured_at"])

        resp = _get_table(client, "person_profiles")
        assert resp.status_code == 200, resp.text
        person = [it for it in resp.json()["items"] if it["human_id"] == human_id]
        assert len(person) == 1
        assert person[0]["cover_path"] is None
        assert _TS_RE.match(person[0]["first_seen_at"])
    finally:
        with pool.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(
                        "DELETE FROM person_profiles WHERE human_id = %s", (human_id,)
                    )


def test_readonly_repeat_identical(client_and_pool):
    client, _pool = client_and_pool
    first = _get_table(client, "parcels")
    second = _get_table(client, "parcels")
    assert first.status_code == 200 and second.status_code == 200
    assert first.json() == second.json()

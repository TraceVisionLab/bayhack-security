import json
import subprocess
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import psycopg
import httpx
from fastapi.testclient import TestClient
from psycopg import sql
import pytest

from app.core.config import Settings, VideoConfig
from app.core.db import create_pool, ensure_database, run_migrations
from app.video_analysis import queue
from app.video_analysis.client import AnalysisError, Reply, infer
from app.main import create_app
from app.agent.tools import event_detail
from app.video_analysis.worker import process_one

CFG = VideoConfig(api_key="test-only", base_url="https://dashscope.aliyuncs.com/compatible-mode/v1")


@pytest.fixture(scope="module")
def database():
    settings = replace(Settings.from_env(), pg_database="review_" + uuid.uuid4().hex,
                       video_analysis_enabled=True, video=CFG)
    ensure_database(settings)
    try:
        run_migrations(settings)
        yield settings
    finally:
        with psycopg.connect(settings.conninfo("postgres"), autocommit=True) as db:
            db.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(settings.pg_database)))


@pytest.fixture
def pool(database):
    with create_pool(database) as pool:
        with pool.connection() as db:
            db.execute("DELETE FROM video_analyses")
        yield pool


def enqueue(pool):
    with pool.connection() as db:
        rec = db.execute("INSERT INTO recordings DEFAULT VALUES RETURNING id").fetchone()[0]
        event = db.execute("INSERT INTO events(action,recording_id) VALUES ('in',%s) RETURNING id",
                           (rec,)).fetchone()[0]
        db.execute("INSERT INTO video_analyses(event_id,kind,model) VALUES (%s,'description','qwen4-max')",
                   (event,))
        return event


def test_exclusive_recovery(pool):
    event = enqueue(pool)
    with ThreadPoolExecutor(2) as threads:
        claimed = list(threads.map(lambda name: queue.claim(pool, CFG, name), ["a", "b"]))
    old, = [job for job in claimed if job]
    assert queue.can_send(pool, old, CFG)
    assert queue.metrics(pool)["running"] == 1
    with pool.connection() as db:
        db.execute("UPDATE video_analyses SET lease_expires_at=now()")
    assert not queue.can_send(pool, old, CFG)
    new = queue.claim(pool, CFG, "new")
    assert new.attempt == 2 and new.event_id == event
    assert queue.finish(pool, old, CFG, 1, description="过期") is None
    assert queue.finish(pool, new, CFG, 2, description="新结果") == "completed"
    assert queue.finish(pool, old, CFG, 3, description="迟到") is None
    assert not queue.reset_failure(pool, event)
    with pool.connection() as db:
        assert db.execute("SELECT description FROM video_analyses").fetchone() == ("新结果",)


def test_reclaim_budget(pool):
    enqueue(pool)
    cfg = replace(CFG, max_attempts=1)
    queue.claim(pool, cfg, "a")
    with pool.connection() as db:
        db.execute("UPDATE video_analyses SET lease_expires_at=now()")
    assert queue.claim(pool, cfg, "b") is None
    assert queue.metrics(pool)["failed"] == 1


def test_retry_limit_and_reset(pool):
    event = enqueue(pool)
    error = AnalysisError("model_rate_limited", retryable=True, retry_after=60)
    for attempt in range(1, 4):
        job = queue.claim(pool, CFG, "a")
        assert job.attempt == attempt
        status = queue.finish(pool, job, CFG, 10, error=error)
        assert status == ("failed" if attempt == 3 else "pending")
        assert queue.claim(pool, CFG, "b") is None
        if attempt < 3:
            with pool.connection() as db:
                assert db.execute("SELECT next_attempt_at-updated_at >= interval '60 seconds' FROM video_analyses").fetchone()[0]
                db.execute("UPDATE video_analyses SET next_attempt_at=now()")
    with ThreadPoolExecutor(2) as threads:
        assert sum(threads.map(lambda n: queue.reset_failure(pool, event), range(2))) == 1
    job = queue.claim(pool, CFG, "a")
    assert job.attempt == 1
    assert queue.finish(pool, job, CFG, 2, error=AnalysisError("model_auth_failed")) == "failed"
    with pool.connection() as db:
        assert db.execute("SELECT attempts,error_code FROM video_analyses").fetchone() == (4, "model_auth_failed")


@pytest.mark.parametrize("code", [None, "model_timeout", "model_unavailable", "invalid_model_output"])
def test_worker_no_long_transaction(pool, database, tmp_path, code):
    event_id = enqueue(pool)
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=s=64x64:d=2",
                    tmp_path / "private.mp4"], check=True)
    with pool.connection() as db:
        db.execute("UPDATE recordings SET file_path='private.mp4' WHERE id="
                   "(SELECT recording_id FROM events WHERE id=%s)", (event_id,))
    settings = replace(database, media_root=str(tmp_path))

    async def fake(config, body):
        with pool.connection() as db:
            assert not db.execute("""SELECT 1 FROM pg_stat_activity WHERE datname=current_database()
                                   AND state='idle in transaction'""").fetchall()
        assert b"private.mp4" not in body
        if code == "invalid_model_output":
            return Reply("bad")
        if code:
            raise AnalysisError(code, retryable=True)
        return Reply(json.dumps({"description": "画面没有明显动作。"}), input_tokens=120)

    assert not process_one(pool, replace(settings, video_analysis_enabled=False), "worker")
    assert process_one(pool, settings, "worker", provider=fake)
    with pool.connection() as db:
        status, error, tokens = db.execute("SELECT status,error_code,input_tokens FROM video_analyses").fetchone()
        if code == "invalid_model_output":
            assert (status, error) == ("failed", code)
        elif code:
            assert status == "pending" and error is None
        else:
            assert (status, tokens) == ("completed", 120)


def test_missing_config_no_send(pool, database):
    enqueue(pool)
    assert process_one(pool, replace(database, video=VideoConfig()), "worker")
    with pool.connection() as db:
        assert db.execute("SELECT status,error_code FROM video_analyses").fetchone() == (
            "failed", "configuration_error")


@pytest.mark.parametrize("level, verdict", [(2, "inconsistent"), (3, "inconclusive")])
def test_interaction_end_to_end(pool, database, tmp_path, caplog, level, verdict):
    from test_api_integration import _manifest, _upload, _basis

    settings = replace(database, media_root=str(tmp_path))
    clip = tmp_path / "clip.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=128x128:d=10",
                    "-c:v", "libx264", clip], check=True)
    person = f"private-identifier-{level}"
    shelf, parcel = 987600 + level, f"000{level}"
    manifest = _manifest(human_id=person)
    manifest["action_detail"]["shelf_id"] = shelf
    manifest["recording"].update(
        started_at="2026-12-18T09:10:00.000Z", ended_at="2026-12-18T09:10:10.000Z",
        file_name="20261218T091000000Z_20261218T091010000Z.mp4")
    manifest["event"].update(started_at="2026-12-18T09:10:01.000Z", ended_at="2026-12-18T09:10:09.000Z")
    for i, image in enumerate(manifest["action_detail"]["images"]):
        image["captured_at"] = f"2026-12-18T09:10:0{2*i+1}.000Z"
        image["file_name"] = f"20261218T0910{2*i+1:02d}000Z.jpg"
    with TestClient(create_app(settings)) as client:
        profile = {
            "camera_id": "door-cam-1", "action": "in",
            "started_at": "2026-12-18T09:00:00.000Z", "ended_at": "2026-12-18T09:00:10.000Z",
            "captured_at": ["2026-12-18T09:00:01.000Z"], "features": [_basis(3)],
            "first_seen_at": "2026-12-18T09:00:01.000Z",
        }
        enrolled_resp = client.post("/api/v1/person-profiles", files={
            "profile": ("profile.json", json.dumps(profile), "application/json")
        })
        assert enrolled_resp.status_code == 201, enrolled_resp.text
        person = enrolled_resp.json()["human_id"]
        manifest["event"]["human_id"] = person
        assert client.post("/api/v1/parcels/scan-records", json={
            "client_record_id": f"fixture-{level}", "parcel_no": parcel, "record_type": "inbound",
            "pickup_code": "private-code", "shelf_id": shelf, "levels": 3,
            "occurred_at": "2026-12-18T09:02:00Z",
        }).status_code == 201
        response = _upload(client, manifest, clip.read_bytes())
        assert response.status_code == 201
        event = response.json()["event_id"]
        url = f"/api/v1/events/{event}"
        detail = client.get(url).json()
        assert detail["video_analysis"]["status"] == "pending"

        def snapshot():
            with pool.connection() as db:
                facts = [db.execute(f"SELECT * FROM {t} ORDER BY id").fetchall() for t in (
                    "events", "recordings", "action_details", "person_profiles", "parcels", "parcel_records")]
                agent = event_detail(db, event)
            data = client.post("/api/v1/parcels/lost-search", json={
                "parcel_no": parcel, "as_of": "2026-12-18T10:00:00Z",
            }).json()
            data.pop("generated_at")
            assert data["candidates"][0]["human_id"] == person
            files = [detail["recording"]["media_url"], *(f["image_url"] for f in detail["frames"])]
            return facts, agent, data, [client.get(f).content for f in files]

        before = snapshot()
        calls = []

        def handler(req):
            calls.append(req.url.host)
            content = json.loads(req.content)["messages"][0]["content"]
            assert content[0]["type"] == "video_url"
            assert all(value not in content[-1]["text"] for value in (
                person, str(shelf), "private-code", "door-cam-1", "recordings/"))
            raw = {
                "description": f"画面中一人伸手接触第{level}层纸箱后收回。",
                "target": "single", "visibility": "clear", "contact": "yes",
                "shelf_id": None, "shelf_basis": "unreadable", "levels": level,
                "level_basis": "bottom_count", "start_ms": 3250, "end_ms": 5250,
                "evidence": [{"start_ms": 3250, "end_ms": 5250, "note": "手接触纸箱。"}],
            }
            return httpx.Response(200, json={"choices": [{
                "finish_reason": "stop", "message": {"content": json.dumps(raw)}
            }]})

        async def fake(cfg, body):
            return await infer(cfg, body, transport=httpx.MockTransport(handler))

        old = queue.claim(pool, CFG, "crashed")
        assert old.event_id == event
        with pool.connection() as db:
            db.execute("UPDATE video_analyses SET lease_expires_at=now()")
        assert process_one(pool, settings, "restarted", provider=fake)
        assert snapshot() == before
        analysis = client.get(url).json()["video_analysis"]
        assert analysis["status"] == "completed" and analysis["error_code"] is None
        review = analysis["interaction_review"]
        assert review["verdict"] == verdict
        assert review["checks"]["shelf_id"]["verdict"] == "inconclusive"
        assert review["observed"]["levels"] == level and review["evidence"][0]["frame_indices"] == [3]
        assert not queue.reset_failure(pool, event)
        assert not process_one(pool, settings, "again", provider=fake)
        assert len(calls) == 1 and person not in caplog.text and CFG.api_key not in caplog.text
    with TestClient(create_app(replace(settings, video_analysis_enabled=False))) as client:
        assert client.get(url).json()["video_analysis"] == analysis
        assert client.get("/health").status_code == 200

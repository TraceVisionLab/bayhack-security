"""Short PostgreSQL transactions. No connections are held while processing media."""
from __future__ import annotations

import random
from dataclasses import dataclass
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb

from ..core.config import VideoConfig
from .client import AnalysisError, Reply
from .media import Media
from .observation import PROMPT_VERSION
from .review import POLICY_VERSION, Declaration


@dataclass(frozen=True)
class Job:
    event_id: int
    interaction: bool
    attempt: int
    token: UUID
    key: str
    declaration: Declaration


def claim(pool, cfg: VideoConfig, worker_id: str) -> Job | None:
    with pool.connection() as db:
        # Include expired executions in the attempt budget, even after a crash.
        db.execute("""
            WITH expired AS (
              SELECT event_id FROM video_analyses
              WHERE status='running' AND lease_expires_at <= now()
              ORDER BY lease_expires_at LIMIT 16 FOR UPDATE SKIP LOCKED
            )
            UPDATE video_analyses v SET
                status=CASE WHEN cycle_attempts >= %(max)s THEN 'failed' ELSE 'pending' END,
                error_code=CASE WHEN cycle_attempts >= %(max)s THEN 'lease_expired' END,
                finished_at=CASE WHEN cycle_attempts >= %(max)s THEN now() END,
                worker_id=NULL, lease_token=NULL, lease_expires_at=NULL,
                next_attempt_at=now(), updated_at=now()
            FROM expired WHERE v.event_id=expired.event_id
        """, {"max": cfg.max_attempts})
        token = uuid4()
        row = db.execute("""
            WITH candidate AS (
                SELECT event_id FROM video_analyses
                WHERE status='pending' AND next_attempt_at <= now()
                ORDER BY next_attempt_at,event_id LIMIT 1 FOR UPDATE SKIP LOCKED
            )
            UPDATE video_analyses v SET status='running',worker_id=%s,lease_token=%s,
                lease_expires_at=now()+%s * interval '1 second',started_at=now(),updated_at=now(),
                attempts=attempts+1,cycle_attempts=cycle_attempts+1,model=%s,
                prompt_version=%s,policy_version=%s
            FROM candidate WHERE v.event_id=candidate.event_id
            RETURNING v.event_id,v.kind,v.cycle_attempts
        """, (worker_id, token, cfg.lease_seconds, cfg.model, PROMPT_VERSION, POLICY_VERSION)).fetchone()
        if not row:
            return None
        event_id, kind, attempt = row
        key, *times = db.execute("""
            SELECT r.file_path,r.started_at,r.ended_at,e.started_at,e.ended_at,e.shelf_id,e.levels
            FROM events e JOIN recordings r ON r.id=e.recording_id WHERE e.id=%s
        """, (event_id,)).fetchone()
        frames = db.execute("""
            SELECT shelf_id,levels,image_path,captured_at FROM action_details WHERE event_id=%s ORDER BY id
        """, (event_id,)).fetchall()
        return Job(event_id, kind == "interaction", attempt, token, key,
                   Declaration.from_rows(*times, frames))


def can_send(pool, job: Job, cfg: VideoConfig) -> bool:
    with pool.connection() as db:
        return db.execute("""
            SELECT 1 FROM video_analyses WHERE event_id=%s AND status='running'
            AND lease_token=%s AND lease_expires_at > clock_timestamp()+%s * interval '1 second'
        """, (job.event_id, job.token, cfg.http_seconds)).fetchone() is not None


def finish(pool, job: Job, cfg: VideoConfig, elapsed_ms: int, *, description=None,
           review=None, error: AnalysisError | None = None, media: Media | None = None,
           reply: Reply | None = None) -> str | None:
    status = "completed"
    delay = 0
    if error:
        status = "failed"
        if error.retryable and job.attempt < cfg.max_attempts:
            status = "pending"
            delay = max(error.retry_after, (5 if job.attempt == 1 else 30) + random.random())
    sampling = None
    if media:
        sampling = Jsonb({"interval_ms": media.interval_ms, "frame_times_ms": media.timestamps,
                          "mode": "frames" if media.timestamps else "video"})
    with pool.connection() as db:
        cursor = db.execute("""
            UPDATE video_analyses SET status=%s, description=%s, interaction_review=%s,
                error_code=%s, elapsed_ms=%s, duration_ms=%s, sampling=%s,
                request_id=%s, model_version=%s, input_tokens=%s, output_tokens=%s,
                next_attempt_at=now()+%s * interval '1 second',
                finished_at=CASE WHEN %s THEN now() END, updated_at=now(),
                worker_id=NULL,lease_token=NULL,lease_expires_at=NULL
            WHERE event_id=%s AND status='running' AND lease_token=%s
            AND lease_expires_at > clock_timestamp()
        """, (
            status, description, Jsonb(review) if review else None,
            error.code if status == "failed" else None, elapsed_ms,
            media.duration_ms if media else None, sampling,
            reply.request_id if reply else None, reply.version if reply else None,
            reply.input_tokens if reply else None, reply.output_tokens if reply else None,
            delay, status != "pending", job.event_id, job.token,
        ))
        return status if cursor.rowcount else None


def reset_failure(pool, event_id: int) -> bool:
    with pool.connection() as db:
        return bool(db.execute("""
            UPDATE video_analyses SET status='pending',cycle_attempts=0,error_code=NULL,
                next_attempt_at=now(),updated_at=now(),started_at=NULL,finished_at=NULL,
                request_id=NULL,model_version=NULL,elapsed_ms=NULL,duration_ms=NULL,
                input_tokens=NULL,output_tokens=NULL,sampling=NULL
            WHERE event_id=%s AND status='failed'
        """, (event_id,)).rowcount)


def metrics(pool) -> dict:
    with pool.connection() as db:
        pending, running, failed, oldest = db.execute("""
            SELECT count(*) FILTER (WHERE status='pending'),
                   count(*) FILTER (WHERE status='running'),
                   count(*) FILTER (WHERE status='failed'),
                   extract(epoch FROM now()-min(created_at) FILTER (WHERE status='pending'))
            FROM video_analyses WHERE status <> 'completed'
        """).fetchone()
    return {"pending": pending, "running": running, "failed": failed, "oldest_seconds": int(oldest or 0)}

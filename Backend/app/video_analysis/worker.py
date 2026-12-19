"""Run with python -m app.video_analysis.worker inside the backend container."""
from __future__ import annotations

import argparse
import asyncio
import json
import signal
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import psycopg
from psycopg_pool import ConnectionPool

from ..core.config import Settings, VideoConfig
from . import queue
from .client import AnalysisError, infer
from .media import prepare
from .observation import parse_observation, prompt
from .review import compare


def _log(**fields):
    print(json.dumps(fields, separators=(",", ":")), flush=True)


def process_one(pool, settings: Settings, worker_id: str, *, provider=infer) -> bool:
    if not settings.video_analysis_enabled:
        return False
    cfg = settings.video
    # Invalid timings must not leave an unclaimable or immediately expired lease.
    scheduling = cfg if cfg.valid() else VideoConfig()
    job = queue.claim(pool, scheduling, worker_id)
    if not job:
        return False
    start = time.monotonic()
    media = reply = description = review = error = None
    try:
        if not cfg.valid():
            raise AnalysisError("configuration_error")
        media = prepare(
            cfg, settings.media_root, job.key, prompt(job.interaction),
            interaction=job.interaction, window=job.declaration.window,
            anchors=job.declaration.anchors,
        )
        if not queue.can_send(pool, job, cfg):
            raise AnalysisError("lease_expired", retryable=True)
        reply = asyncio.run(provider(cfg, media.body))
        data = parse_observation(reply.content, job.interaction, media.duration_ms)
        if job.interaction:
            review = compare(data, job.declaration, media, cfg.tolerance_ms)
        description = data["description"]
        if media.sparse:
            description = "画面为稀疏采样，可能遗漏短暂动作。" + description
    except AnalysisError as exc:
        error = exc
    except psycopg.Error:
        raise
    except Exception:
        # Neither decoder output nor model responses may appear in worker logs.
        error = AnalysisError("processing_error")

    elapsed = round((time.monotonic() - start) * 1000)
    status = queue.finish(
        pool, job, scheduling, elapsed, description=description, review=review,
        error=error, media=media, reply=reply,
    )
    _log(event_id=job.event_id, status=status or "stale", attempt=job.attempt,
         elapsed_ms=elapsed, error_code=error.code if error else None,
         verdict=review["verdict"] if review else None,
         input_tokens=reply.input_tokens if reply else None,
         output_tokens=reply.output_tokens if reply else None)
    return True


def _serve(pool, settings, stop, report):
    worker_id = str(uuid4())
    next_report = 0
    while not stop.is_set():
        try:
            if report and time.monotonic() >= next_report:
                _log(**queue.metrics(pool))
                next_report = time.monotonic() + 60
            if not process_one(pool, settings, worker_id):
                stop.wait(1)
        except psycopg.Error:
            _log(error_code="database_unavailable")
            stop.wait(5)


def main():
    parser = argparse.ArgumentParser(description="视频分析任务")
    parser.add_argument("--retry", type=int, metavar="EVENT_ID", help="仅重置失败任务")
    args = parser.parse_args()
    settings = Settings.from_env()
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    if args.retry is None and not settings.video_analysis_enabled:
        _log(status="disabled")
        stop.wait()
        return
    workers = settings.video.workers if settings.video.valid() else 1
    with ConnectionPool(settings.conninfo(), min_size=1, max_size=workers + 1,
                        timeout=5, open=True) as pool:
        if args.retry is not None:
            if not 0 < args.retry < 2**63 or not queue.reset_failure(pool, args.retry):
                parser.error("事件不存在或任务未失败")
            _log(event_id=args.retry, status="pending")
            return

        # Only the API process applies migrations.
        while not stop.is_set():
            try:
                with pool.connection() as db:
                    if db.execute("SELECT 1 FROM schema_migrations WHERE version=%s",
                                  ("005_video_analyses.sql",)).fetchone():
                        break
            except psycopg.Error:
                pass
            stop.wait(2)
        with ThreadPoolExecutor(max_workers=workers) as executor:
            futures = [executor.submit(_serve, pool, settings, stop, i == 0) for i in range(workers)]
            for future in futures:
                future.result()


if __name__ == "__main__":
    main()

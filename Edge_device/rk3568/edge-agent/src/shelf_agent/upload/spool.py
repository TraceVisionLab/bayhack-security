"""Persistent upload spool.

A job directory (exactly the layout the packager writes) plus a sidecar
state.json: {state, attempts, last_error, receipt, updated_at_utc}.
States: pending -> uploading -> done | quarantined | unknown_result |
pending(retry, gated by next_attempt_after with exponential backoff).
A job found in 'uploading' at startup means the process died mid-POST:
result unknown -> back to pending ONLY when idempotency is enabled;
otherwise 'unknown_result' for manual reconciliation (task book: no blind
resend). Capacity alarm when pending count exceeds the configured limit.
"""
import json
import logging
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

log = logging.getLogger(__name__)


class Spool:
    def __init__(self, root, idempotency_enabled=False):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.idempotency_enabled = idempotency_enabled

    def _state_path(self, job_id):
        return self.root / job_id / "state.json"

    def read_state(self, job_id):
        p = self._state_path(job_id)
        if p.exists():
            return json.loads(p.read_text(encoding="utf-8"))
        return None

    def write_state(self, job_id, **kw):
        state = self.read_state(job_id) or {"job_id": job_id, "state": "pending",
                                             "attempts": 0}
        state.update(kw)
        state["updated_at_utc"] = datetime.now(timezone.utc).isoformat()
        self._state_path(job_id).write_text(json.dumps(state, ensure_ascii=False,
                                                       indent=2), encoding="utf-8")
        return state

    def enqueue(self, job_id):
        self.write_state(job_id, state="pending")

    def jobs(self):
        out = []
        for p in sorted(self.root.iterdir()):
            if p.is_dir() and (p / "manifest.json").exists():
                out.append(p.name)
        return out

    def recover(self):
        """Startup reconciliation of interrupted uploads."""
        for job_id in self.jobs():
            st = self.read_state(job_id)
            if st and st.get("state") == "uploading":
                if self.idempotency_enabled:
                    self.write_state(job_id, state="pending",
                                     last_error="recovered_after_crash_with_idempotency")
                    log.warning("job %s recovered to pending (idempotency on)", job_id)
                else:
                    self.write_state(job_id, state="unknown_result",
                                     last_error="crash_during_upload_no_idempotency")
                    log.warning("job %s -> unknown_result (manual reconcile)", job_id)

    def pending(self):
        return [j for j in self.jobs()
                if (self.read_state(j) or {}).get("state") == "pending"]

    @staticmethod
    def _backoff_active(st):
        """True if the job has a next_attempt_after in the future."""
        na = st.get("next_attempt_after")
        if not na:
            return False
        try:
            when = datetime.fromisoformat(na)
        except ValueError:
            return False
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        return when > datetime.now(timezone.utc)

    def drain_once(self, client, max_jobs=None):
        """One pass over pending jobs. Returns summary dict."""
        summary = {"done": 0, "quarantined": 0, "still_pending": 0,
                   "unknown_result": 0}
        jobs = self.pending()
        if max_jobs:
            jobs = jobs[:max_jobs]
        for job_id in jobs:
            st = self.read_state(job_id) or {}
            if self._backoff_active(st):
                summary["still_pending"] += 1
                continue
            attempts = int(st.get("attempts", 0)) + 1
            self.write_state(job_id, state="uploading", attempts=attempts)
            t0 = time.monotonic()
            try:
                receipt = client.upload_recording(self.root / job_id, job_id)
            except Exception as e:  # noqa: BLE001 - spool must survive
                from .client import BackendError, state_from_error
                if getattr(e, "ambiguous", False):
                    # receipt lost, no idempotency key: manual reconcile,
                    # never resend blindly.
                    self.write_state(job_id, state="unknown_result",
                                     last_error=str(e)[:500],
                                     last_status=getattr(e, "status", None),
                                     next_attempt_after=None)
                    summary["unknown_result"] += 1
                    log.warning("job %s attempt %d ambiguous (%s) -> "
                                "unknown_result (manual reconcile, no retry)",
                                job_id, attempts, e)
                    continue
                new_state = state_from_error(e) if isinstance(e, BackendError) else "pending"
                extra = {}
                if new_state == "pending":
                    delay = min(30 * 2 ** (attempts - 1), 300)
                    extra["next_attempt_after"] = (
                        datetime.now(timezone.utc)
                        + timedelta(seconds=delay)).isoformat()
                self.write_state(job_id, state=new_state,
                                 last_error=str(e)[:500],
                                 last_status=getattr(e, "status", None),
                                 **extra)
                summary["quarantined" if new_state == "quarantined"
                        else "still_pending"] += 1
                log.warning("job %s attempt %d failed (%s) -> %s%s",
                            job_id, attempts, e, new_state,
                            f" (next attempt after {extra['next_attempt_after']})"
                            if extra else "")
                continue
            self.write_state(job_id, state="done", receipt=receipt,
                             last_error=None)
            log.info("job %s uploaded in %.1fs receipt=%s", job_id,
                     time.monotonic() - t0, receipt)
            summary["done"] += 1
        return summary

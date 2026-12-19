"""Backend client for the PROPOSED (v-next) edge API.

Paths (must match openapi-edge-proposal.yaml):
  POST /api/v1/person-profiles/exists   JSON  -> decision/human_id
  POST /api/v1/edge/recordings          multipart manifest + 2 file groups

This board NEVER calls POST /person-profiles (enrollment is Nano-only);
there is deliberately no such method here.

Failure policy (task book):
- exists: limited retries with backoff; on persistent failure the caller
  proceeds with human_id=None (event still uploaded).
- recordings: 201 -> done. 409/413/415/422 -> quarantined (no blind retry;
  needs adapter review). 502/503/504 -> stays queued for the
  spool worker with backoff (no idempotency key yet:
  Idempotency-Key is only sent when config enables it, after the server
  confirms support).
  Transport errors: ConnectTimeout/connection refused -> retryable (nothing
  sent); ReadTimeout/reset after connect -> ambiguous (spool marks
  unknown_result, never resent). See classify_transport_error().
"""
import json
import logging
import mimetypes
import time
from pathlib import Path

import requests

try:  # urllib3 is a hard dependency of requests; guard anyway
    from urllib3.exceptions import (ConnectTimeoutError as _U3ConnectTimeout,
                                    NewConnectionError as _U3NewConnection,
                                    ReadTimeoutError as _U3ReadTimeout)
except Exception:  # pragma: no cover
    _U3ConnectTimeout = _U3NewConnection = _U3ReadTimeout = ()

log = logging.getLogger(__name__)

# Upload timeout (connect, read) in seconds. The server can take >60s to
# answer after it has received the body, so the read timeout is long.
UPLOAD_TIMEOUT = (10, 300)


class BackendError(Exception):
    """ambiguous=True: the request may have reached the server (receipt
    lost); the caller must NOT resend (no idempotency key)."""

    def __init__(self, message, status=None, code=None, retryable=False,
                 ambiguous=False):
        super().__init__(message)
        self.status = status
        self.code = code
        self.retryable = retryable
        self.ambiguous = ambiguous


def _exc_chain(exc):
    """Yield exc and everything reachable via args/__cause__/__context__/
    .reason (requests wraps urllib3 errors inside MaxRetryError etc.)."""
    seen, stack = set(), [exc]
    while stack:
        e = stack.pop()
        if id(e) in seen or not isinstance(e, BaseException):
            continue
        seen.add(id(e))
        yield e
        stack.extend(a for a in getattr(e, "args", ()))
        stack.extend([e.__cause__, e.__context__, getattr(e, "reason", None)])


def classify_transport_error(exc):
    """Return (retryable, ambiguous) for a requests exception on upload.

    Classification (no idempotency key => a possibly-delivered body must
    never be blindly resent):
      * ConnectTimeout / NewConnectionError / connection refused/unreachable
        -> failed BEFORE anything was sent: retryable=True, ambiguous=False.
      * ReadTimeout ('Read timed out'), and any other ConnectionError /
        ChunkedEncodingError / Timeout (reset, aborted, remote closed, ...)
        -> body may have been delivered: retryable=False, ambiguous=True.
      * Any other RequestException (invalid URL, bad schema, ...)
        -> neither retryable nor ambiguous (nothing sent; needs a fix).
    """
    chain = list(_exc_chain(exc))
    text = " | ".join(str(e) for e in chain)
    before_send = (
        isinstance(exc, requests.exceptions.ConnectTimeout)
        or any(isinstance(e, (requests.exceptions.ConnectTimeout,
                              ConnectionRefusedError)) for e in chain)
        or (_U3ConnectTimeout and any(
            isinstance(e, (_U3ConnectTimeout, _U3NewConnection)) for e in chain))
        or "Failed to establish a new connection" in text
        or "Connection refused" in text
        or "Network is unreachable" in text
    )
    read_timeout = (
        isinstance(exc, requests.exceptions.ReadTimeout)
        or (_U3ReadTimeout and any(isinstance(e, _U3ReadTimeout) for e in chain))
        or "Read timed out" in text
    )
    if read_timeout:  # a read timeout implies the connect succeeded
        return False, True
    if before_send:
        return True, False
    if isinstance(exc, (requests.exceptions.ConnectionError,
                        requests.exceptions.ChunkedEncodingError,
                        requests.exceptions.Timeout)):
        return False, True
    return False, False


class EdgeClient:
    def __init__(self, base_url, timeout=10.0, idempotency_enabled=False):
        self.base = base_url.rstrip("/")
        self.timeout = timeout
        self.idempotency_enabled = idempotency_enabled
        self.session = requests.Session()

    # -- 查人 (only method this board may use for identity) -------------
    def exists(self, payload, retries=2, backoff_s=2.0):
        url = f"{self.base}/api/v1/person-profiles/exists"
        last = None
        for attempt in range(retries + 1):
            try:
                r = self.session.post(url, json=payload, timeout=self.timeout)
            except requests.RequestException as e:
                last = BackendError(f"exists transport error: {e}", retryable=True)
                if attempt < retries:
                    time.sleep(backoff_s * (attempt + 1))
                continue
            if r.status_code == 200:
                return self._parse_exists(r.json())
            code = self._code(r)
            retryable = r.status_code in (502, 503, 504)
            last = BackendError(f"exists HTTP {r.status_code} code={code}",
                                status=r.status_code, code=code,
                                retryable=retryable)
            if retryable and attempt < retries:
                time.sleep(backoff_s * (attempt + 1))
                continue
            break
        raise last

    @staticmethod
    def _parse_exists(data):
        if not isinstance(data, dict):
            raise BackendError("exists response not an object", retryable=False)
        decision = data.get("decision")
        exists = data.get("exists")
        human_id = data.get("human_id")
        metric = data.get("metric")
        if metric != "cosine" or decision not in (
                "matched", "no_match", "ambiguous", "insufficient_support"):
            raise BackendError(f"exists response invalid: {data!r}",
                               retryable=False)
        if exists is True:
            if decision != "matched" or not isinstance(human_id, str) or not human_id:
                raise BackendError(f"exists matched but bad payload: {data!r}",
                                   retryable=False)
        else:
            if decision == "matched" or human_id is not None:
                raise BackendError(f"exists unmatched but bad payload: {data!r}",
                                   retryable=False)
        return data

    # -- recording upload ------------------------------------------------
    def upload_recording(self, job_dir, job_id):
        job = Path(job_dir)
        manifest_bytes = (job / "manifest.json").read_bytes()
        files = []
        handles = []
        try:
            def add(field, path):
                fh = open(path, "rb")
                handles.append(fh)
                files.append((field, (path.name, fh,
                                       mimetypes.guess_type(path.name)[0]
                                       or "application/octet-stream")))
            add("manifest", job / "manifest.json")
            # rebuild manifest part with explicit content-type via tuple above
            files[0] = ("manifest", ("manifest.json",
                                     open(job / "manifest.json", "rb"),
                                     "application/json"))
            handles.append(files[0][1][1])
            for group, field in (("original", "original_files"),
                                 ("annotated", "annotated_files")):
                for sub in ("videos", "keyframes"):
                    d = job / group / sub
                    if d.exists():
                        for p in sorted(d.iterdir()):
                            if p.is_file():
                                add(field, p)
            headers = {}
            if self.idempotency_enabled:
                headers["Idempotency-Key"] = job_id
            r = self.session.post(f"{self.base}/api/v1/edge/recordings",
                                  files=files, headers=headers,
                                  timeout=UPLOAD_TIMEOUT)
        except requests.exceptions.RequestException as e:
            retryable, ambiguous = classify_transport_error(e)
            raise BackendError(f"upload transport error: {e}",
                               retryable=retryable, ambiguous=ambiguous)
        finally:
            for fh in handles:
                try:
                    fh.close()
                except Exception:
                    pass
        if r.status_code == 201:
            return r.json()
        code = self._code(r)
        retryable = r.status_code in (502, 503, 504)
        raise BackendError(f"upload HTTP {r.status_code} code={code}",
                           status=r.status_code, code=code,
                           retryable=retryable)

    @staticmethod
    def _code(resp):
        try:
            return resp.json().get("code")
        except Exception:
            return None


def state_from_error(err):
    """Map upload failure to spool state."""
    if isinstance(err, BackendError) and not err.retryable \
            and err.status in (409, 413, 415, 422):
        return "quarantined"
    return "pending"

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import httpx

from ..core.config import VideoConfig


class AnalysisError(Exception):
    def __init__(self, code: str, *, retryable: bool = False, retry_after: int = 0):
        super().__init__(code)
        self.code = code
        self.retryable = retryable
        self.retry_after = retry_after


@dataclass(frozen=True)
class Reply:
    content: str = field(repr=False)
    request_id: str | None = None
    version: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None


def _response_format(interaction: bool) -> dict:
    def obj(props):
        return {"type": "object", "properties": props, "required": list(props),
                "additionalProperties": False}

    def choices(*items):
        return {"type": "string", "enum": list(items)}

    text = {"type": "string"}
    ms = {"type": "integer"}
    nullable_int = {"type": ["integer", "null"]}
    fields = {"description": text}
    if interaction:
        fields.update({
            "target": choices("single", "ambiguous", "unknown"),
            "visibility": choices("clear", "partial", "unknown"),
            "contact": choices("yes", "no", "unknown"),
            "shelf_id": {"type": ["string", "null"]},
            "shelf_basis": choices("label", "unreadable"),
            "levels": nullable_int,
            "level_basis": choices("number", "bottom_count", "unknown"),
            "start_ms": nullable_int,
            "end_ms": nullable_int,
            "evidence": {"type": "array", "items": obj({
                "start_ms": ms, "end_ms": ms, "note": text,
            })},
        })
    return {"type": "json_schema", "json_schema": {
        "name": "video_observation", "strict": True, "schema": obj(fields),
    }}


def request_body(cfg: VideoConfig, prompt: str, visual: list[dict], *, interaction: bool = False) -> bytes:
    data = {
        "model": cfg.model, "stream": False, "enable_thinking": False,
        "max_completion_tokens": 1536, "response_format": _response_format(interaction),
        "messages": [{"role": "user", "content": [
            *visual, {"type": "text", "text": prompt},
        ]}],
    }
    body = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()
    if len(body) > cfg.request_bytes:
        raise AnalysisError("media_budget_exceeded")
    return body


def _retry_after(value: str) -> int:
    try:
        if value.isdecimal():
            return min(86400, int(value))
        delta = parsedate_to_datetime(value) - datetime.now(timezone.utc)
        return min(86400, max(0, int(delta.total_seconds()) + 1))
    except (TypeError, ValueError, OverflowError):
        return 0


def _identifier(value: object) -> str | None:
    if isinstance(value, str) and re.fullmatch(r"[\w.-]{1,128}", value):
        return value
    return None


def _tokens(value: object) -> int | None:
    return value if type(value) is int and 0 <= value < 2**31 else None


def _parse(raw: bytearray) -> Reply:
    try:
        result = json.loads(raw)
        choice = result["choices"][0]
        message = choice["message"]
        if choice.get("finish_reason") == "content_filter" or message.get("refusal"):
            raise AnalysisError("model_refused")
        if choice["finish_reason"] != "stop" or not isinstance(message["content"], str):
            raise ValueError
        usage = result.get("usage") or {}
        return Reply(
            message["content"], _identifier(result.get("id")),
            _identifier(result.get("model")), _tokens(usage.get("prompt_tokens")),
            _tokens(usage.get("completion_tokens")),
        )
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, RecursionError):
        raise AnalysisError("invalid_model_output") from None


async def _post(cfg: VideoConfig, body: bytes, transport: httpx.AsyncBaseTransport | None) -> Reply:
    async with httpx.AsyncClient(
        transport=transport, timeout=cfg.http_seconds, follow_redirects=False, trust_env=False,
    ) as client:
        async with client.stream(
            "POST", cfg.base_url + "/chat/completions", content=body,
            headers={"Authorization": f"Bearer {cfg.api_key}", "Content-Type": "application/json"},
        ) as response:
            status = response.status_code
            if status == 429 or status == 408 or status >= 500:
                code = {429: "model_rate_limited", 408: "model_timeout"}.get(status, "model_unavailable")
                raise AnalysisError(code, retryable=True,
                                    retry_after=_retry_after(response.headers.get("Retry-After", "")))
            if status in (401, 403):
                raise AnalysisError("model_auth_failed")
            if status != 200:
                raise AnalysisError("model_request_rejected")
            raw = bytearray()
            async for block in response.aiter_bytes():
                if len(raw) + len(block) > 256_000:
                    raise AnalysisError("invalid_model_output")
                raw.extend(block)
            return _parse(raw)


async def infer(cfg: VideoConfig, body: bytes, *, transport=None) -> Reply:
    if not cfg.valid():
        raise AnalysisError("configuration_error")
    if len(body) > cfg.request_bytes:
        raise AnalysisError("media_budget_exceeded")
    try:
        return await asyncio.wait_for(_post(cfg, body, transport), timeout=cfg.http_seconds)
    except (httpx.TimeoutException, asyncio.TimeoutError):
        raise AnalysisError("model_timeout", retryable=True) from None
    except httpx.HTTPError:
        raise AnalysisError("model_unavailable", retryable=True) from None

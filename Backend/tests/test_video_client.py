import asyncio
import json
from dataclasses import replace

import httpx
import pytest

from app.core.config import Settings, VideoConfig
from app.video_analysis.client import AnalysisError, infer, request_body

CONFIG = VideoConfig(api_key="test-secret", base_url="https://ws-test.cn-beijing.maas.aliyuncs.com/compatible-mode/v1")


def test_settings(monkeypatch):
    monkeypatch.delenv("VIDEO_ANALYSIS_ENABLED", raising=False)
    assert not Settings.from_env().video_analysis_enabled
    monkeypatch.setenv("VIDEO_ANALYSIS_ENABLED", "true")
    monkeypatch.setenv("QWEN_BASE_URL", CONFIG.base_url + "/")
    monkeypatch.setenv("DASHSCOPE_API_KEY", CONFIG.api_key)
    monkeypatch.setenv("VIDEO_ANALYSIS_FPS", "8")
    settings = Settings.from_env()
    assert settings.video_analysis_enabled and settings.video.fps == 8
    assert settings.video.valid() and CONFIG.api_key not in repr(settings)
    monkeypatch.setenv("VIDEO_HTTP_SECONDS", "bad")
    assert not Settings.from_env().video.valid()


@pytest.mark.parametrize("options", [
    {"api_key": ""}, {"base_url": "http://dashscope.aliyuncs.com/compatible-mode/v1"},
    {"base_url": CONFIG.base_url + "@example.org"}, {"model": "unknown"},
    {"lease_seconds": 90}, {"http_seconds": -1}, {"fps": 0}, {"workers": 0},
])
def test_bad_config(options):
    assert not replace(CONFIG, **options).valid()


def test_request_and_usage(caplog):
    def handler(request):
        assert str(request.url) == CONFIG.base_url + "/chat/completions"
        assert request.headers["authorization"] == "Bearer test-secret"
        data = json.loads(request.content)
        assert data["model"] == "qwen4-max" and data["stream"] is False
        output = data["response_format"]
        assert output["type"] == "json_schema" and output["json_schema"]["strict"]
        schema = output["json_schema"]["schema"]
        assert schema["required"] == ["description"] and not schema["additionalProperties"]
        assert "tools" not in data and "enable_search" not in data
        assert data["messages"][0]["content"][0] == visual
        assert request.extensions["timeout"]["read"] == 60
        assert b"test-secret" not in request.content
        return httpx.Response(200, json={
            "choices": [{"finish_reason": "stop", "message": {"content": "{}", "reasoning_content": "private"}}],
            "usage": {"prompt_tokens": 42}, "id": "req-123",
        })

    visual = {"type": "video_url", "video_url": {"url": "data:video/mp4;base64,AAAA"}, "fps": 4}
    body = request_body(CONFIG, "JSON", [visual])
    reply = asyncio.run(infer(CONFIG, body, transport=httpx.MockTransport(handler)))
    assert (reply.content, reply.input_tokens, reply.output_tokens) == ("{}", 42, None)
    assert reply.request_id == "req-123"
    assert all(s not in caplog.text for s in ("test-secret", "base64", "private"))


@pytest.mark.parametrize("status,code,retryable", [
    (401, "model_auth_failed", False), (429, "model_rate_limited", True),
    (503, "model_unavailable", True), (302, "model_request_rejected", False),
    (200, "invalid_model_output", False),
])
def test_http_failures(status, code, retryable):
    def handler(req):
        assert req.url.host == "ws-test.cn-beijing.maas.aliyuncs.com"
        return httpx.Response(status, headers={"Retry-After": "35", "Location": "https://example.org"},
                              content=b"secret")
    with pytest.raises(AnalysisError) as err:
        asyncio.run(infer(CONFIG, b"{}", transport=httpx.MockTransport(handler)))
    assert err.value.code == code and err.value.retryable == retryable
    if retryable:
        assert err.value.retry_after == 35


def test_interaction_schema_matches_prompt_and_evidence():
    from app.video_analysis.observation import prompt

    body = request_body(CONFIG, prompt(True), [], interaction=True)
    output = json.loads(body)["response_format"]
    assert output["type"] == "json_schema" and output["json_schema"]["strict"]
    schema = output["json_schema"]["schema"]
    template = json.loads(next(line for line in prompt(True).splitlines() if line.startswith("{")))
    assert set(schema["required"]) == set(schema["properties"]) == set(template)
    assert not schema["additionalProperties"]
    fields = schema["properties"]
    assert fields["levels"]["type"] == ["integer", "null"]
    assert fields["shelf_id"]["type"] == ["integer", "null"]
    evidence = fields["evidence"]["items"]
    assert not evidence["additionalProperties"]
    assert set(evidence["required"]) == {"note", "start_ms", "end_ms"}


def test_exact_request_budget():
    body = request_body(CONFIG, "视频 JSON", [])
    assert request_body(replace(CONFIG, request_bytes=len(body)), "视频 JSON", []) == body
    with pytest.raises(AnalysisError, match="media_budget_exceeded"):
        request_body(replace(CONFIG, request_bytes=len(body)-1), "视频 JSON", [])


def test_deadline_and_config():
    async def slow(req):
        await asyncio.sleep(10)
    with pytest.raises(AnalysisError, match="model_timeout"):
        asyncio.run(infer(replace(CONFIG, http_seconds=1), b"{}", transport=httpx.MockTransport(slow)))
    with pytest.raises(AnalysisError, match="configuration_error"):
        asyncio.run(infer(VideoConfig(), b"{}"))
    with pytest.raises(AnalysisError, match="media_budget_exceeded"):
        request_body(replace(CONFIG, request_bytes=20), "JSON", [])


@pytest.mark.parametrize("reason,code", [("content_filter", "model_refused"), ("length", "invalid_model_output")])
def test_nonstop(reason, code):
    def handler(req):
        return httpx.Response(200, json={"choices": [{"finish_reason": reason, "message": {"content": "{}"}}]})
    with pytest.raises(AnalysisError, match=code):
        asyncio.run(infer(CONFIG, b"{}", transport=httpx.MockTransport(handler)))

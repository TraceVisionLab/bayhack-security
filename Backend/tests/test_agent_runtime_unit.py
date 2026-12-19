"""Unit tests for the agent runtime adapters (no SDK, no database).

These run anywhere: ``app.agent.runtime`` and ``app.core.config`` only use the
standard library at import time.
"""

from __future__ import annotations

import threading

import pytest

from app.agent.runtime import (
    CitationMarkerParser,
    DeepSeekHarnessRuntime,
    FakeRuntime,
    RuntimeUnavailableError,
    TurnTrace,
    _notification_text,
)
from app.core.config import Settings


def test_marker_split_across_chunks():
    parser = CitationMarkerParser()
    visible1, markers1 = parser.feed("找到 1 条[[cite:event=21:")
    visible2, markers2 = parser.feed("detail=31]]，在 E3。")
    assert visible1 == "找到 1 条"
    assert markers1 == []
    assert markers2 == [(21, 31)]
    assert visible2 == "，在 E3。"
    assert parser.flush() == ""


def test_event_level_marker_and_flush():
    parser = CitationMarkerParser()
    visible, markers = parser.feed("看 [[cite:event=7]] 与 [[unclosed")
    assert markers == [(7, None)]
    assert visible == "看  与 "
    assert parser.flush() == "[[unclosed"


def test_trace_allowed_from_memory_and_file(tmp_path):
    path = tmp_path / "trace.jsonl"
    trace = TurnTrace(path)
    trace.record(21, None)
    trace.record(21, 31)
    assert trace.allowed(21)
    assert trace.allowed(21, 31)
    assert not trace.allowed(21, 32)
    assert not trace.allowed(22)
    fresh = TurnTrace(path)
    assert fresh.allowed(21, 31)
    assert fresh.allowed(21)


@pytest.fixture()
def clean_agent_env(monkeypatch):
    for name in (
        "DEEPSEEK_API_KEY",
        "DEEPSEEK_BASE_URL",
        "AGENT_PROVIDER",
        "AGENT_MODEL",
        "AGENT_PROFILE",
        "AGENT_DATA_ROOT",
        "AGENT_TURN_TIMEOUT_SECONDS",
        "AGENT_MAX_HISTORY_MESSAGES",
        "AGENT_MAX_HISTORY_CHARS",
    ):
        monkeypatch.delenv(name, raising=False)


def test_settings_defaults(clean_agent_env):
    settings = Settings.from_env()
    assert settings.deepseek_api_key == ""
    assert settings.agent_provider == "deepseek-official"
    assert settings.agent_model == "deepseek-flash"
    assert settings.agent_profile == "sdk"
    assert settings.agent_data_root == "/data/agent"
    assert settings.agent_turn_timeout_seconds == 180
    assert settings.agent_max_history_messages == 50
    assert settings.agent_max_history_chars == 60000


def test_settings_overrides(clean_agent_env, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test")
    monkeypatch.setenv("AGENT_MODEL", "deepseek-v4-pro")
    monkeypatch.setenv("AGENT_TURN_TIMEOUT_SECONDS", "45")
    settings = Settings.from_env()
    assert settings.deepseek_api_key == "sk-test"
    assert settings.agent_model == "deepseek-v4-pro"
    assert settings.agent_turn_timeout_seconds == 45


def test_deepseek_runtime_unavailable_without_key(tmp_path):
    settings = Settings(deepseek_api_key="", agent_data_root=str(tmp_path))
    runtime = DeepSeekHarnessRuntime(settings)
    assert runtime.is_available() is False
    with pytest.raises(RuntimeUnavailableError):
        runtime.ensure_ready()


def test_fake_runtime_records_and_emits():
    fake = FakeRuntime()
    emitted: list[str] = []
    result = fake.run_turn(
        [{"role": "user", "content": "旧问题"}],
        "新问题",
        {"shelf_id": 3},
        TurnTrace(),
        threading.Event(),
        emitted.append,
    )
    assert result == "已收到，这是测试回答。"
    assert emitted == ["已收到，这是测试回答。"]
    assert fake.calls[0]["user_message"] == "新问题"
    assert fake.calls[0]["history"] == [{"role": "user", "content": "旧问题"}]
    assert fake.calls[0]["scope"] == {"shelf_id": 3}


def _event(event_type: str, data: dict) -> dict:
    return {"payload": {"sessionId": "s", "event": {"type": event_type, "data": data}}}


@pytest.mark.parametrize(
    "event_type",
    ["system/message", "user/message", "request/header", "turn/start"],
)
def test_notification_text_ignores_non_assistant_events(event_type):
    # Real SDK 0.3.0rc2 events: system prompt / injected reminders carry
    # content blocks too and must not be streamed to the client.
    data = {"message": {"role": "system", "content": [{"type": "text", "text": "SECRET"}]}}
    assert _notification_text(_event(event_type, data)) == (None, False)
    assert _notification_text(
        _event(event_type, {"content": [{"type": "text", "text": "SECRET"}]})
    ) == (None, False)


def test_notification_text_reads_assistant_message_skipping_reasoning():
    data = {
        "turn": 1,
        "message": {
            "role": "assistant",
            "content": [
                {"type": "reasoning", "text": "thinking"},
                {"type": "text", "text": "你好"},
            ],
        },
    }
    assert _notification_text(_event("assistant/message", data)) == ("你好", False)


def test_numeric_shelf_intersection():
    import pytest
    from app.core.errors import ApiError
    from tools.mcp_servers.bayhack_readonly import _intersect, _parse_scope

    forced = _parse_scope({"shelf_id": 3})
    assert _intersect({"levels": 2}, forced) == {"shelf_id": 3, "levels": 2}
    assert _intersect({"shelf_id": 4}, forced) is None
    with pytest.raises(ApiError):
        _parse_scope({"shelf_id": "3"})

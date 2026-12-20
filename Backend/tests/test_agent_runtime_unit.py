"""Unit tests for the agent runtime adapters (no SDK, no database).

These run anywhere: ``app.agent.runtime`` and ``app.core.config`` only use the
standard library at import time.
"""

from __future__ import annotations

import threading

import pytest

from app.agent.runtime import (
    CitationMarker,
    CitationMarkerParser,
    DeepSeekHarnessRuntime,
    FakeRuntime,
    RuntimeUnavailableError,
    TurnTrace,
    _SYSTEM_INSTRUCTIONS,
    _notification_text,
)
from app.agent.parcel_precheck import (
    FALLBACK_TEXT,
    ParcelPrecheck,
    augment_message,
    candidate_tokens,
    is_lost_trace_request,
)
from app.core.config import Settings


def test_marker_split_across_chunks():
    parser = CitationMarkerParser()
    visible1, markers1 = parser.feed("找到 1 条[[cite:event=21:")
    visible2, markers2 = parser.feed("detail=31]]，在 E3。")
    assert visible1 == "找到 1 条"
    assert markers1 == []
    assert markers2 == [CitationMarker("event", 21, 31)]
    assert visible2 == "，在 E3。"
    assert parser.flush() == ""


def test_parcel_marker_split_across_chunks():
    parser = CitationMarkerParser()
    visible1, markers1 = parser.feed("包裹 SF0001 入库于 A3[[cite:par")
    visible2, markers2 = parser.feed("cel=SF0001]]，之后有人交互。")
    assert (visible1, markers1) == ("包裹 SF0001 入库于 A3", [])
    assert markers2 == [CitationMarker("parcel", parcel_no="SF0001")]
    assert visible2 == "，之后有人交互。"
    assert parser.flush() == ""


def test_mixed_markers_in_one_chunk():
    parser = CitationMarkerParser()
    visible, markers = parser.feed(
        "a [[cite:event=3]] b [[cite:parcel=SF-1]] c [[cite:event=4:detail=9]] d"
    )
    assert markers == [
        CitationMarker("event", 3, None),
        CitationMarker("parcel", parcel_no="SF-1"),
        CitationMarker("event", 4, 9),
    ]
    assert visible == "a  b  c  d"


def test_event_level_marker_and_flush():
    parser = CitationMarkerParser()
    visible, markers = parser.feed("看 [[cite:event=7]] 与 [[unclosed")
    assert markers == [CitationMarker("event", 7, None)]
    assert visible == "看  与 "
    assert parser.flush() == "[[unclosed"


def test_trace_allowed_from_memory_and_file(tmp_path):
    path = tmp_path / "trace.jsonl"
    trace = TurnTrace(path)
    trace.record(21, None)
    trace.record(21, 31)
    trace.record_parcel("SF0001")
    assert trace.allowed(21)
    assert trace.allowed(21, 31)
    assert not trace.allowed(21, 32)
    assert not trace.allowed(22)
    assert trace.allowed_parcel("SF0001")
    assert not trace.allowed_parcel("SF0002")
    fresh = TurnTrace(path)
    assert fresh.allowed(21, 31)
    assert fresh.allowed(21)
    assert fresh.allowed_parcel("SF0001")
    assert not fresh.allowed_parcel("SF0002")
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[-1] == '{"parcel_no":"SF0001"}'


def test_system_instructions_cover_parcel_tool():
    assert "mcp__bayhack__bayhack_parcel_lost_search" in _SYSTEM_INSTRUCTIONS
    assert "[[cite:parcel=" in _SYSTEM_INSTRUCTIONS
    assert "bayhack_list_events" in _SYSTEM_INSTRUCTIONS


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


def test_candidate_tokens_require_digit_and_dedupe():
    text = "单号 SF000123 和 000a10c9f1c123，还有 SF000123 与纯字母 abcdef 与短数字 12345"
    assert candidate_tokens(text) == ["SF000123", "000a10c9f1c123"]
    assert candidate_tokens("最近有哪些事件？") == []


def test_augment_message_noop_without_precheck():
    precheck = ParcelPrecheck()
    assert precheck.empty
    assert augment_message("快递单号 SF1 丢了", precheck) == "快递单号 SF1 丢了"


def test_augment_message_injects_summaries():
    precheck = ParcelPrecheck(
        summaries=[{"parcel_no": "SF000123", "conclusion": "candidates_found"}]
    )
    out = augment_message("快递单号 SF000123 丢了", precheck)
    assert out.startswith("快递单号 SF000123 丢了\n\n【服务端已预检（只读）】")
    assert '"parcel_no":"SF000123"' in out
    assert "不要再用事件列表去查包裹字段" in out


def test_gate_accepts_lost_parcel_requests():
    assert is_lost_trace_request("快递单号 000a10c9f1c123 丢了，帮我找找接触过它的人")
    assert is_lost_trace_request("这个包裹找不到，单号 SF000123")
    assert is_lost_trace_request("SF000123 丢件了，帮我追溯")


def test_gate_rejects_unrelated_requests():
    assert not is_lost_trace_request("最近有哪些人物活动？")
    assert not is_lost_trace_request("帮我写一首诗")
    assert not is_lost_trace_request("今天天气怎么样？")
    assert not is_lost_trace_request("快递单号 000a10c9f1c123 的取件码是什么？")
    assert not is_lost_trace_request("查一下最近的事件")


def test_gate_accepts_history_followup_only_with_reference():
    history = ["快递单号 000a10c9f1c123 丢了，帮我找找接触过它的人"]
    assert is_lost_trace_request("那这个人的录像呢？", history)
    assert not is_lost_trace_request("那这个人的录像呢？")
    assert not is_lost_trace_request("帮我写一首诗", history)
    assert FALLBACK_TEXT.startswith("抱歉，我只能处理快递丢失追溯")

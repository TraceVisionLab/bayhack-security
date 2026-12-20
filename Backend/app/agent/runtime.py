"""Agent runtime adapter: one narrow ``run_turn`` interface over DeepSeek Harness.

The real engine keeps a process-wide ``DeepSeekHarness`` instance and runs
turns serially; each turn uses a throwaway Harness session with the full
conversation replayed in the prompt, emits raw text chunks (which may still
contain citation markers) through a callback, and aborts via the callback
raising :class:`TurnCancelled` when the client disconnects.  Citation
marker parsing, trace verification and persistence live in the route layer;
this module only knows about the SDK, the prompt shape and the tool trace
file shared with the MCP subprocess.
"""

from __future__ import annotations

import json
import re
import sys
import threading
import uuid
from pathlib import Path
from typing import Callable, NamedTuple, Protocol

# ``event`` markers cite rows the event tools returned; ``parcel`` markers cite a
# parcel number the lost-search tool registered in the turn trace.
MARKER_RE = re.compile(r"\[\[cite:(?:event=(\d+)(?::detail=(\d+))?|parcel=([^\]]+))\]\]")


class CitationMarker(NamedTuple):
    kind: str  # "event" or "parcel"
    event_id: int | None = None
    action_detail_id: int | None = None
    parcel_no: str | None = None


class RuntimeUnavailableError(Exception):
    """Runtime cannot serve turns (not configured, SDK missing, init failed)."""


class TurnCancelled(Exception):
    """The client disconnected; callbacks raise this to stop generation."""


class TurnTrace:
    """Citable row keys fetched by tools during one turn.

    Records are kept in memory and, when ``path`` is set, appended as JSONL
    lines ``{"event_id":…, "action_detail_id":…|null}`` or
    ``{"parcel_no":…}``.  The MCP subprocess writes the same file, so
    :meth:`allowed` / :meth:`allowed_parcel` re-read it before answering.
    """

    def __init__(self, path: str | Path | None = None) -> None:
        self._path = Path(path) if path else None
        self._event_ids: set[int] = set()
        self._pairs: set[tuple[int, int]] = set()
        self._parcel_nos: set[str] = set()

    def _append(self, item: dict) -> None:
        if self._path is None:
            return
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(item, separators=(",", ":"), ensure_ascii=False) + "\n")
        except OSError:
            pass

    def record(self, event_id: int, action_detail_id: int | None = None) -> None:
        self._add(event_id, action_detail_id)
        self._append({"event_id": event_id, "action_detail_id": action_detail_id})

    def record_parcel(self, parcel_no: str) -> None:
        self._parcel_nos.add(parcel_no)
        self._append({"parcel_no": parcel_no})

    def _add(self, event_id: int, action_detail_id: int | None) -> None:
        self._event_ids.add(event_id)
        if action_detail_id is not None:
            self._pairs.add((event_id, action_detail_id))

    def _refresh_from_file(self) -> None:
        if self._path is None:
            return
        try:
            lines = self._path.read_text(encoding="utf-8").splitlines()
        except OSError:
            return
        for line in lines:
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if not isinstance(item, dict):
                continue
            parcel_no = item.get("parcel_no")
            if isinstance(parcel_no, str) and parcel_no:
                self._parcel_nos.add(parcel_no)
            if isinstance(item.get("event_id"), int):
                detail = item.get("action_detail_id")
                self._add(item["event_id"], detail if isinstance(detail, int) else None)

    def allowed(self, event_id: int, action_detail_id: int | None = None) -> bool:
        self._refresh_from_file()
        if action_detail_id is None:
            return event_id in self._event_ids
        return (event_id, action_detail_id) in self._pairs

    def allowed_parcel(self, parcel_no: str) -> bool:
        self._refresh_from_file()
        return parcel_no in self._parcel_nos


class CitationMarkerParser:
    """Split raw model text into visible text and complete citation markers.

    A trailing partial ``[[cite:…`` fragment stays buffered across chunks so
    markers split over SSE deltas still parse; :meth:`flush` releases any
    leftover buffer as visible text.
    """

    def __init__(self) -> None:
        self._buffer = ""

    def feed(self, chunk: str) -> tuple[str, list[CitationMarker]]:
        self._buffer += chunk
        markers: list[CitationMarker] = []
        visible: list[str] = []
        while True:
            match = MARKER_RE.search(self._buffer)
            if match is None:
                break
            visible.append(self._buffer[: match.start()])
            if match.group(3) is not None:
                markers.append(CitationMarker("parcel", parcel_no=match.group(3)))
            else:
                detail = match.group(2)
                markers.append(
                    CitationMarker("event", int(match.group(1)), int(detail) if detail else None)
                )
            self._buffer = self._buffer[match.end() :]
        hold_at = self._buffer.rfind("[[")
        if hold_at != -1 and "]]" not in self._buffer[hold_at:]:
            visible.append(self._buffer[:hold_at])
            self._buffer = self._buffer[hold_at:]
        else:
            visible.append(self._buffer)
            self._buffer = ""
        return "".join(visible), markers

    def flush(self) -> str:
        text, self._buffer = self._buffer, ""
        return text


Emit = Callable[[str], None]


class AgentRuntime(Protocol):
    def is_available(self) -> bool: ...

    def ensure_ready(self) -> None: ...

    def run_turn(
        self,
        history: list[dict],
        user_message: str,
        scope: dict | None,
        trace: TurnTrace,
        cancel: threading.Event,
        emit: Emit,
    ) -> str: ...


class FakeRuntime:
    """Deterministic in-memory runtime for tests (no SDK, no model)."""

    def __init__(self, responder: Callable | None = None) -> None:
        self.responder = responder
        self.calls: list[dict] = []

    def is_available(self) -> bool:
        return True

    def ensure_ready(self) -> None:
        return None

    def run_turn(self, history, user_message, scope, trace, cancel, emit) -> str:
        self.calls.append(
            {
                "history": list(history),
                "user_message": user_message,
                "scope": scope,
            }
        )
        if self.responder is not None:
            return self.responder(history, user_message, scope, trace, cancel, emit)
        emit("已收到，这是测试回答。")
        return "已收到，这是测试回答。"


_SYSTEM_INSTRUCTIONS = """你是安防事件追溯助手，只能基于工具实际返回的事件数据回答。

工具（全部只读，不要尝试任何其他工具）：
- mcp__bayhack__bayhack_list_events：按条件查事件列表（可带 human_id/action/camera_id/shelf_id/levels/recording_id/time_from/time_to/limit）
- mcp__bayhack__bayhack_event_detail：按 event_id 查事件详情（含关键帧列表）
- mcp__bayhack__bayhack_person：按 human_id 查人物档案
- mcp__bayhack__bayhack_parcel_lost_search：按快递单号查丢失追溯（返回入库锚点货架/层、时间窗、窗口内在该位置有过交互的人物及其事件时刻、未识别事件；单号未登记或从未入库时返回 error）

引用纪律：
- 每个事实陈述必须引用本轮工具实际查到的行。在对应句子后紧跟引用标记：
  事件级 [[cite:event=事件ID]]，关键帧级 [[cite:event=事件ID:detail=关键帧ID]]，
  快递丢失追溯级 [[cite:parcel=快递单号]]（单号原样填写，每个单号只引用一次）。
- 只引用工具返回过的行；查不到就直说「未查到符合条件的事件」并报明实际筛选条件，不要编造。
- 表中没有取件/包裹归属字段：只能陈述某人于某时在某货架第几层有一次交互事件，不得断言某人「拿走了某件物品」或认定「责任人」。
- 用户提到快递丢失、找不到包裹并给出单号时，必须先调用 bayhack_parcel_lost_search，再只陈述工具返回的入库位置、时间窗、在该位置有过交互的人物及其事件时刻，并用 [[cite:parcel=单号]] 引用；工具返回 error 时如实转述原因，不要引用该单号。
- human_id 为 null 表述为「未识别人物（事件 id 为 N）」，不得与任何已建档人物关联。
- 引用标记原样输出，不要写成其他形式，也不要在正文中复述标记。"""


def _notification_text(notification) -> tuple[str | None, bool]:
    """(text, is_incremental) extracted defensively from an SDK notification."""
    payload = getattr(notification, "payload", None)
    if payload is None and isinstance(notification, dict):
        payload = notification.get("payload")
    if not isinstance(payload, dict):
        return None, False
    event = payload.get("event")
    if not isinstance(event, dict):
        return None, False
    data = event.get("data") if isinstance(event.get("data"), dict) else {}
    event_type = str(event.get("type") or "")
    if "delta" in event_type:
        for key in ("delta", "text", "content"):
            value = data.get(key)
            if isinstance(value, str):
                return value, True
        return None, False
    # Only the assistant's own message carries answer text. system/user
    # messages (system prompt, injected reminders, the echoed prompt) also
    # have content blocks and must never reach the client.
    if event_type != "assistant/message":
        return None, False
    message = data.get("message") if isinstance(data.get("message"), dict) else data
    content = message.get("content")
    if isinstance(content, list):
        parts = [
            str(block.get("text") or "")
            for block in content
            if isinstance(block, dict) and block.get("type") == "text"
        ]
        return "".join(parts), False
    if isinstance(content, str):
        return content, False
    return None, False


class DeepSeekHarnessRuntime:
    """Serial, process-wide DeepSeek Harness engine with per-turn sessions."""

    def __init__(self, settings) -> None:
        self._settings = settings
        self._harness = None
        self._ready = False
        self._init_lock = threading.Lock()
        self._turn_lock = threading.Lock()
        root = Path(settings.agent_data_root)
        self._dsh_home = root / "dsh-home"
        self._workspace = root / "workspace"
        self._trace_path = root / "trace" / "current.jsonl"
        self._scope_path = root / "trace" / "current-scope.json"
        self._mcp_script = (
            Path(__file__).resolve().parents[2]
            / "tools"
            / "mcp_servers"
            / "bayhack_readonly.py"
        )

    # -- readiness ---------------------------------------------------------
    def is_available(self) -> bool:
        if not self._settings.deepseek_api_key or not self._settings.agent_model:
            return False
        try:
            import deepseek_harness  # noqa: F401
        except Exception:
            return False
        return True

    def ensure_ready(self) -> None:
        if self._ready:
            return
        with self._init_lock:
            if self._ready:
                return
            if not self._settings.deepseek_api_key or not self._settings.agent_model:
                raise RuntimeUnavailableError("deepseek model is not configured")
            try:
                from deepseek_harness import DeepSeekHarness
            except Exception as exc:
                raise RuntimeUnavailableError("deepseek-harness-sdk is unavailable") from exc
            try:
                for directory in (self._dsh_home, self._workspace, self._trace_path.parent):
                    directory.mkdir(parents=True, exist_ok=True)
                patch_path = self._write_mcp_config()
                settings = self._settings
                env = {
                    "DSH_PERMISSION_MODE": "read-only",
                    "AGENT_TOOL_TRACE": str(self._trace_path),
                    "AGENT_SCOPE_FILE": str(self._scope_path),
                }
                self._harness = DeepSeekHarness(
                    provider=settings.agent_provider,
                    model=settings.agent_model,
                    profile=settings.agent_profile,
                    cwd=str(self._workspace),
                    dsh_home=str(self._dsh_home),
                    env=env,
                    api_key=settings.deepseek_api_key,
                    base_url=settings.deepseek_base_url or None,
                    patches=(str(patch_path),),
                    request_timeout_seconds=float(settings.agent_turn_timeout_seconds),
                )
                self._harness.start()
                probe = self._harness.start_session(f"permission-probe-{uuid.uuid4().hex}").run(
                    "/permission read-only"
                )
                if getattr(probe, "finish_reason", None) == "error":
                    raise RuntimeUnavailableError("read-only permission preset rejected")
            except RuntimeUnavailableError:
                self._discard()
                raise
            except Exception as exc:
                self._discard()
                raise RuntimeUnavailableError("deepseek harness failed to start") from exc
            self._ready = True

    def _discard(self) -> None:
        if self._harness is not None:
            try:
                self._harness.close()
            except Exception:
                pass
            self._harness = None
        self._ready = False

    def _write_mcp_config(self) -> Path:
        """Register the read-only MCP server via a Cordis loader patch.

        Verified against deepseek-harness-sdk 0.3.0rc2 (live run, 2026-12-19):
        the runtime has no ``.mcp.json`` convention — MCP servers are
        connected by inserting ``@deepseek-ai/dsh-mcp-client`` into the
        profile, and the SDK exposes this as the ``patches`` config option
        (forwarded as ``--patch <file>``). The patch inserts one stdio
        client whose tools surface as ``mcp__bayhack__bayhack_*``.
        """
        settings = self._settings
        env = {
            "PGHOST": settings.pg_host,
            "PGPORT": str(settings.pg_port),
            "PGDATABASE": settings.pg_database,
            "PGUSER": settings.pg_user,
            "PGPASSWORD": settings.pg_password,
            "AGENT_TOOL_TRACE": str(self._trace_path),
            "AGENT_SCOPE_FILE": str(self._scope_path),
        }
        q = json.dumps  # JSON strings are valid YAML double-quoted scalars.

        def flow(mapping: dict) -> str:
            return "{" + ", ".join(f"{q(k)}: {q(v)}" for k, v in mapping.items()) + "}"

        lines = [
            "- insert:",
            "    - id: bayhack-readonly",
            "      name: '@deepseek-ai/dsh-mcp-client'",
            "      config:",
            "        serverName: bayhack",
            "        transport: stdio",
            f"        command: {q(sys.executable)}",
            f"        args: [{q(str(self._mcp_script))}]",
            f"        env: {flow(env)}",
            f"        cwd: {q(str(self._workspace))}",
            "        failOnStartupError: true",
            "",
        ]
        path = self._trace_path.parent / "bayhack-mcp.patch.yml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines), encoding="utf-8")
        return path

    # -- turn execution ----------------------------------------------------
    def _build_prompt(self, history: list[dict], user_message: str, scope: dict | None) -> str:
        settings = self._settings
        items = list(history)
        dropped = False
        if len(items) > settings.agent_max_history_messages:
            items = items[-settings.agent_max_history_messages :]
            dropped = True
        total = sum(len(str(item.get("content") or "")) for item in items)
        while items and total > settings.agent_max_history_chars:
            total -= len(str(items[0].get("content") or ""))
            items.pop(0)
            dropped = True
        lines = [_SYSTEM_INSTRUCTIONS]
        if scope:
            lines.append(
                "本轮限定范围（强制，工具结果不会超出此范围）："
                + json.dumps(scope, ensure_ascii=False)
            )
        if dropped:
            lines.append("（更早的历史已省略，不要提及省略本身。）")
        lines.append("对话历史：")
        for item in items:
            role = "用户" if item.get("role") == "user" else "助手"
            lines.append(f"{role}：{item.get('content') or ''}")
        lines.append(f"用户：{user_message}")
        lines.append("助手：")
        return "\n".join(lines)

    def run_turn(self, history, user_message, scope, trace, cancel, emit) -> str:
        self.ensure_ready()
        with self._turn_lock:
            try:
                self._scope_path.parent.mkdir(parents=True, exist_ok=True)
                self._scope_path.write_text(
                    json.dumps(scope or {}, ensure_ascii=False), encoding="utf-8"
                )
                self._trace_path.write_text("", encoding="utf-8")
            except OSError:
                pass
            prompt = self._build_prompt(history, user_message, scope)
            cumulative = ""

            def on_notification(notification: object) -> None:
                nonlocal cumulative
                if cancel.is_set():
                    raise TurnCancelled()
                text, is_delta = _notification_text(notification)
                if text is None:
                    return
                if is_delta:
                    cumulative += text
                    if text:
                        emit(text)
                    return
                if text.startswith(cumulative):
                    chunk = text[len(cumulative) :]
                    cumulative = text
                    if chunk:
                        emit(chunk)
                elif not cumulative:
                    cumulative = text
                    if text:
                        emit(text)

            session = self._harness.start_session(f"turn-{uuid.uuid4().hex}")
            try:
                result = session.run(prompt, on_notification=on_notification)
            except TurnCancelled:
                self._discard()
                raise
            except Exception as exc:
                self._discard()
                raise RuntimeError("agent runtime failed") from exc
            if cancel.is_set():
                self._discard()
                raise TurnCancelled()
            if getattr(result, "finish_reason", None) == "error":
                raise RuntimeError("agent runtime failed")
            final = getattr(result, "final_response", "") or cumulative
            if final:
                if final.startswith(cumulative):
                    remainder = final[len(cumulative) :]
                    if remainder:
                        emit(remainder)
                elif not cumulative:
                    emit(final)
            return final

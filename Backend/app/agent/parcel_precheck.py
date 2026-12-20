"""Deterministic lost-parcel precheck for one chat turn.

Whether the model calls ``bayhack_parcel_lost_search`` is its own choice, so a
question that names a parcel number could be answered from the event list
alone ("no parcel field, nothing found").  The chat route therefore resolves
parcel numbers in the user message itself, before the model runs:

* a number that is registered (or any number-like token next to a parcel
  keyword) is looked up with the same read-only logic as the tool;
* on success the result is registered in the turn trace (so the model's
  citations are accepted) and injected into the model prompt;
* on a registration error the error is injected so the model relays it, and
  nothing is registered, cited or attached.

The structured attachment for a successful lookup is kept so the route can
still deliver it when the model forgets the ``[[cite:parcel=…]]`` marker.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

from ..core.errors import ApiError
from ..domain.lost_trace import LostTrace, lost_trace
from . import tools as agent_tools

_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{4,98}[A-Za-z0-9]")
_KEYWORDS = ("快递", "单号", "运单", "包裹", "parcel", "Parcel", "PARCEL")
MAX_PARCELS = 3

# The dialogue agent is scoped to lost-parcel traces only.  Requests outside
# that scope never reach the model; the route streams this text instead.
FALLBACK_TEXT = (
    "抱歉，我只能处理快递丢失追溯。"
    "请提供快递单号并说明包裹丢失情况，我会为您查找入库位置、"
    "时间窗内接触过该包裹的人员及相关证据卡片。"
)

_LOST_KEYWORDS = (
    "丢失", "丢了", "丢件", "遗失", "找不到", "不见了", "失踪",
    "追溯", "接触过", "拿走", "取走", "碰过", "动过", "谁拿",
    "missing", "lost",
)
_REFERENCE_KEYWORDS = (
    "这个人", "该人物", "这位", "他的", "她的", "上面", "刚才",
    "还有", "其他", "录像", "视频", "关键帧", "详细", "展开", "当时",
)


@dataclass
class ParcelPrecheck:
    """Outcome of resolving the parcel numbers in one user message."""

    summaries: list[dict] = field(default_factory=list)
    # parcel_no -> lost_trace result for successful lookups (route projects it).
    traces: dict[str, LostTrace] = field(default_factory=dict)

    @property
    def empty(self) -> bool:
        return not self.summaries


def candidate_tokens(text: str) -> list[str]:
    """Distinct number-like tokens (must contain a digit), in message order."""
    seen: list[str] = []
    for match in _TOKEN.finditer(text):
        token = match.group(0)
        if any(ch.isdigit() for ch in token) and token not in seen:
            seen.append(token)
    return seen


def history_parcel_tokens(history_texts) -> list[str]:
    """Distinct candidate tokens across earlier user messages, in order."""
    tokens: list[str] = []
    for text in history_texts:
        for token in candidate_tokens(text):
            if token not in tokens:
                tokens.append(token)
    return tokens


def is_lost_trace_request(user_message: str, history_texts=()) -> bool:
    """Scope gate: only lost-parcel traces (or follow-ups to one) are allowed.

    A direct request names a parcel-like token together with a lost/trace
    keyword.  A follow-up names no number but refers to a parcel already
    mentioned in this conversation ("那这个人的录像呢？").
    """
    if candidate_tokens(user_message) and (
        any(word in user_message for word in _LOST_KEYWORDS)
        or any(word in user_message.lower() for word in _LOST_KEYWORDS)
    ):
        return True
    return bool(history_parcel_tokens(history_texts)) and any(
        word in user_message for word in _REFERENCE_KEYWORDS
    )


def _registered(conn, tokens: list[str]) -> list[str]:
    if not tokens:
        return []
    with conn.cursor() as cur:
        cur.execute("SELECT parcel_no FROM parcels WHERE parcel_no = ANY(%s)", (tokens,))
        found = {row[0] for row in cur.fetchall()}
    return [token for token in tokens if token in found]


def run_precheck(conn, trace, user_message: str) -> ParcelPrecheck:
    """Look up parcel numbers in ``user_message``; registers successes in ``trace``."""
    result = ParcelPrecheck()
    tokens = candidate_tokens(user_message)
    if not tokens:
        return result
    targets = _registered(conn, tokens)[:MAX_PARCELS]
    if not targets and any(word in user_message for word in _KEYWORDS):
        # Unregistered number next to a parcel keyword: surface the error.
        targets = tokens[:1]
    as_of = datetime.now(timezone.utc)
    for parcel_no in targets:
        summary = agent_tools.parcel_lost_search(conn, parcel_no, as_of)
        result.summaries.append(summary)
        if "error" in summary:
            summary.setdefault("parcel_no", parcel_no)
            continue
        try:
            result.traces[parcel_no] = lost_trace(conn, parcel_no, as_of)
        except ApiError:
            continue
        trace.record_parcel(parcel_no)
        for person in summary["persons"]:
            for event in person["events"]:
                trace.record(event["event_id"], None)
        for event in summary["unknown_events"]:
            trace.record(event["event_id"], None)
    return result


def augment_message(user_message: str, precheck: ParcelPrecheck) -> str:
    """Append the precheck results to the model-visible user message."""
    if precheck.empty:
        return user_message
    blocks = [
        "",
        "",
        "【服务端已预检（只读）】系统已对上述消息中的快递单号执行 bayhack_parcel_lost_search，"
        "以下是该工具的真实返回。请直接据此作答，不要再用事件列表去查包裹字段，"
        "也不要说「没有快递单号字段」。",
        "- 成功结果：只陈述其中的入库位置、时间窗、在该位置有过交互的人物及其事件时刻、未识别事件，"
        "并按 [[cite:parcel=单号]] 引用该单号（每个单号一次），事件用 [[cite:event=事件ID]] 引用；"
        "必须附上 note 的免责含义，不得断言某人取走了包裹。",
        "- 含 error 的结果：如实转述 message 的原因，不要引用该单号。",
    ]
    for summary in precheck.summaries:
        blocks.append(json.dumps(summary, ensure_ascii=False, separators=(",", ":")))
    return user_message + "\n".join(blocks)

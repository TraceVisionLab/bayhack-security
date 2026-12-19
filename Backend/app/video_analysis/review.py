from __future__ import annotations

from dataclasses import dataclass

from ..domain.derive import duration_ms, parse_captured_at
from .media import Media

POLICY_VERSION = "2"
YES, NO, UNKNOWN = "consistent", "inconsistent", "inconclusive"


@dataclass(frozen=True)
class Declaration:
    duration: int | None
    window: tuple[int, int] | None
    shelf_id: str | None
    levels: int | None
    anchors: list[int]

    @classmethod
    def from_rows(cls, recording_start, recording_end, start, end, shelf_id, levels, frames):
        duration = duration_ms(recording_start, recording_end)
        left, right = duration_ms(recording_start, start), duration_ms(recording_start, end)
        window = (left, right) if left is not None and right is not None else None
        # Event-level columns are authoritative; historical rows whose event
        # columns are empty fall back to the first action-detail row.
        if shelf_id is None and frames:
            shelf_id = frames[0][0]
        if levels is None and frames:
            levels = frames[0][1]
        if levels == -1:  # unknown level cannot be compared with an observation
            levels = None
        offsets = [
            duration_ms(recording_start,
                        (row[3] if len(row) > 3 else None) or parse_captured_at(row[2]))
            for row in frames
        ]
        valid = (len(frames) <= 5 and duration is not None
                 and all(t is not None and 0 <= t <= duration for t in offsets)
                 and offsets == sorted(set(offsets)))
        return cls(duration, window, shelf_id, levels, offsets if valid else [])


def _check(verdict, reason):
    return {"verdict": verdict, "reason": reason}


def _location(expected, seen, label):
    if expected is None or seen is None:
        return _check(UNKNOWN, f"{label}缺少可核对的声明或清晰画面。")
    if expected == seen:
        return _check(YES, f"画面中的{label}与声明一致。")
    return _check(NO, f"{label}上报为 {expected}，画面观察为 {seen}。")


def compare(data: dict, claim: Declaration, media: Media, tolerance_ms: int) -> dict:
    interval = media.interval_at(claim.window)
    tolerance = max(tolerance_ms, min(interval, 1000))
    aligned = bool(claim.window and claim.duration is not None
                   and abs(claim.duration - media.duration_ms) <= tolerance
                   and 0 <= claim.window[0] <= claim.window[1] <= media.duration_ms)
    unique = data["target"] == "single" and data["visibility"] != "unknown"
    contact = data["contact"] if unique else "unknown"
    if not aligned:
        if contact == "no":
            contact = "unknown"
        action = _check(UNKNOWN, "录像与上报时间无法对齐，无法确认是该次动作。")
    elif contact == "yes":
        action = _check(YES, "可见手接触货架或架上物品。")
    elif (contact == "no" and data["visibility"] == "clear" and interval <= 1000 and any(
              part["start_ms"] <= claim.window[0] and part["end_ms"] >= claim.window[1]
              for part in data["evidence"])):
        action = _check(NO, "上报窗口全程可见，双手远离货架。")
    else:
        contact = "unknown"
        action = _check(UNKNOWN, "目标或动作无法确定，缺少连续的可见依据。")

    start = data["start_ms"] if contact == "yes" else None
    end = data["end_ms"] if contact == "yes" else None
    timing = _check(UNKNOWN, "时间轴、交互区间或采样不足以核对。")
    if aligned and start is not None:
        left, right = claim.window
        gap = max(left - end, start - right)
        if gap <= 0:
            timing = _check(YES, "接触与上报时间窗重合。")
        elif (gap > tolerance and data["visibility"] == "clear"
              and media.interval_at((min(left, start), max(right, end))) <= 1000):
            timing = _check(NO, "唯一可见的接触发生在上报时间窗之外。")

    shelf = data["shelf_id"] if start is not None else None
    level = data["levels"] if start is not None else None
    # Counting from the bottom needs the entire stack in view. A printed
    # numeric label can still be read when another part of the view is blocked.
    obscured_count = (level is not None and data["level_basis"] == "bottom_count"
                      and data["visibility"] != "clear")
    if obscured_count:
        level = None
    checks = {
        "action": action, "time_window": timing,
        "shelf_id": _location(claim.shelf_id, shelf, "货架编号") if aligned else action,
        "levels": _location(claim.levels, level, "层号") if aligned else action,
    }
    if aligned and obscured_count:
        checks["levels"] = _check(UNKNOWN, "画面仅部分可见，无法从底部连续数清层号。")
    verdicts = {item["verdict"] for item in checks.values()}
    verdict = NO if NO in verdicts else YES if verdicts == {YES} else UNKNOWN
    evidence = [
        {**part, "frame_indices": [
            i for i, t in enumerate(claim.anchors, 1)
            if aligned and part["start_ms"] <= t <= part["end_ms"]
        ]}
        for part in data["evidence"]
    ]
    return {
        "verdict": verdict, "checks": checks, "evidence": evidence,
        "observed": {"contact": contact, "shelf_id": shelf, "levels": level,
                     "start_ms": start, "end_ms": end},
    }

"""Pure multi-template ReID scoring for door and shelf cameras.

No database or FastAPI imports: callers pass the full gallery
(human_id -> template vectors, one model version) and receive a decision.
All probe/template vectors are L2-normalized here defensively, so cosine
similarity is a plain dot product.
"""

from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime

Gallery = dict[str, list[list[float]]]


@dataclass(frozen=True)
class Decision:
    decision: str  # matched | no_match | ambiguous | insufficient_support
    human_id: str | None
    similarity: float | None

    @property
    def exists(self) -> bool:
        return self.decision == "matched" and self.human_id is not None


def _norm(vector: list[float]) -> list[float]:
    length = math.sqrt(sum(v * v for v in vector))
    if length == 0.0 or not math.isfinite(length):
        return list(vector)
    return [v / length for v in vector]


def cosine(a: list[float], b: list[float]) -> float:
    na, nb = _norm(a), _norm(b)
    value = sum(x * y for x, y in zip(na, nb))
    return max(-1.0, min(1.0, value))


def median(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2 == 1:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def row_scores(probe: list[float], gallery: Gallery) -> dict[str, float]:
    """Per-profile score for one probe row: mean of top-3 template cosines."""
    scores: dict[str, float] = {}
    for human_id, templates in gallery.items():
        if not templates:
            continue
        sims = sorted((cosine(probe, t) for t in templates), reverse=True)
        top = sims[:3]
        scores[human_id] = sum(top) / len(top)
    return scores


class OccupancyRegistry:
    """Process-local same-camera identity occupancy (door rule only).

    A matched door window reserves its human_id for the camera for
    ``ttl_seconds`` (monotonic clock, injectable for tests). Restarting the
    process clears all reservations; the deployment is a single uvicorn
    process, which this in-process state assumes.
    """

    def __init__(self, ttl_seconds: float = 600.0, clock=time.monotonic):
        self._ttl = float(ttl_seconds)
        self._clock = clock
        self._lock = threading.Lock()
        # camera_id -> list of (human_id, window_start, window_end, expiry_mono)
        self._entries: dict[str, list[tuple[str, datetime, datetime, float]]] = {}

    def _prune_locked(self, camera_id: str, now: float) -> list:
        entries = [e for e in self._entries.get(camera_id, []) if e[3] > now]
        if entries:
            self._entries[camera_id] = entries
        else:
            self._entries.pop(camera_id, None)
        return entries

    def bind(
        self, camera_id: str, human_id: str, started_at: datetime, ended_at: datetime
    ) -> None:
        now = self._clock()
        with self._lock:
            entries = self._prune_locked(camera_id, now)
            entries.append((human_id, started_at, ended_at, now + self._ttl))
            self._entries[camera_id] = entries

    def conflicts(
        self, camera_id: str, human_id: str, started_at: datetime, ended_at: datetime
    ) -> bool:
        now = self._clock()
        with self._lock:
            entries = self._prune_locked(camera_id, now)
        for other_human, w_start, w_end, _expiry in entries:
            if other_human == human_id:
                continue
            overlap = (min(ended_at, w_end) - max(started_at, w_start)).total_seconds()
            if overlap > 0.1:
                return True
        return False


@dataclass
class _ShelfState:
    bound: str | None = None
    streak_human: str | None = None
    streak_scores: list[float] = field(default_factory=list)
    last_support_at: datetime | None = None
    bound_scores: list[float] = field(default_factory=list)
    counter_human: str | None = None
    counter: int = 0


def door_decide(
    probe_rows: list[list[float]],
    gallery: Gallery,
    thresholds: dict,
    *,
    occupancy: OccupancyRegistry | None = None,
    camera_id: str | None = None,
    started_at: datetime | None = None,
    ended_at: datetime | None = None,
) -> Decision:
    if not gallery or not probe_rows:
        return Decision("no_match", None, None)
    per_row = [row_scores(row, gallery) for row in probe_rows]
    totals: dict[str, float] = {}
    for human_id in gallery:
        values = [scores[human_id] for scores in per_row if human_id in scores]
        med = median(values)
        if med is not None:
            totals[human_id] = med
    if not totals:
        return Decision("no_match", None, None)
    ranked = sorted(totals.items(), key=lambda kv: (-kv[1], kv[0]))
    best_human, best_score = ranked[0]
    second_score = ranked[1][1] if len(ranked) > 1 else -1.0

    if best_score < thresholds["no_match_below"]:
        return Decision("no_match", None, best_score)

    support_rows = sum(
        1 for scores in per_row if scores.get(best_human, -2.0) >= thresholds["support_score"]
    )
    if (
        len(probe_rows) < thresholds["min_support_frames"]
        or support_rows < thresholds["min_support_frames"]
    ):
        return Decision("insufficient_support", None, best_score)

    if best_score >= thresholds["best_score"] and best_score - second_score >= thresholds["margin"]:
        if (
            occupancy is not None
            and camera_id is not None
            and started_at is not None
            and ended_at is not None
            and occupancy.conflicts(camera_id, best_human, started_at, ended_at)
        ):
            return Decision("ambiguous", None, best_score)
        return Decision("matched", best_human, best_score)
    return Decision("ambiguous", None, best_score)


def shelf_decide(
    target_rows: list[list[float]],
    times: list[datetime],
    peers_rows: list[list[list[float] | None]],
    gallery: Gallery,
    thresholds: dict,
) -> Decision:
    if not gallery or not target_rows:
        return Decision("no_match", None, None)
    match_score = thresholds["match_score"]
    margin = thresholds["margin"]
    hold_score = thresholds["hold_score"]
    min_bound = thresholds["min_bound_observations"]
    min_coverage = thresholds["min_coverage"]

    state = _ShelfState()
    total_assigned = 0
    contested = 0

    for index, moment in enumerate(times):
        target_scores = row_scores(target_rows[index], gallery)
        peer_scores = [
            row_scores(track[index], gallery) if track[index] is not None else None
            for track in peers_rows
        ]
        ranked = sorted(target_scores.items(), key=lambda kv: (-kv[1], kv[0]))
        assigned: str | None = None
        assigned_score: float | None = None
        if ranked:
            best_human, best_score = ranked[0]
            second = ranked[1][1] if len(ranked) > 1 else -1.0
            if best_score >= match_score and best_score - second >= margin:
                blocked = any(
                    ps is not None and ps.get(best_human, -2.0) > best_score - margin
                    for ps in peer_scores
                )
                if blocked:
                    contested += 1
                else:
                    assigned, assigned_score = best_human, best_score
                    total_assigned += 1
            elif best_score >= match_score:
                contested += 1

        consecutive = (
            state.last_support_at is None
            or (moment - state.last_support_at).total_seconds() <= 1.0
        )

        if state.bound is not None:
            if assigned == state.bound:
                state.bound_scores.append(assigned_score)  # type: ignore[arg-type]
                state.counter = 0
                state.counter_human = None
                state.last_support_at = moment
            elif assigned is not None:
                if consecutive and state.counter_human == assigned:
                    state.counter += 1
                else:
                    state.counter_human = assigned
                    state.counter = 1
                state.last_support_at = moment
                if state.counter >= 3:
                    # Three consecutive counter-observations unbind.
                    state.bound = None
                    state.bound_scores = []
                    state.streak_human = assigned
                    state.streak_scores = [assigned_score]  # type: ignore[list-item]
                    state.counter = 0
                    state.counter_human = None
            elif target_scores.get(state.bound, -2.0) >= hold_score:
                state.bound_scores.append(target_scores[state.bound])
        else:
            if assigned is not None:
                if consecutive and state.streak_human == assigned:
                    state.streak_scores.append(assigned_score)  # type: ignore[arg-type]
                else:
                    state.streak_human = assigned
                    state.streak_scores = [assigned_score]  # type: ignore[list-item]
                state.last_support_at = moment
                if len(state.streak_scores) >= min_bound:
                    state.bound = state.streak_human
                    state.bound_scores = list(state.streak_scores)
            else:
                state.streak_human = None
                state.streak_scores = []

    if (
        state.bound is not None
        and len(state.bound_scores) >= min_bound
        and len(state.bound_scores) / len(times) >= min_coverage
    ):
        return Decision("matched", state.bound, median(state.bound_scores))
    if contested > 0 and total_assigned == 0:
        return Decision("ambiguous", None, None)
    if total_assigned > 0:
        return Decision("insufficient_support", None, None)
    if contested > 0:
        return Decision("ambiguous", None, None)
    return Decision("no_match", None, None)

"""Lost-parcel person timeline shared by the Agent tool and the chat route.

``lost_trace`` is read-only and mirrors the ``POST /parcels/lost-search``
anchor and window semantics (latest inbound before ``as_of``, window
truncated by the next outbound) but returns what the conversation UI needs:
one entry per ``human_id`` with its events in chronological order plus a
stable icon pick, and every unidentified event merged into a single entry.
The result keeps row keys (``event_id``, ``action_detail_id``,
``recording_id``), storage keys and raw timestamps so each caller projects
it its own way: the MCP tool strips paths and URLs, the route derives media
URLs with :mod:`app.domain.derive`.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import datetime, timezone

from ..core.errors import ApiError
from .derive import availability

NOTE = "候选人仅表示在锚点货架/层数与时间窗内有过交互的已知人物，不证明其取走目标包裹。"

_EFF_SHELF = (
    "COALESCE(e.shelf_id, (SELECT d.shelf_id FROM action_details d "
    "WHERE d.event_id = e.id ORDER BY d.id LIMIT 1))"
)
_EFF_LEVELS = (
    "COALESCE(e.levels, (SELECT d.levels FROM action_details d "
    "WHERE d.event_id = e.id ORDER BY d.id LIMIT 1))"
)
_EVENT_QUERY = (
    "SELECT e.id, e.human_id, e.action, e.camera_id, e.started_at, e.recording_id, "
    f"{_EFF_SHELF}, {_EFF_LEVELS}, r.started_at, r.file_path, p.cover_path "
    "FROM events e "
    "LEFT JOIN recordings r ON r.id = e.recording_id "
    "LEFT JOIN person_profiles p ON p.human_id = e.human_id "
    "WHERE e.action = 'interaction' AND e.started_at >= %s AND e.started_at < %s "
    f"AND {_EFF_SHELF} = %s AND {_EFF_LEVELS} = %s "
    "ORDER BY e.started_at ASC, e.id ASC"
)


@dataclass(frozen=True)
class TraceIcon:
    """Which image stands for an entry: ``frame``, ``cover`` or ``none``."""

    source: str
    event_id: int | None = None
    action_detail_id: int | None = None
    image_path: str | None = None


@dataclass(frozen=True)
class TraceEvent:
    event_id: int
    action: str
    started_at: datetime | None
    recording_id: int
    recording_started_at: datetime | None
    recording_file_path: str | None
    camera_id: str | None
    shelf_id: int | None
    levels: int | None
    thumbnail_action_detail_id: int | None
    thumbnail_image_path: str | None


@dataclass(frozen=True)
class TraceEntry:
    """One identified person, or the merged unidentified entry (``human_id`` None)."""

    human_id: str | None
    cover_path: str | None
    events: list[TraceEvent]
    icon: TraceIcon

    @property
    def cover_available(self) -> bool:
        return availability(self.cover_path)


@dataclass(frozen=True)
class LostTrace:
    parcel_id: int
    parcel_no: str
    conclusion: str
    anchor: dict
    window_start: datetime
    window_end: datetime
    window_source: str
    anchor_outbound_at: datetime | None
    persons: list[TraceEntry] = field(default_factory=list)
    unknown: TraceEntry | None = None
    note: str = NOTE


def _not_registered(parcel_no: str) -> ApiError:
    return ApiError(
        404,
        "parcel_not_registered",
        f"parcel is not registered: {parcel_no}",
        details=[{"field": "parcel_no", "reason": "not_registered"}],
    )


def _never_inbound(parcel_no: str) -> ApiError:
    return ApiError(
        422,
        "parcel_never_inbound",
        f"parcel has no inbound record: {parcel_no}",
        details=[{"field": "parcel_no", "reason": "never_inbound"}],
    )


def _pick_icon(
    human_id: str | None,
    parcel_no: str,
    frames: list[tuple[int, int, str]],
    cover_available: bool,
) -> TraceIcon:
    """Deterministic pseudo-random keyframe, falling back to the cover.

    ``frames`` is ``(event_id, action_detail_id, image_path)`` ordered by
    (event start, action detail id).  Identified persons draw one frame
    seeded by (human_id, parcel_no) so the same parcel and person always
    resolve to the same image; the unidentified entry takes the earliest
    available frame.
    """
    if frames:
        if human_id is None:
            event_id, action_detail_id, image_path = frames[0]
        else:
            index = random.Random(f"{human_id}\x1f{parcel_no}").randrange(len(frames))
            event_id, action_detail_id, image_path = frames[index]
        return TraceIcon("frame", event_id, action_detail_id, image_path)
    if cover_available:
        return TraceIcon("cover")
    return TraceIcon("none")


def lost_trace(conn, parcel_no: str, as_of: datetime | None = None) -> LostTrace:
    """Resolve the anchor, window and per-person event timeline for one parcel.

    Raises ``ApiError`` 404 ``parcel_not_registered`` or 422
    ``parcel_never_inbound``; a parcel whose inbound record lacks shelf or
    level yields ``conclusion="location_incomplete"`` with no entries.
    """
    as_of = as_of or datetime.now(timezone.utc)
    with conn.cursor() as cur:
        cur.execute("SELECT id FROM parcels WHERE parcel_no = %s", (parcel_no,))
        parcel_row = cur.fetchone()
        if parcel_row is None:
            raise _not_registered(parcel_no)
        parcel_id = parcel_row[0]

        cur.execute(
            "SELECT id, pickup_code, shelf_id, levels, occurred_at FROM parcel_records "
            "WHERE parcel_id = %s AND record_type = 'inbound' AND occurred_at <= %s "
            "ORDER BY occurred_at DESC, id DESC LIMIT 1",
            (parcel_id, as_of),
        )
        anchor_row = cur.fetchone()
        if anchor_row is None:
            raise _never_inbound(parcel_no)
        anchor_record_id, anchor_pickup, anchor_shelf, anchor_levels, anchor_at = anchor_row
        anchor = {
            "record_id": anchor_record_id,
            "shelf_id": anchor_shelf,
            "levels": anchor_levels,
            "pickup_code": anchor_pickup,
            "inbound_at": anchor_at,
        }
        if anchor_shelf is None or anchor_levels is None:
            return LostTrace(
                parcel_id=parcel_id,
                parcel_no=parcel_no,
                conclusion="location_incomplete",
                anchor=anchor,
                window_start=anchor_at,
                window_end=as_of,
                window_source="derived",
                anchor_outbound_at=None,
            )

        window_end = as_of
        cur.execute(
            "SELECT occurred_at FROM parcel_records "
            "WHERE parcel_id = %s AND record_type = 'outbound' AND occurred_at <= %s "
            "AND (occurred_at, id) > (%s, %s) "
            "ORDER BY occurred_at ASC, id ASC LIMIT 1",
            (parcel_id, as_of, anchor_at, anchor_record_id),
        )
        outbound_row = cur.fetchone()
        anchor_outbound_at = None
        if outbound_row is not None and outbound_row[0] < window_end:
            window_end = outbound_row[0]
            anchor_outbound_at = outbound_row[0]

        cur.execute(
            _EVENT_QUERY, (anchor_at, window_end, anchor_shelf, anchor_levels)
        )
        rows = cur.fetchall()
        frames_by_event: dict[int, list[tuple[int, str]]] = {}
        event_ids = [row[0] for row in rows]
        if event_ids:
            cur.execute(
                "SELECT event_id, id, image_path FROM action_details "
                "WHERE event_id = ANY(%s) AND image_path IS NOT NULL AND image_path <> '' "
                "ORDER BY event_id, id",
                (event_ids,),
            )
            for frame_event_id, detail_id, image_path in cur.fetchall():
                frames_by_event.setdefault(frame_event_id, []).append((detail_id, image_path))

    groups: dict[str, dict] = {}
    unknown_events: list[TraceEvent] = []
    for (
        event_id,
        human_id,
        action,
        camera_id,
        started_at,
        recording_id,
        shelf_id,
        levels,
        recording_started_at,
        recording_file_path,
        cover_path,
    ) in rows:
        frames = frames_by_event.get(event_id, [])
        event = TraceEvent(
            event_id=event_id,
            action=action,
            started_at=started_at,
            recording_id=recording_id,
            recording_started_at=recording_started_at,
            recording_file_path=recording_file_path,
            camera_id=camera_id,
            shelf_id=shelf_id,
            levels=levels,
            thumbnail_action_detail_id=frames[0][0] if frames else None,
            thumbnail_image_path=frames[0][1] if frames else None,
        )
        if human_id is None:
            unknown_events.append(event)
            continue
        group = groups.get(human_id)
        if group is None:
            group = {"cover_path": cover_path, "events": [], "frames": []}
            groups[human_id] = group
        group["events"].append(event)
        group["frames"].extend((event_id, detail_id, image_path) for detail_id, image_path in frames)

    persons = [
        TraceEntry(
            human_id=human_id,
            cover_path=group["cover_path"],
            events=group["events"],
            icon=_pick_icon(
                human_id,
                parcel_no,
                group["frames"],
                availability(group["cover_path"]),
            ),
        )
        for human_id, group in groups.items()
    ]
    persons.sort(key=lambda person: person.human_id)
    persons.sort(key=lambda person: person.events[-1].started_at or anchor_at, reverse=True)

    unknown = None
    if unknown_events:
        unknown_frames = [
            (event.event_id, detail_id, image_path)
            for event in unknown_events
            for detail_id, image_path in frames_by_event.get(event.event_id, [])
        ]
        unknown = TraceEntry(
            human_id=None,
            cover_path=None,
            events=unknown_events,
            icon=_pick_icon(None, parcel_no, unknown_frames, False),
        )

    if persons:
        conclusion = "candidates_found"
    elif unknown is not None:
        conclusion = "only_unknown_events"
    else:
        conclusion = "no_candidates_in_coverage"
    return LostTrace(
        parcel_id=parcel_id,
        parcel_no=parcel_no,
        conclusion=conclusion,
        anchor=anchor,
        window_start=anchor_at,
        window_end=window_end,
        window_source="derived",
        anchor_outbound_at=anchor_outbound_at,
        persons=persons,
        unknown=unknown,
    )

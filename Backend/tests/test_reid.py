import math
from datetime import datetime, timedelta, timezone

from app.domain.reid import (
    OccupancyRegistry,
    door_decide,
    row_scores,
    shelf_decide,
)

DOOR = {
    "best_score": 0.75,
    "no_match_below": 0.60,
    "margin": 0.10,
    "support_score": 0.70,
    "min_support_frames": 3,
}
SHELF = {
    "match_score": 0.65,
    "margin": 0.08,
    "hold_score": 0.55,
    "min_bound_observations": 3,
    "min_coverage": 0.60,
}
T0 = datetime(2026, 12, 19, 9, 0, 0, tzinfo=timezone.utc)


def _e(index, value=1.0):
    vec = [0.0] * 512
    vec[index] = value
    return vec


def _combo(dim_a, val_a, dim_b):
    rest = math.sqrt(max(0.0, 1.0 - val_a * val_a))
    vec = [0.0] * 512
    vec[dim_a] = val_a
    vec[dim_b] = rest
    return vec


def _times(n, gap_ms=500):
    return [T0 + timedelta(milliseconds=gap_ms * i) for i in range(n)]


def test_row_scores_top3_mean():
    gallery = {"H1": [_e(0), _combo(0, 0.8, 1), _e(2), _e(3)]}
    scores = row_scores(_e(0), gallery)
    # top3 of [1.0, 0.8, 0.0, 0.0] -> mean(1.0, 0.8, 0.0)
    assert abs(scores["H1"] - 0.6) < 1e-9


def test_door_matched():
    gallery = {"H1": [_e(0)], "H2": [_e(1)]}
    result = door_decide([_e(0)] * 3, gallery, DOOR)
    assert result.decision == "matched"
    assert result.human_id == "H1"
    assert result.similarity == 1.0
    assert result.exists


def test_door_no_match_below_suspect_line():
    gallery = {"H1": [_e(0)]}
    result = door_decide([_e(2)] * 3, gallery, DOOR)
    assert result.decision == "no_match"
    assert result.human_id is None
    assert result.similarity == 0.0


def test_door_empty_gallery():
    result = door_decide([_e(0)] * 3, {}, DOOR)
    assert result.decision == "no_match"
    assert result.similarity is None


def test_door_ambiguous_small_margin():
    probe = _combo(0, 0.8, 1)
    gallery = {"H1": [probe], "H2": [_combo(0, 0.8, 1)]}
    result = door_decide([probe] * 3, gallery, DOOR)
    assert result.decision == "ambiguous"
    assert result.human_id is None


def test_door_margin_exactly_met_matches():
    th = dict(DOOR, best_score=0.8, margin=0.8)
    gallery = {"H1": [_e(0)], "H2": [_e(1)]}
    result = door_decide([_e(0)] * 3, gallery, th)
    # best 1.0 - second 0.0 = 1.0 >= 0.8
    assert result.decision == "matched"


def test_door_insufficient_support_rows():
    gallery = {"H1": [_e(0)]}
    weak = _combo(0, 0.65, 2)
    result = door_decide([_e(0), _e(0), weak], gallery, DOOR)
    assert result.decision == "insufficient_support"
    assert result.similarity == 1.0


def test_door_fewer_rows_than_min_support():
    gallery = {"H1": [_e(0)]}
    result = door_decide([_e(0)] * 2, gallery, DOOR)
    assert result.decision == "insufficient_support"


def test_occupancy_conflict_and_short_overlap():
    now = [1000.0]
    registry = OccupancyRegistry(ttl_seconds=600, clock=lambda: now[0])
    registry.bind("cam-1", "H2", T0, T0 + timedelta(seconds=10))
    gallery = {"H1": [_e(0)], "H2": [_e(1)]}
    overlapping = door_decide(
        [_e(0)] * 3, gallery, DOOR, occupancy=registry, camera_id="cam-1",
        started_at=T0 + timedelta(seconds=1), ended_at=T0 + timedelta(seconds=20),
    )
    assert overlapping.decision == "ambiguous"
    short = door_decide(
        [_e(0)] * 3, gallery, DOOR, occupancy=registry, camera_id="cam-1",
        started_at=T0 + timedelta(seconds=9.95), ended_at=T0 + timedelta(seconds=20),
    )
    assert short.decision == "matched"


def test_shelf_cold_start_binds_on_third():
    gallery = {"H1": [_e(0)], "H2": [_e(1)]}
    result = shelf_decide([_e(0)] * 5, _times(5), [], gallery, SHELF)
    assert result.decision == "matched"
    assert result.human_id == "H1"
    assert result.similarity == 1.0


def test_shelf_no_match_null_similarity():
    gallery = {"H1": [_e(0)]}
    result = shelf_decide([_e(2)] * 3, _times(3), [], gallery, SHELF)
    assert result.decision == "no_match"
    assert result.similarity is None


def test_shelf_peer_tie_blocks_and_is_ambiguous():
    gallery = {"H1": [_e(0)]}
    peers = [[_e(0)] * 3]
    result = shelf_decide([_e(0)] * 3, _times(3), peers, gallery, SHELF)
    assert result.decision == "ambiguous"
    assert result.human_id is None
    assert result.similarity is None


def test_shelf_coverage_shortfall_insufficient():
    gallery = {"H1": [_e(0)]}
    th = dict(SHELF, min_coverage=0.9)
    # Binds at 3rd row; last two rows too weak to hold (score 0 < 0.55),
    # so bound coverage is 3/5 = 0.6 < 0.9.
    rows = [_e(0)] * 3 + [_e(2)] * 2
    result = shelf_decide(rows, _times(5), [], gallery, th)
    assert result.decision == "insufficient_support"


def test_shelf_three_counter_observations_unbind():
    gallery = {"H1": [_e(0)], "H2": [_e(1)]}
    rows = [_e(0)] * 3 + [_e(1)] * 3
    result = shelf_decide(rows, _times(6), [], gallery, SHELF)
    assert result.decision != "matched"
    assert result.human_id is None


def test_shelf_gap_breaks_streak():
    gallery = {"H1": [_e(0)]}
    times = [T0, T0 + timedelta(seconds=2), T0 + timedelta(seconds=4)]
    result = shelf_decide([_e(0)] * 3, times, [], gallery, SHELF)
    assert result.decision == "insufficient_support"

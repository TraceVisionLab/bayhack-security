"""Subset of ParTrace runtime_parameters defaults used by detector/reach.

Values copied from reference/partrace vision/station_vision/runtime_parameters.py
(commit f07ab2a). Only the sections shelf interaction needs are kept here;
the full reference defaults stay in devkit/reference for comparison.
"""
import copy

_DEFAULTS = {
    "hand_geometry": {
        "joint_confidence": 0.35,
        "forearm_min_px_at_720": 8,
        "forearm_max_body_ratio": 0.5,
        "extension_ratio": 0.4,
        "uncertainty_min_ratio": 0.25,
        "uncertainty_max_ratio": 0.55,
    },
    "reach": {
        "minimum_samples": 5,
        "onset_tolerance_ms": 300,
        "smooth_window_ms": 80,
        "search_window_ms": 3000,
        "minimum_approach_px_at_720": 15,
        "minimum_approach_ms": 150,
        "retreat_confirm_ms": 200,
        "retreat_distance_px_at_720": 12,
        "retreat_smooth_window_ms": 120,
        "retreat_median_px_at_720": 10,
        "max_observation_gap_ms": 150,
        "withdrawal_window_ms": 1600,
        "withdrawal_min_ms": 300,
        "withdrawal_distance_px_at_720": 18,
        "withdrawal_amplitude_ratio": 0.3,
        "early_hand_tolerance_ms": 500,
    },
    "layer_vote": {
        "window_ms": 120,
        "minimum_support": 3,
        "minimum_fraction": 0.7,
    },
    "evidence": {
        "before_ms": 300,
        "after_ms": 300,
    },
}


def defaults():
    return copy.deepcopy(_DEFAULTS)

"""Offline regression tests (no camera, no network, no models).

Run:  PYTHONPATH=src .venv/bin/python -m pytest tests -q   (or plain python)
These encode the task-book minimal acceptance rows that are testable
without hardware: pass-through / two-frame brush / static wrist produce
ZERO sessions; a sustained moving wrist produces exactly ONE; the
devkit observations.jsonl replay reproduces the documented baseline
(two sessions, level 3). The observations path needs the devkit file;
it is skipped if absent.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from shelf_agent.interaction.detector import SessionMachine, SessionSettings, detect_sessions  # noqa: E402

ZONE = [{"id": "E3:L3", "shelf_id": "E3", "level": 3,
         "polygon": [[400, 300], [600, 300], [600, 500], [400, 500]]}]


def person(pid, box, wrist):
    kp = [[0.0, 0.0, 0.0] for _ in range(17)]
    for i, (x, y) in {5: (box[0] + 40, box[1] + 60), 6: (box[2] - 40, box[1] + 60),
                      11: (box[0] + 40, box[3] - 80),
                      12: (box[2] - 40, box[3] - 80)}.items():
        kp[i] = [x, y, 0.9]
    kp[7] = [wrist[0] - 30, wrist[1] + 10, 0.9]
    kp[8] = [wrist[0] - 25, wrist[1] + 40, 0.9]
    kp[9] = [wrist[0], wrist[1], 0.9]
    kp[10] = [wrist[0] + 15, wrist[1] + 70, 0.1]
    return {"id": pid, "box": box, "keypoints": kp, "score": 0.9}


def row(i, t, people):
    return {"frame_id": f"f{i:06d}", "time_ms": float(t), "width": 720,
            "height": 1280, "registration_valid": True,
            "shelf_polygons": ZONE,
            "reference_to_source": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
            "people": people}


def run(rows):
    m = SessionMachine(SessionSettings())
    for r in rows:
        m.update(r)
    return m.finish(rows[-1]["time_ms"])


BOX = [250, 350, 450, 900]


def test_pass_through_zero():
    rows = [row(i, i * 100, [person("P1", [80 + i * 120, 350, 280 + i * 120, 900],
                                     [210 + i * 120, 400])]) for i in range(8)]
    assert run(rows) == []


def test_static_wrist_zero():
    rows = [row(i, i * 100, [person("P1", BOX, [500, 400])]) for i in range(20)]
    assert run(rows) == []


def test_two_frame_brush_zero():
    rows = [row(0, 0, [person("P1", BOX, [380, 400])]),
            row(1, 100, [person("P1", BOX, [450, 400])]),
            row(2, 200, [person("P1", BOX, [650, 400])])]
    rows += [row(i, i * 100, [person("P1", BOX, [650, 400])]) for i in range(3, 12)]
    assert run(rows) == []


def test_positive_control_one():
    rows = []
    for i in range(8):
        rows.append(row(i, i * 100, [person("P1", BOX, [430 + i * 8, 400])]))
    for i in range(8, 20):
        rows.append(row(i, i * 100,
                        [person("P1", [250 - (i - 7) * 40, 350, 450 - (i - 7) * 40, 900],
                                [650, 400])]))
    s = run(rows)
    assert len(s) == 1


def test_observations_baseline():
    p = (Path(__file__).resolve().parents[2] / "devkit" / "reference"
         / "observations.jsonl")
    if not p.exists():
        return  # devkit not present on this host; skip silently for CI
    rows = [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]
    s = detect_sessions(rows, SessionSettings())
    assert len(s) == 2, [(x["start_ms"], x["end_ms"]) for x in s]
    assert abs(s[0]["start_ms"] - 5800) < 60 and abs(s[0]["end_ms"] - 8630) < 60
    assert abs(s[1]["start_ms"] - 17330) < 60 and abs(s[1]["end_ms"] - 22830) < 60
    assert s[0]["shelf_level"] == 3 and s[1]["shelf_level"] == 3


if __name__ == "__main__":
    test_pass_through_zero()
    test_static_wrist_zero()
    test_two_frame_brush_zero()
    test_positive_control_one()
    test_observations_baseline()
    print("all offline tests passed")

"""Group-3 integration tests: multi-template exists + server-issued enrollment.

Data is created through the enrollment API itself with high basis indices
and per-test camera ids so a polluted dev database cannot skew decisions.
"""

import io
import json
import uuid

import pytest
from PIL import Image

from app.main import app

_DIM_RESERVED: set[int] = set()


def _fresh_dim(client=None):
    """First basis dimension not dominant in any stored template (rerun-safe)."""
    used = set(_DIM_RESERVED)
    if client is not None:
        pool = client.app.state.pool
        with pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT feature::text FROM person_templates")
                for (text,) in cur.fetchall():
                    values = [float(v) for v in text.strip("[]").split(",") if v]
                    used.update(i for i, v in enumerate(values) if abs(v) > 0.5)
    for dim in range(512):
        if dim not in used:
            _DIM_RESERVED.add(dim)
            return dim
    raise AssertionError("no unused basis dimension left")


@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient

    with TestClient(app) as test_client:
        yield test_client


def _basis(index, value=1.0):
    vec = [0.0] * 512
    vec[index] = value
    return vec


def _combo(dim_a, val_a, dim_b):
    import math

    vec = [0.0] * 512
    vec[dim_a] = val_a
    vec[dim_b] = math.sqrt(max(0.0, 1.0 - val_a * val_a))
    return vec


def _png_bytes():
    buf = io.BytesIO()
    Image.new("RGB", (16, 16), color=(10, 20, 30)).save(buf, format="PNG")
    return buf.getvalue()


def _times(n):
    return [f"2026-12-19T09:00:0{i}.000Z" for i in range(1, n + 1)]


def _probe_body(action, rows, camera, n=None, peers=None, thresholds=None):
    body = {
        "camera_id": camera,
        "action": action,
        "started_at": "2026-12-19T09:00:00.000Z",
        "ended_at": "2026-12-19T09:00:10.000Z",
        "captured_at": _times(n if n is not None else len(rows)),
        "features": rows,
    }
    if peers is not None:
        body["peers"] = peers
    if thresholds is not None:
        body["thresholds"] = thresholds
    return body


def _enroll(client, rows, camera="enroll-cam", cover=False, action="in", first_seen=None):
    payload = _probe_body(action, rows, camera)
    payload["first_seen_at"] = first_seen or payload["captured_at"][0]
    files = {"profile": ("profile.json", json.dumps(payload), "application/json")}
    if cover:
        files["cover"] = ("cover.png", _png_bytes(), "image/png")
    return client.post("/api/v1/person-profiles", files=files)


def _exists(client, body):
    return client.post("/api/v1/person-profiles/exists", json=body)


def _profile_count(client):
    pool = client.app.state.pool
    with pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM person_profiles")
            return cur.fetchone()[0]


# ------------------------------------------------------------------ enrollment

def test_enroll_with_cover_then_exists_matches(client):
    vec = _basis(_fresh_dim(client))
    resp = _enroll(client, [vec, vec], cover=True)
    assert resp.status_code == 201, resp.text
    data = resp.json()
    assert data["human_id"].startswith("H")
    assert data["cover_available"] is True
    assert data["first_seen_at"] == "2026-12-19T09:00:01.000Z"

    probe = _probe_body("in", [vec] * 3, "door-cam-enroll")
    resp = _exists(client, probe)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data == {
        "exists": True,
        "human_id": resp.json()["human_id"],
        "similarity": 1.0,
        "metric": "cosine",
        "decision": "matched",
    }
    assert data["human_id"].startswith("H")


def test_enroll_without_cover(client):
    resp = _enroll(client, [_basis(481)], camera="enroll-cam-2")
    assert resp.status_code == 201, resp.text
    data = resp.json()
    assert data["cover_available"] is False


def test_enroll_rejects_non_in_action(client):
    before = _profile_count(client)
    resp = _enroll(client, [_basis(482)], action="out")
    assert resp.status_code == 422
    assert _profile_count(client) == before


def test_enroll_zero_row_rejects_whole_batch(client):
    before = _profile_count(client)
    resp = _enroll(client, [_basis(483), [0.0] * 512, _basis(483)])
    assert resp.status_code == 422
    assert resp.json()["code"] == "invalid_vector"
    assert _profile_count(client) == before


def test_enroll_rejects_client_human_id(client):
    payload = _probe_body("in", [_basis(484)], "enroll-cam-3")
    payload["human_id"] = "person-x"
    payload["first_seen_at"] = payload["captured_at"][0]
    resp = client.post(
        "/api/v1/person-profiles",
        files={"profile": ("profile.json", json.dumps(payload), "application/json")},
    )
    assert resp.status_code == 422


def test_enroll_rejects_first_seen_outside_window(client):
    resp = _enroll(
        client, [_basis(485)], camera="enroll-cam-4",
        first_seen="2026-12-19T09:00:20.000Z",
    )
    assert resp.status_code == 422


# ---------------------------------------------------------------------- exists

def test_exists_no_match_low_score(client):
    resp = _exists(client, _probe_body("in", [_basis(490)] * 3, "door-cam-nm"))
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["exists"] is False
    assert data["decision"] == "no_match"
    assert data["human_id"] is None
    assert data["similarity"] is not None and data["similarity"] < 0.60


def test_exists_ambiguous_when_two_profiles_identical(client):
    r1 = _enroll(client, [_basis(491)], camera="amb-cam")
    r2 = _enroll(client, [_basis(491)], camera="amb-cam")
    assert r1.status_code == 201 and r2.status_code == 201
    resp = _exists(client, _probe_body("in", [_basis(491)] * 3, "door-cam-amb"))
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["decision"] == "ambiguous"
    assert data["exists"] is False and data["human_id"] is None


def test_exists_insufficient_support(client):
    r = _enroll(client, [_basis(492)], camera="sup-cam")
    assert r.status_code == 201
    rows = [_basis(492), _basis(492), _combo(492, 0.65, 493)]
    resp = _exists(client, _probe_body("in", rows, "door-cam-sup"))
    assert resp.status_code == 200, resp.text
    assert resp.json()["decision"] == "insufficient_support"


def test_exists_occupancy_downgrades_overlap(client):
    vec_a = _basis(_fresh_dim(client))
    vec_b = _basis(_fresh_dim(client))
    ra = _enroll(client, [vec_a], camera="occ-cam")
    rb = _enroll(client, [vec_b], camera="occ-cam")
    assert ra.status_code == 201 and rb.status_code == 201
    first = _exists(client, _probe_body("in", [vec_a] * 3, "occ-door"))
    assert first.json()["decision"] == "matched", first.text
    second = _exists(client, _probe_body("in", [vec_b] * 3, "occ-door"))
    assert second.status_code == 200, second.text
    assert second.json()["decision"] == "ambiguous"
    assert second.json()["human_id"] is None


def test_exists_shelf_matched(client):
    vec = _basis(_fresh_dim(client))
    r = _enroll(client, [vec] * 3, camera="shelf-cam")
    assert r.status_code == 201, r.text
    human_id = r.json()["human_id"]
    body = _probe_body("interaction", [vec] * 5, "shelf-door", peers=[])
    resp = _exists(client, body)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["decision"] == "matched"
    assert data["human_id"] == human_id
    assert data["similarity"] == 1.0


def test_exists_shelf_peer_tie_ambiguous(client):
    vec = _basis(_fresh_dim(client))
    r = _enroll(client, [vec], camera="shelf-cam-2")
    assert r.status_code == 201, r.text
    body = _probe_body(
        "interaction", [vec] * 3, "shelf-door-2",
        peers=[[vec] * 3],
    )
    resp = _exists(client, body)
    assert resp.status_code == 200, resp.text
    assert resp.json()["decision"] == "ambiguous"
    assert resp.json()["similarity"] is None


def test_exists_peers_rules(client):
    no_peers = _probe_body("interaction", [_basis(496)] * 3, "shelf-door-3")
    assert _exists(client, no_peers).status_code == 422
    door_with_peers = _probe_body("in", [_basis(496)] * 3, "door-x", peers=[])
    assert _exists(client, door_with_peers).status_code == 422


def test_exists_rejects_old_payload_and_threshold_override_scope(client):
    old = {"feature": _basis(496), "similarity_threshold": 0.5}
    assert _exists(client, old).status_code == 422
    shelf = _probe_body(
        "interaction", [_basis(496)] * 3, "shelf-door-4", peers=[],
        thresholds={"best_score": 0.9},
    )
    assert _exists(client, shelf).status_code == 422
    door = _probe_body(
        "in", [_basis(496)] * 3, "door-y", thresholds={"best_score": 0.9}
    )
    resp = _exists(client, door)
    assert resp.status_code == 200, resp.text


def test_exists_oversize_body_413(client):
    body = b"x" * (1024 * 1024 + 1)
    resp = client.post(
        "/api/v1/person-profiles/exists",
        content=body,
        headers={"Content-Type": "application/json"},
    )
    assert resp.status_code == 413
    assert resp.json()["code"] == "payload_too_large"

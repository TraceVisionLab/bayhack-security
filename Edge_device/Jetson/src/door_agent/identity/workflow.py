"""Door identity lookup and safe first-entry enrollment workflow."""

from __future__ import print_function

from door_agent.backend.client import validate_exists_payload


class IdentityWorkflow(object):
    """Apply the entry-only enrollment rule around the proposed API client."""

    def __init__(self, backend_client):
        if backend_client is None:
            raise ValueError("backend_client is required")
        self.backend_client = backend_client

    def resolve(self, check_payload, first_seen_at=None, cover_path=None,
                idempotency_key=None):
        """Query a door event and enroll only a valid in/no_match result.

        Invalid feature sets fail before any API request. An out event is
        queried normally but can never trigger profile creation.
        """
        validate_exists_payload(check_payload)
        action = check_payload["action"]
        if action not in ("in", "out"):
            raise ValueError("door identity workflow only accepts in or out actions")

        match = self.backend_client.exists(check_payload)
        decision = match["decision"]
        human_id = match["human_id"] if decision == "matched" else None
        profile = None

        if action == "in" and decision == "no_match":
            if first_seen_at is None:
                first_seen_at = check_payload["started_at"]
            profile_payload = {
                "camera_id": check_payload["camera_id"],
                "action": "in",
                "started_at": check_payload["started_at"],
                "ended_at": check_payload["ended_at"],
                "captured_at": check_payload["captured_at"],
                "features": check_payload["features"],
                "first_seen_at": first_seen_at,
            }
            profile = self.backend_client.create_profile(
                profile_payload, cover_path=cover_path,
                idempotency_key=idempotency_key)
            human_id = profile["human_id"]

        return {
            "action": action,
            "decision": decision,
            "human_id": human_id,
            "similarity": match["similarity"],
            "profile_created": profile is not None,
            "profile": profile,
        }

import io
import json
import tempfile
import unittest
from email.message import Message
from pathlib import Path

from server import (
    ApiError,
    Handler,
    MockService,
    _multipart_form,
    _one_json_part,
)


def _feature(index):
    result = [0.0] * 512
    result[index] = 1.0
    return result


def _query(action="in", offset=0):
    return {
        "camera_id": "door-test",
        "action": action,
        "started_at": "2026-12-19T02:14:03.000Z",
        "ended_at": "2026-12-19T02:14:07.000Z",
        "captured_at": [
            "2026-12-19T02:14:03.000Z",
            "2026-12-19T02:14:04.000Z",
            "2026-12-19T02:14:05.000Z",
        ],
        "features": [_feature(offset), _feature(offset), _feature(offset)],
    }


def _multipart(parts, boundary):
    chunks = []
    for name, filename, content_type, data in parts:
        chunks.append(b"--" + boundary + b"\r\n")
        disposition = 'Content-Disposition: form-data; name="{}"'.format(name)
        if filename is not None:
            disposition += '; filename="{}"'.format(filename)
        chunks.append(disposition.encode("ascii") + b"\r\n")
        if content_type:
            chunks.append(("Content-Type: " + content_type).encode("ascii") + b"\r\n")
        chunks.append(b"\r\n")
        chunks.append(data)
        chunks.append(b"\r\n")
    chunks.append(b"--" + boundary + b"--\r\n")
    return b"".join(chunks)


class MockServerTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.service = MockService(self.temporary_directory.name)

    def tearDown(self):
        self.temporary_directory.cleanup()

    def test_enroll_match_and_upload_double_video(self):
        first_query = _query()
        no_match = self.service.check_exists(first_query)
        self.assertEqual(no_match["decision"], "no_match")
        self.assertIsNone(no_match["human_id"])

        profile = dict(first_query)
        profile["first_seen_at"] = "2026-12-19T02:14:00.000Z"
        created = self.service.create_profile(profile, None)
        self.assertEqual(created["human_id"], "H1")
        self.assertFalse(created["cover_available"])

        matched = self.service.check_exists(first_query)
        self.assertEqual(matched["decision"], "matched")
        self.assertEqual(matched["human_id"], "H1")
        self.assertAlmostEqual(matched["similarity"], 1.0)

        video_name = "20261219T021400000Z_20261219T021410000Z.mp4"
        manifest = {
            "recording": {
                "started_at": "2026-12-19T02:14:00.000Z",
                "ended_at": "2026-12-19T02:14:10.000Z",
                "file_name": video_name,
            },
            "event": {
                "human_id": "H1",
                "action": "in",
                "camera_id": "door-test",
                "started_at": "2026-12-19T02:14:03.000Z",
                "ended_at": "2026-12-19T02:14:07.000Z",
            },
        }
        video = b"\x00\x00\x00\x18ftypmp42mock-video"
        accepted = self.service.save_recording(manifest, {
            "original_files": [{
                "filename": video_name,
                "content_type": "video/mp4",
                "handle": io.BytesIO(video),
            }],
            "annotated_files": [{
                "filename": video_name,
                "content_type": "video/mp4",
                "handle": io.BytesIO(video),
            }],
        })
        self.assertEqual(accepted["recording_id"], 11)
        self.assertEqual(accepted["event_id"], 21)
        self.assertEqual(accepted["action_detail_ids"], [])
        self.assertTrue(
            (self.service.event_dir / "21" / "original" / "videos" / video_name).is_file())
        self.assertTrue(
            (self.service.event_dir / "21" / "annotated" / "videos" / video_name).is_file())

    def test_validation_multipart_parser_and_fault_injection(self):
        bad_query = _query()
        bad_query["features"] = bad_query["features"][:2]
        with self.assertRaises(ApiError) as raised:
            self.service.check_exists(bad_query)
        self.assertEqual(raised.exception.status, 422)
        self.assertEqual(raised.exception.code, "validation_error")

        boundary = b"multipart-check"
        body = _multipart([
            ("profile", "profile.json", "application/json", b'{"action":"in"}'),
        ], boundary)
        headers = Message()
        headers["Content-Type"] = "multipart/form-data; boundary=multipart-check"
        headers["Content-Length"] = str(len(body))

        class RequestBody(object):
            pass

        request = RequestBody()
        request.rfile = io.BytesIO(body)
        request.headers = headers
        fields = _multipart_form(request, len(body))
        self.assertEqual(len(fields["profile"]), 1)
        self.assertEqual(_one_json_part(fields, "profile", 1024), {"action": "in"})

        handler = Handler.__new__(Handler)
        handler.headers = {"X-Mock-Fault": "unavailable"}
        with self.assertRaises(ApiError) as raised:
            handler._fault_injection()
        self.assertEqual(raised.exception.status, 503)
        self.assertEqual(raised.exception.code, "service_unavailable")

    def test_package_proposal_steps_01_through_07(self):
        proposal = Path(__file__).resolve().parent.parent / "BayHack-Nano-Agent开发包" / "proposal"
        if not proposal.is_dir():
            self.skipTest("The extracted development package is not available")

        def read_json(step, name):
            with (proposal / step / name).open("r") as handle:
                return json.load(handle)

        first = self.service.check_exists(read_json("01", "body.json"))
        self.assertEqual(first["decision"], read_json("01", "response.json")["decision"])

        profile = read_json("02", "profile.json")
        cover_path = proposal / "02" / "cover.jpg"
        with cover_path.open("rb") as handle:
            cover_bytes = handle.read()
        created = self.service.create_profile(
            profile, ("cover.jpg", "image/jpeg", cover_bytes[:32], cover_bytes))
        expected_profile = read_json("02", "response.json")
        self.assertEqual(created, expected_profile)

        for step in ("03", "05", "07"):
            folder = proposal / step
            manifest = read_json(step, "manifest.json")
            groups = {}
            for field, version in (
                    ("original_files", "original"),
                    ("annotated_files", "annotated")):
                parts = []
                for kind in ("videos", "keyframes"):
                    media_dir = folder / version / kind
                    if not media_dir.is_dir():
                        continue
                    for path in sorted(media_dir.iterdir()):
                        content_type = (
                            "video/mp4" if kind == "videos" else
                            "image/jpeg" if path.suffix.lower() in (".jpg", ".jpeg") else
                            "image/png"
                        )
                        with path.open("rb") as handle:
                            payload = handle.read()
                        parts.append({
                            "filename": path.name,
                            "content_type": content_type,
                            "handle": io.BytesIO(payload),
                        })
                groups[field] = parts
            result = self.service.save_recording(manifest, groups)
            expected = read_json(step, "response.json")
            self.assertEqual(result, expected)

        for step in ("04", "06"):
            result = self.service.check_exists(read_json(step, "body.json"))
            expected = read_json(step, "response.json")
            self.assertEqual(result["decision"], expected["decision"])
            self.assertEqual(result["human_id"], expected["human_id"])


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""Offline mock for the proposed BayHack edge API.

Compatible with the Jetson Nano system Python 3.6 and the standard library.
This service is for development only. It does not implement the deployed v0.4.0 API.
"""

from __future__ import print_function

import argparse
import cgi
import hashlib
import json
import logging
import math
import os
import re
import shutil
import statistics
import struct
import tempfile
import threading
import time
import uuid
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from socketserver import ThreadingMixIn
from urllib.parse import urlsplit


MAX_JSON_BYTES = 2 * 1024 * 1024
MAX_COVER_BYTES = 5 * 1024 * 1024
MAX_MEDIA_BYTES = 64 * 1024 * 1024
MAX_MULTIPART_BYTES = MAX_MEDIA_BYTES + MAX_JSON_BYTES + 2 * 1024 * 1024
TIMESTAMP_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,3})?Z$"
)
VIDEO_NAME_RE = re.compile(r"^\d{8}T\d{9}Z_\d{8}T\d{9}Z\.mp4$")
IMAGE_NAME_RE = re.compile(r"^\d{8}T\d{9}Z\.(?:jpg|png)$")
VIDEO_NAME_PARTS_RE = re.compile(
    r"^(\d{8})T(\d{6})(\d{3})Z_(\d{8})T(\d{6})(\d{3})Z\.mp4$"
)
IMAGE_NAME_PARTS_RE = re.compile(r"^(\d{8})T(\d{6})(\d{3})Z\.(?:jpg|png)$")
REQUEST_ID_RE = re.compile(r"^[!-~]{1,100}$")
FEATURE_DIMENSION = 512
MATCH_THRESHOLD = 0.75
AMBIGUOUS_THRESHOLD = 0.60
FRAME_THRESHOLD = 0.70
MATCH_MARGIN = 0.10

LOGGER = logging.getLogger("bayhack.mock")


class ApiError(Exception):
    def __init__(self, status, code, message, details=None):
        Exception.__init__(self, message)
        self.status = status
        self.code = code
        self.message = message
        self.details = details or []


class ThreadedHTTPServer(ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def _error(status, code, message, field=None, reason=None):
    details = []
    if field is not None:
        details.append({"field": field, "reason": reason or message})
    raise ApiError(status, code, message, details)


def _require_object(value, field):
    if not isinstance(value, dict):
        _error(422, "validation_error", "{} must be an object".format(field), field)
    return value


def _check_keys(value, required, allowed, field):
    missing = sorted(set(required) - set(value))
    extra = sorted(set(value) - set(allowed))
    if missing:
        _error(422, "validation_error", "Missing required field {}".format(missing[0]),
               field + "." + missing[0], "required")
    if extra:
        _error(422, "validation_error", "Unexpected field {}".format(extra[0]),
               field + "." + extra[0], "additional properties are not allowed")


def _valid_id(value, field, nullable=False):
    if nullable and value is None:
        return
    if (not isinstance(value, str) or not value or len(value) > 100 or
            any(ord(char) < 32 or ord(char) == 127 for char in value)):
        _error(422, "validation_error", "{} must be a valid string".format(field), field)


def _parse_timestamp(value, field):
    if not isinstance(value, str) or not TIMESTAMP_RE.match(value):
        _error(422, "validation_error", "{} must be a UTC timestamp ending in Z".format(field),
               field, "invalid timestamp")
    body = value[:-1]
    fraction = 0
    if "." in body:
        body, milliseconds = body.split(".", 1)
        fraction = int(milliseconds.ljust(3, "0")) * 1000
    try:
        parsed = datetime.strptime(body, "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        _error(422, "validation_error", "{} is not a valid timestamp".format(field),
               field, "invalid timestamp")
    return parsed.replace(microsecond=fraction)


def _parse_media_timestamp(date_part, time_part, milliseconds, field):
    try:
        parsed = datetime.strptime(date_part + time_part, "%Y%m%d%H%M%S")
    except ValueError:
        _error(422, "validation_error", "{} contains an invalid UTC time".format(field), field)
    return parsed.replace(microsecond=int(milliseconds) * 1000)


def _validate_window(start, end, field, allow_equal=False):
    first = _parse_timestamp(start, field + ".started_at")
    last = _parse_timestamp(end, field + ".ended_at")
    if first > last or (first == last and not allow_equal):
        _error(422, "validation_error", "End time must be after start time", field,
               "invalid time window")
    return first, last


def _float32(value, field):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _error(422, "validation_error", "Feature values must be numbers", field,
               "invalid number")
    try:
        converted = struct.unpack("f", struct.pack("f", float(value)))[0]
    except (OverflowError, ValueError, TypeError, struct.error):
        _error(422, "validation_error", "Feature value is outside float32 range", field,
               "invalid float32")
    if not math.isfinite(converted):
        _error(422, "validation_error", "Feature values must be finite", field,
               "non-finite value")
    return converted


def _validate_feature(value, field):
    if not isinstance(value, list) or len(value) != FEATURE_DIMENSION:
        _error(422, "validation_error", "Each feature must contain 512 values", field,
               "invalid feature length")
    result = [_float32(item, "{}[{}]".format(field, index))
              for index, item in enumerate(value)]
    norm = math.sqrt(sum(item * item for item in result))
    if norm == 0:
        _error(422, "validation_error", "Feature vector must not be zero", field,
               "zero feature")
    if abs(norm - 1.0) > 0.02:
        _error(422, "validation_error", "Feature vector must be L2 normalized", field,
               "invalid L2 norm")
    return result


def _validate_query(value):
    value = _require_object(value, "body")
    required = ("camera_id", "action", "started_at", "ended_at", "captured_at", "features")
    allowed = set(required) | {"peers"}
    _check_keys(value, required, allowed, "body")
    _valid_id(value["camera_id"], "camera_id")
    if value["action"] not in ("in", "out", "interaction"):
        _error(422, "validation_error", "action must be in, out, or interaction", "action")
    start, end = _validate_window(value["started_at"], value["ended_at"], "body")
    times = value["captured_at"]
    features = value["features"]
    if not isinstance(times, list) or not 3 <= len(times) <= 5:
        _error(422, "validation_error", "captured_at must contain 3 to 5 timestamps",
               "captured_at")
    if not isinstance(features, list) or not 3 <= len(features) <= 5:
        _error(422, "validation_error", "features must contain 3 to 5 vectors", "features")
    if len(times) != len(features):
        _error(422, "validation_error", "captured_at and features lengths must match",
               "features")
    parsed_times = [_parse_timestamp(item, "captured_at[{}]".format(index))
                    for index, item in enumerate(times)]
    if any(parsed_times[index] >= parsed_times[index + 1]
           for index in range(len(parsed_times) - 1)):
        _error(422, "validation_error", "captured_at values must be strictly increasing",
               "captured_at")
    if any(item < start or item > end for item in parsed_times):
        _error(422, "validation_error", "captured_at must be inside the action window",
               "captured_at")
    clean_features = [_validate_feature(row, "features[{}]".format(index))
                      for index, row in enumerate(features)]
    clean = {
        "camera_id": value["camera_id"],
        "action": value["action"],
        "started_at": value["started_at"],
        "ended_at": value["ended_at"],
        "captured_at": list(times),
        "features": clean_features,
    }
    if value["action"] == "interaction":
        if "peers" not in value:
            _error(422, "validation_error", "peers is required for interaction", "peers")
        peers = value["peers"]
        if not isinstance(peers, list) or len(peers) > 7:
            _error(422, "validation_error", "peers must contain at most 7 tracks", "peers")
        clean_peers = []
        for track_index, track in enumerate(peers):
            if not isinstance(track, list) or len(track) != len(times):
                _error(422, "validation_error", "Each peer must align with captured_at",
                       "peers[{}]".format(track_index))
            clean_peers.append([
                None if item is None else _validate_feature(
                    item, "peers[{}][{}]".format(track_index, sample_index))
                for sample_index, item in enumerate(track)
            ])
        clean["peers"] = clean_peers
    elif "peers" in value:
        _error(422, "validation_error", "peers is only allowed for interaction", "peers")
    return clean


def _fingerprint_query(query):
    core = {key: query[key] for key in (
        "camera_id", "action", "started_at", "ended_at", "captured_at", "features"
    )}
    serialized = json.dumps(core, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _cosine(left, right):
    return sum(a * b for a, b in zip(left, right))


def _profile_score(query_features, profile_features):
    per_frame = []
    for feature in query_features:
        scores = sorted((_cosine(feature, template) for template in profile_features),
                        reverse=True)
        per_frame.append(sum(scores[:3]) / min(3, len(scores)))
    return statistics.median(per_frame), per_frame


def _basename(filename, field):
    if (not isinstance(filename, str) or not filename or len(filename) > 255 or
            filename in (".", "..") or ".." in filename or
            "/" in filename or "\\" in filename or
            any(ord(char) < 32 or ord(char) == 127 for char in filename)):
        _error(422, "validation_error", "File name must be a safe basename", field,
               "invalid file name")
    return filename


def _validate_profile_payload(value):
    value = _require_object(value, "profile")
    required = ("camera_id", "action", "started_at", "ended_at",
                "captured_at", "features", "first_seen_at")
    _check_keys(value, required, set(required), "profile")
    query = {key: value[key] for key in
             ("camera_id", "action", "started_at", "ended_at", "captured_at", "features")}
    if query["action"] != "in":
        _error(422, "validation_error", "Only action=in can create a profile", "action")
    clean_query = _validate_query(query)
    first_seen = _parse_timestamp(value["first_seen_at"], "first_seen_at")
    start = _parse_timestamp(clean_query["started_at"], "started_at")
    if first_seen > start:
        _error(422, "validation_error", "first_seen_at must not be after started_at",
               "first_seen_at")
    clean_query["first_seen_at"] = value["first_seen_at"]
    return clean_query


def _validate_action_detail(value, recording_start, recording_end):
    value = _require_object(value, "action_detail")
    required = ("shelf_id", "levels", "images", "review_reasons")
    _check_keys(value, required, set(required), "action_detail")
    shelf_id = value["shelf_id"]
    if shelf_id is not None:
        _valid_id(shelf_id, "action_detail.shelf_id")
    levels = value["levels"]
    if isinstance(levels, bool) or levels not in ([-1] + list(range(1, 21))):
        _error(422, "validation_error", "levels must be -1 or 1 through 20",
               "action_detail.levels")
    images = value["images"]
    if not isinstance(images, list) or len(images) > 5:
        _error(422, "validation_error", "images may contain at most 5 items",
               "action_detail.images")
    reasons = value["review_reasons"]
    valid_reasons = {
        "level_unknown", "shelf_unknown", "interaction_uncertain", "insufficient_frames"
    }
    if (not isinstance(reasons, list) or
            any(not isinstance(reason, str) or reason not in valid_reasons
                for reason in reasons) or
            len(set(reasons)) != len(reasons)):
        _error(422, "validation_error", "review_reasons contains an invalid value",
               "action_detail.review_reasons")
    if levels == -1 and "level_unknown" not in reasons:
        _error(422, "validation_error", "Unknown levels require level_unknown",
               "action_detail.review_reasons")
    if len(images) < 5 and "insufficient_frames" not in reasons:
        _error(422, "validation_error", "Fewer than 5 images require insufficient_frames",
               "action_detail.review_reasons")
    if shelf_id is None and (levels != -1 or "shelf_unknown" not in reasons):
        _error(422, "validation_error", "Unknown shelf requires shelf_id=null, levels=-1, and shelf_unknown",
               "action_detail")
    previous = None
    filenames = []
    for index, image in enumerate(images):
        image = _require_object(image, "action_detail.images[{}]".format(index))
        _check_keys(image, ("file_name", "captured_at"), ("file_name", "captured_at"),
                    "action_detail.images[{}]".format(index))
        name = _basename(image["file_name"], "action_detail.images[{}].file_name".format(index))
        if not IMAGE_NAME_RE.match(name):
            _error(422, "validation_error", "Invalid keyframe file name",
                   "action_detail.images[{}].file_name".format(index))
        captured = _parse_timestamp(image["captured_at"],
                                    "action_detail.images[{}].captured_at".format(index))
        image_parts = IMAGE_NAME_PARTS_RE.match(name)
        filename_time = _parse_media_timestamp(
            image_parts.group(1), image_parts.group(2), image_parts.group(3),
            "action_detail.images[{}].file_name".format(index))
        if filename_time != captured:
            _error(422, "validation_error",
                   "Keyframe file name timestamp must match captured_at",
                   "action_detail.images[{}].file_name".format(index))
        if captured < recording_start or captured > recording_end:
            _error(422, "validation_error", "Keyframe time must be inside the recording",
                   "action_detail.images[{}].captured_at".format(index))
        if previous is not None and captured <= previous:
            _error(422, "validation_error", "Keyframe times must be strictly increasing",
                   "action_detail.images")
        previous = captured
        filenames.append(name)
    if len(set(filenames)) != len(filenames):
        _error(422, "validation_error", "Keyframe file names must be unique",
               "action_detail.images")
    return filenames


def _validate_manifest(value, profiles):
    value = _require_object(value, "manifest")
    _check_keys(value, ("recording", "event"), ("recording", "event", "action_detail"),
                "manifest")
    recording = _require_object(value["recording"], "recording")
    _check_keys(recording, ("started_at", "ended_at", "file_name"),
                ("started_at", "ended_at", "file_name"), "recording")
    recording_start, recording_end = _validate_window(
        recording["started_at"], recording["ended_at"], "recording")
    video_name = _basename(recording["file_name"], "recording.file_name")
    if not VIDEO_NAME_RE.match(video_name):
        _error(422, "validation_error", "recording.file_name must be a UTC MP4 name",
               "recording.file_name")
    video_parts = VIDEO_NAME_PARTS_RE.match(video_name)
    filename_start = _parse_media_timestamp(
        video_parts.group(1), video_parts.group(2), video_parts.group(3),
        "recording.file_name")
    filename_end = _parse_media_timestamp(
        video_parts.group(4), video_parts.group(5), video_parts.group(6),
        "recording.file_name")
    if filename_start != recording_start or filename_end != recording_end:
        _error(422, "validation_error",
               "recording.file_name timestamps must match the recording window",
               "recording.file_name")
    event = _require_object(value["event"], "event")
    _check_keys(event, ("human_id", "action", "camera_id", "started_at", "ended_at"),
                ("human_id", "action", "camera_id", "started_at", "ended_at"), "event")
    _valid_id(event["human_id"], "event.human_id", nullable=True)
    if event["human_id"] is not None and event["human_id"] not in profiles:
        _error(422, "validation_error", "event.human_id is not a mock profile",
               "event.human_id", "unknown human_id")
    _valid_id(event["camera_id"], "event.camera_id")
    if event["action"] not in ("in", "out", "interaction"):
        _error(422, "validation_error", "Invalid event.action", "event.action")
    event_start, event_end = _validate_window(
        event["started_at"], event["ended_at"], "event", allow_equal=True)
    if event_start < recording_start or event_end > recording_end:
        _error(422, "validation_error", "Event must be inside the recording window", "event")
    if event["action"] == "interaction":
        if "action_detail" not in value or value["action_detail"] is None:
            _error(422, "validation_error", "interaction requires action_detail",
                   "action_detail")
        image_names = _validate_action_detail(
            value["action_detail"], recording_start, recording_end)
    else:
        if value.get("action_detail") is not None:
            _error(422, "validation_error", "in and out cannot include action_detail",
                   "action_detail")
        image_names = []
    return value, video_name, image_names


def _safe_json_loads(data, field):
    try:
        return json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        _error(422, "validation_error", "{} must contain valid UTF-8 JSON".format(field),
               field, "invalid JSON")


class MockService(object):
    def __init__(self, data_dir):
        self.data_dir = Path(data_dir).resolve()
        self.event_dir = self.data_dir / "events"
        self.profile_dir = self.data_dir / "profiles"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.event_dir.mkdir(parents=True, exist_ok=True)
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        self.counter_path = self.data_dir / "counters.json"
        self.lock = threading.RLock()
        self.profiles = {}
        self.enrollment_authorizations = {}
        self.process_stats = {"requests": 0, "exists": 0, "profiles": 0, "recordings": 0}
        self.counters = self._load_counters()

    def _load_counters(self):
        defaults = {
            "next_profile_id": 7,
            "next_human_number": 1,
            "next_recording_id": 11,
            "next_event_id": 21,
            "next_detail_id": 31,
        }
        try:
            with self.counter_path.open("r") as handle:
                loaded = json.load(handle)
            if isinstance(loaded, dict):
                for key in defaults:
                    number = loaded.get(key)
                    if isinstance(number, int) and number >= defaults[key]:
                        defaults[key] = number
        except (IOError, ValueError):
            pass
        return defaults

    def _save_counters(self):
        fd, temporary = tempfile.mkstemp(prefix=".counters-", dir=str(self.data_dir))
        try:
            with os.fdopen(fd, "w") as handle:
                json.dump(self.counters, handle, sort_keys=True)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, str(self.counter_path))
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def _clean_authorizations(self):
        cutoff = time.time() - 900
        self.enrollment_authorizations = {
            key: stamp for key, stamp in self.enrollment_authorizations.items()
            if stamp >= cutoff
        }

    def check_exists(self, body):
        query = _validate_query(body)
        best = None
        second = -1.0
        best_frames = []
        with self.lock:
            self._clean_authorizations()
            scores = []
            for profile in self.profiles.values():
                score, frame_scores = _profile_score(
                    query["features"], profile["features"])
                scores.append((score, profile["human_id"], frame_scores))
            scores.sort(key=lambda item: (-item[0], item[1]))
            if scores:
                best = scores[0][0]
                best_frames = scores[0][2]
                if len(scores) > 1:
                    second = scores[1][0]
            decision = "no_match"
            human_id = None
            similarity = best
            if best is not None and best >= MATCH_THRESHOLD and (
                    best - second >= MATCH_MARGIN and
                    sum(score >= FRAME_THRESHOLD for score in best_frames) >= 3):
                decision = "matched"
                human_id = scores[0][1]
            elif best is not None and best >= AMBIGUOUS_THRESHOLD:
                if sum(score >= FRAME_THRESHOLD for score in best_frames) < 3:
                    decision = "insufficient_support"
                else:
                    decision = "ambiguous"
            elif best is None:
                similarity = None
            if decision == "no_match" and query["action"] == "in":
                key = _fingerprint_query(query)
                self.enrollment_authorizations[key] = time.time()
            self.process_stats["exists"] += 1
        return {
            "exists": decision == "matched",
            "human_id": human_id,
            "similarity": None if similarity is None else round(float(similarity), 6),
            "metric": "cosine",
            "decision": decision,
        }

    def create_profile(self, profile, cover):
        clean = _validate_profile_payload(profile)
        cover_suffix = None
        if cover is not None:
            name, content_type, first_bytes, payload = cover
            if len(payload) > MAX_COVER_BYTES:
                _error(413, "payload_too_large", "cover exceeds 5 MiB", "cover")
            if name.lower().endswith(".png"):
                if not first_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
                    _error(415, "unsupported_media_type", "cover is not a PNG image", "cover")
                cover_suffix = ".png"
            elif name.lower().endswith((".jpg", ".jpeg")):
                if not first_bytes.startswith(b"\xff\xd8\xff"):
                    _error(415, "unsupported_media_type", "cover is not a JPEG image", "cover")
                cover_suffix = ".jpg"
            else:
                _error(415, "unsupported_media_type", "cover must be PNG or JPEG", "cover")
            if content_type not in ("image/png", "image/jpeg", "application/octet-stream"):
                _error(415, "unsupported_media_type", "cover Content-Type must be PNG or JPEG",
                       "cover")
        key = _fingerprint_query(clean)
        with self.lock:
            self._clean_authorizations()
            if key not in self.enrollment_authorizations:
                _error(409, "profile_not_authorized",
                       "Create a profile only after an in query returned no_match", "profile")
            del self.enrollment_authorizations[key]
            profile_id = self.counters["next_profile_id"]
            human_number = self.counters["next_human_number"]
            self.counters["next_profile_id"] += 1
            self.counters["next_human_number"] += 1
            human_id = "H{}".format(human_number)
            if cover is not None:
                directory = self.profile_dir / human_id
                directory.mkdir(parents=True, exist_ok=True)
                destination = directory / ("cover" + cover_suffix)
                with destination.open("wb") as handle:
                    handle.write(cover[3])
            self.profiles[human_id] = {
                "id": profile_id,
                "human_id": human_id,
                "first_seen_at": clean["first_seen_at"],
                "features": clean["features"],
            }
            self._save_counters()
            self.process_stats["profiles"] += 1
        return {
            "id": profile_id,
            "human_id": human_id,
            "first_seen_at": clean["first_seen_at"],
            "cover_available": cover is not None,
        }

    def _allocate_recording_ids(self, details_count):
        with self.lock:
            result = {
                "recording_id": self.counters["next_recording_id"],
                "event_id": self.counters["next_event_id"],
                "action_detail_ids": list(range(
                    self.counters["next_detail_id"],
                    self.counters["next_detail_id"] + details_count
                )),
            }
            self.counters["next_recording_id"] += 1
            self.counters["next_event_id"] += 1
            self.counters["next_detail_id"] += details_count
            self._save_counters()
            return result

    def save_recording(self, manifest, parts_by_group):
        manifest, video_name, image_names = _validate_manifest(manifest, self.profiles)
        expected_names = [video_name] + image_names
        for group in ("original_files", "annotated_files"):
            parts = parts_by_group.get(group, [])
            names = [_basename(part["filename"], group) for part in parts]
            if len(names) != len(expected_names) or len(set(names)) != len(names):
                _error(422, "validation_error",
                       "{} must contain exactly the manifest files".format(group), group)
            if set(names) != set(expected_names):
                _error(422, "validation_error",
                       "{} filenames must match the manifest".format(group), group)
        stage = Path(tempfile.mkdtemp(prefix=".event-upload-", dir=str(self.data_dir)))
        try:
            total_bytes = [0]
            for group in ("original_files", "annotated_files"):
                version = "original" if group == "original_files" else "annotated"
                for part in parts_by_group[group]:
                    filename = part["filename"]
                    kind = "videos" if filename == video_name else "keyframes"
                    destination_dir = stage / version / kind
                    destination_dir.mkdir(parents=True, exist_ok=True)
                    destination = destination_dir / filename
                    self._copy_media(part, destination, total_bytes, group)
            with (stage / "manifest.json").open("w") as handle:
                json.dump(manifest, handle, ensure_ascii=False, separators=(",", ":"))
                handle.flush()
                os.fsync(handle.fileno())
            ids = self._allocate_recording_ids(len(image_names))
            final_path = self.event_dir / str(ids["event_id"])
            os.rename(str(stage), str(final_path))
            self.process_stats["recordings"] += 1
            return {
                "recording_id": ids["recording_id"],
                "event_id": ids["event_id"],
                "action": manifest["event"]["action"],
                "action_detail_ids": ids["action_detail_ids"],
            }
        except Exception:
            if stage.exists():
                shutil.rmtree(str(stage), ignore_errors=True)
            raise

    def _copy_media(self, part, destination, total_bytes, field):
        filename = part["filename"]
        content_type = part["content_type"]
        handle = part["handle"]
        handle.seek(0)
        prefix = handle.read(32)
        handle.seek(0)
        if filename.lower().endswith(".mp4"):
            if b"ftyp" not in prefix:
                _error(415, "unsupported_media_type", "MP4 file signature is missing", field)
            if content_type not in ("video/mp4", "application/octet-stream"):
                _error(415, "unsupported_media_type", "Video must use video/mp4", field)
        elif filename.lower().endswith(".jpg"):
            if not prefix.startswith(b"\xff\xd8\xff"):
                _error(415, "unsupported_media_type", "JPEG file signature is missing", field)
            if content_type not in ("image/jpeg", "application/octet-stream"):
                _error(415, "unsupported_media_type", "JPEG must use image/jpeg", field)
        elif filename.lower().endswith(".png"):
            if not prefix.startswith(b"\x89PNG\r\n\x1a\n"):
                _error(415, "unsupported_media_type", "PNG file signature is missing", field)
            if content_type not in ("image/png", "application/octet-stream"):
                _error(415, "unsupported_media_type", "PNG must use image/png", field)
        else:
            _error(415, "unsupported_media_type", "Unsupported media extension", field)
        size = 0
        with destination.open("wb") as output:
            while True:
                chunk = handle.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                total_bytes[0] += len(chunk)
                if total_bytes[0] > MAX_MEDIA_BYTES:
                    _error(413, "payload_too_large", "Media files exceed 64 MiB", field)
                output.write(chunk)
            output.flush()
            os.fsync(output.fileno())
        if size == 0:
            _error(422, "validation_error", "Media files must not be empty", field)


def _multipart_form(handler, content_length):
    content_type = handler.headers.get("Content-Type", "")
    if not content_type.lower().startswith("multipart/form-data;"):
        _error(415, "unsupported_media_type", "Expected multipart/form-data")
    try:
        form = cgi.FieldStorage(
            fp=handler.rfile,
            headers=handler.headers,
            environ={
                "REQUEST_METHOD": "POST",
                "CONTENT_TYPE": content_type,
                "CONTENT_LENGTH": str(content_length),
            },
            keep_blank_values=True,
        )
    except Exception:
        _error(422, "validation_error", "Malformed multipart/form-data")
    fields = {}
    for item in form.list or []:
        name = item.name
        if name is None and not item.filename and not item.value:
            continue
        if not name:
            _error(422, "validation_error", "Every form part must have a name")
        fields.setdefault(name, []).append(item)
    return fields


def _one_json_part(fields, name, max_bytes):
    items = fields.get(name, [])
    if len(items) != 1:
        _error(422, "validation_error", "{} must occur exactly once".format(name), name)
    item = items[0]
    if item.type != "application/json":
        _error(415, "unsupported_media_type", "{} must use application/json".format(name), name)
    item.file.seek(0)
    data = item.file.read(max_bytes + 1)
    if len(data) > max_bytes:
        _error(413, "payload_too_large", "{} exceeds the size limit".format(name), name)
    return _safe_json_loads(data, name)


def _cover_part(fields):
    items = fields.get("cover", [])
    if not items:
        return None
    if len(items) != 1:
        _error(422, "validation_error", "cover may occur at most once", "cover")
    item = items[0]
    if not item.filename:
        _error(422, "validation_error", "cover must be a file upload", "cover")
    name = _basename(item.filename, "cover")
    item.file.seek(0)
    payload = item.file.read(MAX_COVER_BYTES + 1)
    return name, item.type or "", payload[:32], payload


def _media_parts(fields, name):
    parts = []
    for item in fields.get(name, []):
        if not item.filename:
            _error(422, "validation_error", "{} must contain files".format(name), name)
        filename = _basename(item.filename, name)
        parts.append({
            "filename": filename,
            "content_type": item.type or "",
            "handle": item.file,
        })
    return parts


class Handler(BaseHTTPRequestHandler):
    server_version = "BayHackMock/1.0"
    sys_version = ""

    def log_message(self, format_string, *args):
        return

    def _request_id(self):
        supplied = self.headers.get("X-Request-ID", "")
        if REQUEST_ID_RE.match(supplied):
            return supplied
        return uuid.uuid4().hex

    def _send_json(self, status, value, request_id):
        payload = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("X-Request-ID", request_id)
        self.send_header("Connection", "close")
        self.end_headers()
        try:
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            pass
        self.close_connection = True

    def _send_error(self, error, request_id):
        body = {
            "code": error.code,
            "message": error.message,
            "request_id": request_id,
        }
        if error.details:
            body["details"] = error.details
        self._send_json(error.status, body, request_id)

    def _content_length(self, limit):
        raw = self.headers.get("Content-Length")
        if raw is None:
            _error(411, "length_required", "Content-Length is required")
        try:
            length = int(raw)
        except ValueError:
            _error(400, "invalid_content_length", "Invalid Content-Length")
        if length < 0:
            _error(400, "invalid_content_length", "Invalid Content-Length")
        if length > limit:
            _error(413, "payload_too_large", "Request body exceeds the size limit")
        return length

    def _json_body(self, limit):
        content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            _error(415, "unsupported_media_type", "Expected application/json")
        length = self._content_length(limit)
        data = self.rfile.read(length)
        if len(data) != length:
            _error(400, "incomplete_body", "Request body ended before Content-Length")
        return _safe_json_loads(data, "body")

    def _multipart(self, limit=MAX_MULTIPART_BYTES):
        length = self._content_length(limit)
        return _multipart_form(self, length)

    def _fault_injection(self):
        fault = self.headers.get("X-Mock-Fault", "").strip().lower()
        faults = {
            "unavailable": (503, "service_unavailable", "Injected mock service outage"),
            "conflict": (409, "mock_conflict", "Injected mock conflict"),
            "unsupported_media_type": (415, "unsupported_media_type",
                                       "Injected unsupported media type"),
            "validation_error": (422, "validation_error", "Injected validation error"),
            "payload_too_large": (413, "payload_too_large", "Injected payload size error"),
        }
        if fault in faults:
            status, code, message = faults[fault]
            self.close_connection = True
            raise ApiError(status, code, message)

    def do_GET(self):
        request_id = self._request_id()
        started = time.monotonic()
        path = urlsplit(self.path).path
        try:
            if path == "/healthz":
                self._send_json(200, {"status": "ok", "service": "bayhack-mock"}, request_id)
            elif path == "/__mock__/stats":
                service = self.server.service
                with service.lock:
                    stats = dict(service.process_stats)
                    stats["active_profiles"] = len(service.profiles)
                self._send_json(200, stats, request_id)
            else:
                raise ApiError(404, "not_found", "Route not found")
        except ApiError as error:
            self._send_error(error, request_id)
        finally:
            elapsed = (time.monotonic() - started) * 1000.0
            service = getattr(self.server, "service", None)
            if service is not None:
                with service.lock:
                    service.process_stats["requests"] += 1
            LOGGER.info("request_id=%s method=GET route=%s elapsed_ms=%.1f",
                        request_id, path, elapsed)

    def do_POST(self):
        request_id = self._request_id()
        started = time.monotonic()
        path = urlsplit(self.path).path
        status = 500
        code = "internal_error"
        try:
            self._fault_injection()
            service = self.server.service
            if path == "/api/v1/person-profiles/exists":
                body = self._json_body(1024 * 1024)
                result = service.check_exists(body)
                status = 200
                code = "ok"
            elif path == "/api/v1/person-profiles":
                fields = self._multipart(MAX_JSON_BYTES + MAX_COVER_BYTES + 1024 * 1024)
                allowed = {"profile", "cover"}
                extra = set(fields) - allowed
                if extra:
                    _error(422, "validation_error", "Unexpected form field {}".format(
                        sorted(extra)[0]), sorted(extra)[0])
                profile = _one_json_part(fields, "profile", MAX_JSON_BYTES)
                result = service.create_profile(profile, _cover_part(fields))
                status = 201
                code = "ok"
            elif path == "/api/v1/edge/recordings":
                fields = self._multipart()
                allowed = {"manifest", "original_files", "annotated_files"}
                extra = set(fields) - allowed
                if extra:
                    _error(422, "validation_error", "Unexpected form field {}".format(
                        sorted(extra)[0]), sorted(extra)[0])
                manifest = _one_json_part(fields, "manifest", MAX_JSON_BYTES)
                parts = {
                    "original_files": _media_parts(fields, "original_files"),
                    "annotated_files": _media_parts(fields, "annotated_files"),
                }
                result = service.save_recording(manifest, parts)
                status = 201
                code = "ok"
            else:
                raise ApiError(404, "not_found", "Route not found")
            self._send_json(status, result, request_id)
        except ApiError as error:
            status = error.status
            code = error.code
            self._send_error(error, request_id)
        except Exception:
            status = 500
            code = "internal_error"
            self._send_error(ApiError(500, code, "Mock server internal error"), request_id)
        finally:
            service = getattr(self.server, "service", None)
            if service is not None:
                with service.lock:
                    service.process_stats["requests"] += 1
            elapsed = (time.monotonic() - started) * 1000.0
            LOGGER.info("request_id=%s method=POST route=%s status=%d code=%s elapsed_ms=%.1f",
                        request_id, path, status, code, elapsed)


def main():
    project_root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description="Local mock for the proposed BayHack edge API")
    parser.add_argument("--host", default="127.0.0.1",
                        help="Bind address. The default listens on this machine only.")
    parser.add_argument("--port", type=int, default=18080)
    parser.add_argument("--data-dir", default=str(project_root / "var" / "mock-server"))
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    service = MockService(args.data_dir)
    server = ThreadedHTTPServer((args.host, args.port), Handler)
    server.service = service
    if args.host not in ("127.0.0.1", "::1", "localhost"):
        LOGGER.warning("host=%s exposes the unauthenticated mock on the network", args.host)
    LOGGER.info("listening at http://%s:%d with data_dir=%s",
                args.host, args.port, service.data_dir)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        LOGGER.info("shutdown requested")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()

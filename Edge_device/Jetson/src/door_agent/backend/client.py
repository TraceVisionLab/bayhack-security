"""Standard-library client for the proposed BayHack edge API.

This module speaks the proposal contract in openapi-edge-proposal.yaml. It is
not compatible with Backend v0.4.0.
"""

from __future__ import print_function

import http.client
import json
import logging
import math
import os
import re
import socket
import ssl
import struct
import time
import uuid
from datetime import datetime
from urllib.parse import urlsplit


DEFAULT_BASE_URL = "http://127.0.0.1:18080"
BASE_URL = os.environ.get("BAYHACK_BASE_URL", DEFAULT_BASE_URL).rstrip("/")
API_PREFIX = "/api/v1"
FEATURE_DIMENSION = 512
_TIMESTAMP_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,3})?Z$"
)
_VIDEO_NAME_RE = re.compile(r"^\d{8}T\d{9}Z_\d{8}T\d{9}Z\.mp4$")
_IMAGE_NAME_RE = re.compile(r"^\d{8}T\d{9}Z\.(?:jpg|png)$")
_LOGGER = logging.getLogger("door_agent.backend")


class BackendClientError(Exception):
    """Base error that never includes request bodies or media paths."""

    def __init__(self, message, status=None, request_id=None, code=None):
        Exception.__init__(self, message)
        self.status = status
        self.request_id = request_id
        self.code = code


class BackendHTTPError(BackendClientError):
    """The server returned an unexpected HTTP status or an API error."""


class BackendProtocolError(BackendClientError):
    """The server response did not match the proposal contract."""


class BackendTransportError(BackendClientError):
    """The request could not be completed at the transport layer."""


def _valid_identifier(value, field):
    if (not isinstance(value, str) or not value or len(value) > 100 or
            any(ord(char) < 32 or ord(char) == 127 for char in value)):
        raise ValueError("{} must be a non-empty string of at most 100 characters".format(field))


def _parse_timestamp(value, field):
    if not isinstance(value, str) or not _TIMESTAMP_RE.match(value):
        raise ValueError("{} must be a UTC timestamp ending in Z".format(field))
    try:
        if "." in value:
            return datetime.strptime(value, "%Y-%m-%dT%H:%M:%S.%fZ")
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        raise ValueError("{} is not a valid UTC timestamp".format(field))


def _validated_feature(feature, field):
    if not isinstance(feature, list) or len(feature) != FEATURE_DIMENSION:
        raise ValueError("{} must contain 512 feature values".format(field))
    values = []
    for index, value in enumerate(feature):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("{}[{}] must be numeric".format(field, index))
        try:
            value32 = struct.unpack("f", struct.pack("f", float(value)))[0]
        except (OverflowError, TypeError, ValueError, struct.error):
            raise ValueError("{}[{}] must be a finite float32".format(field, index))
        if not math.isfinite(value32):
            raise ValueError("{}[{}] must be a finite float32".format(field, index))
        values.append(value32)
    norm = math.sqrt(sum(value * value for value in values))
    if norm == 0.0 or abs(norm - 1.0) > 0.02:
        raise ValueError("{} must be non-zero and L2 normalized".format(field))


def validate_exists_payload(payload):
    """Validate proposal feature and timing requirements before sending."""
    if not isinstance(payload, dict):
        raise ValueError("exists payload must be an object")
    required = set(("camera_id", "action", "started_at", "ended_at",
                    "captured_at", "features"))
    allowed = required | set(("peers",))
    if not required.issubset(payload):
        raise ValueError("exists payload is missing required fields")
    if set(payload) - allowed:
        raise ValueError("exists payload contains unsupported fields")

    _valid_identifier(payload["camera_id"], "camera_id")
    action = payload["action"]
    if action not in ("in", "out", "interaction"):
        raise ValueError("action must be in, out, or interaction")
    start = _parse_timestamp(payload["started_at"], "started_at")
    end = _parse_timestamp(payload["ended_at"], "ended_at")
    if start >= end:
        raise ValueError("ended_at must be after started_at")

    times = payload["captured_at"]
    features = payload["features"]
    if not isinstance(times, list) or not 3 <= len(times) <= 5:
        raise ValueError("captured_at must contain 3 to 5 timestamps")
    if not isinstance(features, list) or not 3 <= len(features) <= 5:
        raise ValueError("features must contain 3 to 5 vectors")
    if len(times) != len(features):
        raise ValueError("captured_at and features must have the same length")
    parsed_times = [_parse_timestamp(value, "captured_at") for value in times]
    if any(parsed_times[index] >= parsed_times[index + 1]
           for index in range(len(parsed_times) - 1)):
        raise ValueError("captured_at values must be strictly increasing")
    if any(value < start or value > end for value in parsed_times):
        raise ValueError("captured_at values must be inside the event window")
    for index, feature in enumerate(features):
        _validated_feature(feature, "features[{}]".format(index))

    if action == "interaction":
        if "peers" not in payload:
            raise ValueError("peers is required for interaction")
        peers = payload["peers"]
        if not isinstance(peers, list) or len(peers) > 7:
            raise ValueError("peers must contain at most 7 tracks")
        for track_index, track in enumerate(peers):
            if not isinstance(track, list) or len(track) != len(times):
                raise ValueError("each peer must align with captured_at")
            for sample_index, feature in enumerate(track):
                if feature is not None:
                    _validated_feature(
                        feature, "peers[{}][{}]".format(track_index, sample_index))
    elif "peers" in payload:
        raise ValueError("peers is only allowed for interaction")
    return payload


def _json_bytes(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def _safe_request_id(value):
    if (not isinstance(value, str) or not value or len(value) > 100 or
            any(ord(char) < 33 or ord(char) > 126 for char in value)):
        return "-"
    return value


def _content_type_for(filename):
    extension = os.path.splitext(filename)[1].lower()
    if extension == ".mp4":
        return "video/mp4"
    if extension in (".jpg", ".jpeg"):
        return "image/jpeg"
    if extension == ".png":
        return "image/png"
    raise ValueError("unsupported media file type")


class _MultipartBody(object):
    """File-like multipart stream so recordings are not loaded into memory."""

    def __init__(self, segments, length, files):
        self._segments = segments
        self._length = length
        self._files = files
        self._index = 0
        self._offset = 0

    def read(self, size=-1):
        if size is None or size < 0:
            size = self._length
        if size == 0:
            return b""
        chunks = []
        remaining = size
        while remaining and self._index < len(self._segments):
            segment = self._segments[self._index]
            if isinstance(segment, bytes):
                chunk = segment[self._offset:self._offset + remaining]
                self._offset += len(chunk)
                if self._offset >= len(segment):
                    self._index += 1
                    self._offset = 0
            else:
                chunk = segment.read(remaining)
                if not chunk:
                    self._index += 1
                    self._offset = 0
                    continue
            chunks.append(chunk)
            remaining -= len(chunk)
        return b"".join(chunks)

    def close(self):
        for file_obj in self._files:
            try:
                file_obj.close()
            except Exception:
                pass


def _multipart_part_header(boundary, name, filename, content_type):
    # All names and filenames are validated ASCII tokens before reaching here.
    return ("--{}\r\nContent-Disposition: form-data; name=\"{}\"".format(
        boundary, name) +
        ("; filename=\"{}\"".format(filename) if filename is not None else "") +
        "\r\nContent-Type: {}\r\n\r\n".format(content_type)).encode("ascii")


def _build_multipart(parts):
    boundary = "bayhack-" + uuid.uuid4().hex
    segments = []
    opened_files = []
    total_length = 0
    try:
        for name, filename, content_type, value in parts:
            segments.append(_multipart_part_header(boundary, name, filename, content_type))
            total_length += len(segments[-1])
            if isinstance(value, bytes):
                segment = value
            else:
                segment = open(value, "rb")
                opened_files.append(segment)
                total_length += os.fstat(segment.fileno()).st_size
            segments.append(segment)
            segments.append(b"\r\n")
            total_length += (len(segment) if isinstance(segment, bytes) else 0) + 2
        ending = ("--{}--\r\n".format(boundary)).encode("ascii")
        segments.append(ending)
        total_length += len(ending)
        return boundary, _MultipartBody(segments, total_length, opened_files), total_length
    except Exception:
        for file_obj in opened_files:
            file_obj.close()
        raise


def _media_paths(paths, field_name):
    if not isinstance(paths, (list, tuple)) or not 1 <= len(paths) <= 6:
        raise ValueError("{} must contain 1 to 6 files".format(field_name))
    results = []
    seen = set()
    for path in paths:
        if not isinstance(path, str):
            try:
                path = os.fspath(path)
            except (TypeError, AttributeError):
                raise ValueError("{} contains an invalid file path".format(field_name))
        if not isinstance(path, str):
            raise ValueError("{} contains an invalid file path".format(field_name))
        filename = os.path.basename(path)
        if (not filename or filename in (".", "..") or "/" in filename or
                "\\" in filename or '"' in filename or
                any(ord(char) < 32 or ord(char) > 126 for char in filename)):
            raise ValueError("{} contains an invalid basename".format(field_name))
        if filename in seen:
            raise ValueError("{} contains duplicate basenames".format(field_name))
        seen.add(filename)
        if not os.path.isfile(path):
            raise ValueError("{} contains a missing file".format(field_name))
        _content_type_for(filename)
        results.append((path, filename))
    return results


def _validate_profile_payload(profile):
    if not isinstance(profile, dict):
        raise ValueError("profile must be an object")
    required = set(("camera_id", "action", "started_at", "ended_at",
                    "captured_at", "features", "first_seen_at"))
    if set(profile) != required:
        raise ValueError("profile has missing or unsupported fields")
    if profile["action"] != "in":
        raise ValueError("only action=in may create a profile")
    query = {key: profile[key] for key in (
        "camera_id", "action", "started_at", "ended_at", "captured_at", "features")}
    validate_exists_payload(query)
    first_seen = _parse_timestamp(profile["first_seen_at"], "first_seen_at")
    started_at = _parse_timestamp(profile["started_at"], "started_at")
    if first_seen > started_at:
        raise ValueError("first_seen_at must not be after started_at")


def _validate_exists_response(data):
    if not isinstance(data, dict):
        raise BackendProtocolError("exists response must be an object")
    required = ("exists", "human_id", "similarity", "metric", "decision")
    if any(key not in data for key in required):
        raise BackendProtocolError("exists response is missing required fields")
    if type(data["exists"]) is not bool:
        raise BackendProtocolError("exists response has an invalid exists value")
    if data["metric"] != "cosine":
        raise BackendProtocolError("exists response has an unsupported metric")
    if data["decision"] not in (
            "matched", "no_match", "ambiguous", "insufficient_support"):
        raise BackendProtocolError("exists response has an invalid decision")
    similarity = data["similarity"]
    if similarity is not None:
        try:
            similarity_value = float(similarity)
        except (OverflowError, TypeError, ValueError):
            similarity_value = float("nan")
        if (isinstance(similarity, bool) or not isinstance(similarity, (int, float)) or
                not math.isfinite(similarity_value) or
                not -1.0 <= similarity_value <= 1.0):
            raise BackendProtocolError("exists response has an invalid similarity")
    if data["decision"] == "matched":
        human_id = data["human_id"]
        if (data["exists"] is not True or not isinstance(human_id, str) or
                not human_id or len(human_id) > 100 or
                any(ord(char) < 32 or ord(char) == 127 for char in human_id) or
                similarity is None):
            raise BackendProtocolError("matched response requires exists, human_id and similarity")
    elif data["exists"] is not False or data["human_id"] is not None:
        raise BackendProtocolError("non-matched response must have exists=false and human_id=null")
    return data


def _validate_profile_response(data):
    if not isinstance(data, dict):
        raise BackendProtocolError("profile response must be an object")
    human_id = data.get("human_id")
    if (isinstance(data.get("id"), bool) or not isinstance(data.get("id"), int) or
            not isinstance(human_id, str) or not human_id or len(human_id) > 100 or
            any(ord(char) < 32 or ord(char) == 127 for char in human_id) or
            not isinstance(data.get("cover_available"), bool)):
        raise BackendProtocolError("profile response has invalid id or human_id")
    try:
        _parse_timestamp(data.get("first_seen_at"), "first_seen_at")
    except ValueError:
        raise BackendProtocolError("profile response has an invalid first_seen_at")
    return data


def _validate_recording_response(data, expected_action):
    if not isinstance(data, dict):
        raise BackendProtocolError("recording response must be an object")
    for key in ("recording_id", "event_id"):
        if isinstance(data.get(key), bool) or not isinstance(data.get(key), int):
            raise BackendProtocolError("recording response has an invalid {}".format(key))
    if data.get("action") != expected_action:
        raise BackendProtocolError("recording response action does not match request")
    detail_ids = data.get("action_detail_ids")
    if not isinstance(detail_ids, list) or len(detail_ids) > 5:
        raise BackendProtocolError("recording response has invalid action_detail_ids")
    if expected_action in ("in", "out") and detail_ids:
        raise BackendProtocolError("in/out response must not include action detail IDs")
    if any(isinstance(item, bool) or not isinstance(item, int) for item in detail_ids):
        raise BackendProtocolError("recording response has invalid action detail IDs")
    return data


class BackendClient(object):
    """HTTP client for the proposed API, using only Python standard modules."""

    def __init__(self, base_url=None, timeout=10.0):
        self.base_url = (base_url or BASE_URL).rstrip("/")
        self.timeout = float(timeout)
        parsed = urlsplit(self.base_url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError("base_url must be an absolute HTTP or HTTPS URL")
        if parsed.query or parsed.fragment:
            raise ValueError("base_url must not contain a query or fragment")
        self._scheme = parsed.scheme
        self._host = parsed.hostname
        self._port = parsed.port
        self._base_path = parsed.path.rstrip("/")

    def _request(self, path, expected_status, body, headers, body_stream=None,
                 response_validator=None):
        connection = None
        request_id = "-"
        status = "-"
        error_type = "-"
        started = time.monotonic()
        try:
            if self._scheme == "https":
                connection = http.client.HTTPSConnection(
                    self._host, self._port, timeout=self.timeout,
                    context=ssl.create_default_context())
            else:
                connection = http.client.HTTPConnection(
                    self._host, self._port, timeout=self.timeout)
            connection.request("POST", self._base_path + API_PREFIX + path,
                               body=body, headers=headers)
            response = connection.getresponse()
            status = response.status
            header_request_id = (response.getheader("X-Request-ID") or
                                 response.getheader("Request-ID"))
            request_id = _safe_request_id(header_request_id)
            raw = response.read()
            try:
                data = json.loads(raw.decode("utf-8")) if raw else None
            except (UnicodeDecodeError, ValueError):
                data = None
            if isinstance(data, dict):
                response_request_id = _safe_request_id(data.get("request_id"))
                if response_request_id != "-":
                    request_id = response_request_id
            if status != expected_status:
                code = data.get("code") if isinstance(data, dict) else None
                if isinstance(code, str) and re.match(r"^[A-Za-z0-9_.-]{1,80}$", code):
                    error_type = code
                else:
                    error_type = "HTTPError"
                raise BackendHTTPError(
                    "backend returned HTTP {}".format(status), status=status,
                    request_id=request_id, code=code)
            if not isinstance(data, dict):
                error_type = "ProtocolError"
                raise BackendProtocolError("backend returned an invalid JSON object",
                                           status=status, request_id=request_id)
            if response_validator is not None:
                data = response_validator(data)
            return data
        except BackendClientError as error:
            if error.status is not None:
                status = error.status
            if error.request_id:
                request_id = _safe_request_id(error.request_id)
            if error_type == "-":
                error_type = error.__class__.__name__
            raise
        except (OSError, http.client.HTTPException, socket.timeout, ssl.SSLError) as error:
            error_type = error.__class__.__name__
            raise BackendTransportError("backend request failed") from error
        finally:
            if connection is not None:
                connection.close()
            if body_stream is not None:
                body_stream.close()
            duration_ms = int((time.monotonic() - started) * 1000.0)
            _LOGGER.info("request_id=%s status=%s duration_ms=%d error_type=%s",
                         request_id, status, duration_ms, error_type)

    def exists(self, payload):
        validate_exists_payload(payload)
        data = self._request(
            "/person-profiles/exists", 200, _json_bytes(payload),
            {"Content-Type": "application/json", "Accept": "application/json"},
            response_validator=_validate_exists_response)
        return data

    def create_profile(self, profile, cover_path=None, idempotency_key=None):
        _validate_profile_payload(profile)
        self._validate_idempotency_key(idempotency_key)
        parts = [("profile", "profile.json", "application/json", _json_bytes(profile))]
        if cover_path is not None:
            if not isinstance(cover_path, str):
                try:
                    cover_path = os.fspath(cover_path)
                except (TypeError, AttributeError):
                    raise ValueError("cover_path must identify a PNG or JPEG file")
            if not isinstance(cover_path, str):
                raise ValueError("cover_path must identify a PNG or JPEG file")
            if not os.path.isfile(cover_path):
                raise ValueError("cover_path must identify an existing image")
            extension = os.path.splitext(cover_path)[1].lower()
            if extension not in (".jpg", ".jpeg", ".png"):
                raise ValueError("cover_path must identify a PNG or JPEG file")
            cover_type = "image/png" if extension == ".png" else "image/jpeg"
            cover_name = "cover.png" if extension == ".png" else "cover.jpg"
            parts.append(("cover", cover_name, cover_type, cover_path))
        boundary, stream, content_length = _build_multipart(parts)
        headers = {
            "Content-Type": "multipart/form-data; boundary={}".format(boundary),
            "Content-Length": str(content_length),
            "Accept": "application/json",
        }
        self._add_idempotency_key(headers, idempotency_key)
        return self._request("/person-profiles", 201, stream, headers, stream,
                             _validate_profile_response)

    def upload_recording(self, manifest, original_files, annotated_files,
                         idempotency_key=None):
        if not isinstance(manifest, dict):
            raise ValueError("manifest must be an object")
        recording = manifest.get("recording")
        event = manifest.get("event")
        if not isinstance(recording, dict) or not isinstance(event, dict):
            raise ValueError("manifest must contain recording and event objects")
        action = event.get("action")
        if action not in ("in", "out", "interaction"):
            raise ValueError("manifest event action is invalid")
        file_name = recording.get("file_name")
        if not isinstance(file_name, str) or not _VIDEO_NAME_RE.match(file_name):
            raise ValueError("recording.file_name must follow the proposal filename format")

        original = _media_paths(original_files, "original_files")
        annotated = _media_paths(annotated_files, "annotated_files")
        original_names = set(item[1] for item in original)
        annotated_names = set(item[1] for item in annotated)
        if original_names != annotated_names:
            raise ValueError("original_files and annotated_files must have matching basenames")
        if file_name not in original_names:
            raise ValueError("both file groups must contain recording.file_name")
        original_videos = [name for name in original_names if name.lower().endswith(".mp4")]
        annotated_videos = [name for name in annotated_names if name.lower().endswith(".mp4")]
        if original_videos != [file_name] or annotated_videos != [file_name]:
            raise ValueError("each file group must contain exactly the manifest video")

        expected_images = set()
        detail = manifest.get("action_detail")
        if action == "interaction":
            if not isinstance(detail, dict) or not isinstance(detail.get("images"), list):
                raise ValueError("interaction recordings require action_detail.images")
            for image_item in detail["images"]:
                if not isinstance(image_item, dict):
                    raise ValueError("action_detail.images items must be objects")
                image_name = image_item.get("file_name")
                if not isinstance(image_name, str) or not _IMAGE_NAME_RE.match(image_name):
                    raise ValueError("action_detail image filename is invalid")
                expected_images.add(image_name)
            if len(expected_images) != len(detail["images"]):
                raise ValueError("action_detail image filenames must be unique")
        elif detail not in (None,):
            raise ValueError("in/out recordings must not include action_detail")
        expected_names = expected_images | set((file_name,))
        if original_names != expected_names:
            raise ValueError("file groups must match the manifest video and image names")

        parts = [("manifest", "manifest.json", "application/json", _json_bytes(manifest))]
        for path, name in original:
            parts.append(("original_files", name, _content_type_for(name), path))
        for path, name in annotated:
            parts.append(("annotated_files", name, _content_type_for(name), path))
        self._validate_idempotency_key(idempotency_key)
        boundary, stream, content_length = _build_multipart(parts)
        headers = {
            "Content-Type": "multipart/form-data; boundary={}".format(boundary),
            "Content-Length": str(content_length),
            "Accept": "application/json",
        }
        self._add_idempotency_key(headers, idempotency_key)
        return self._request(
            "/edge/recordings", 201, stream, headers, stream,
            lambda data: _validate_recording_response(data, action))

    @staticmethod
    def _validate_idempotency_key(value):
        if value is None:
            return
        if (not isinstance(value, str) or not value or len(value) > 200 or
                any(ord(char) < 33 or ord(char) > 126 for char in value)):
            raise ValueError("idempotency_key must be a printable ASCII string")

    @staticmethod
    def _add_idempotency_key(headers, value):
        if value is None:
            return
        BackendClient._validate_idempotency_key(value)
        headers["Idempotency-Key"] = value

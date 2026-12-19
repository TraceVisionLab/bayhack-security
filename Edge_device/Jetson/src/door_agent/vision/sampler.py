"""Quality-gated person crop sampling for identity requests.

Each sampler belongs to one local track. It keeps only real crops encoded as
lossless PNG bytes, then runs OSNet on at most five event-window selections.
"""

import hashlib
import math

from .inference import _numpy, _opencv
from .reid import FEATURE_DIM, crop_person


DEFAULT_QUALITY_SETTINGS = {
    "min_height": 120,
    "min_width": 32,
    "min_blur": 18.0,
    "min_detection_conf": 0.30,
    "joint_conf": 0.35,
    "minimum_torso_joints": 2,
    "max_overlap": 0.35,
    "minimum_selection_quality": 0.40,
    "blur_saturation": 150.0,
    "size_saturation": 0.60,
    "edge_penalty": 0.65,
}

DEFAULT_SELECTION_SETTINGS = {
    "minimum": 3,
    "maximum": 5,
    "min_gap_ms": 200,
    "candidate_bin_ms": 200,
    "candidate_limit": 48,
    "consistency_similarity": 0.55,
    "consistency_fraction": 0.60,
    "quality_weight": 0.75,
    "diversity_weight": 0.15,
    "time_weight": 0.10,
    "unit_norm_tolerance": 0.001,
}


def _finite_number(value):
    return (not isinstance(value, bool) and
            isinstance(value, (int, float)) and math.isfinite(float(value)))


def _merge_settings(defaults, incoming, section_name):
    result = dict(defaults)
    if incoming is None:
        return result
    if not isinstance(incoming, dict):
        raise ValueError("{} settings must be a dictionary".format(section_name))
    unknown = set(incoming) - set(defaults)
    if unknown:
        raise ValueError("Unknown {} settings: {}".format(
            section_name, ", ".join(sorted(unknown))))
    result.update(incoming)
    return result


def _validate_settings(quality, selection):
    for name in ("min_height", "min_width", "minimum_torso_joints"):
        value = quality[name]
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError("{} must be a nonnegative integer".format(name))
    for name in ("min_blur", "min_detection_conf", "joint_conf", "max_overlap",
                 "minimum_selection_quality", "blur_saturation", "size_saturation",
                 "edge_penalty"):
        value = quality[name]
        if not _finite_number(value) or float(value) < 0:
            raise ValueError("{} must be finite and nonnegative".format(name))
    for name in ("min_detection_conf", "joint_conf", "max_overlap",
                 "minimum_selection_quality", "edge_penalty"):
        if quality[name] > 1:
            raise ValueError("{} must be between 0 and 1".format(name))
    if quality["blur_saturation"] <= 0 or quality["size_saturation"] <= 0:
        raise ValueError("blur_saturation and size_saturation must be positive")
    if (isinstance(selection["minimum"], bool) or
            not isinstance(selection["minimum"], int) or
            selection["minimum"] != 3):
        raise ValueError("identity sampling requires at least three selected crops")
    if (isinstance(selection["maximum"], bool) or
            not isinstance(selection["maximum"], int) or
            not 3 <= selection["maximum"] <= 5):
        raise ValueError("maximum must be an integer from 3 to 5")
    for name in ("min_gap_ms", "candidate_bin_ms", "candidate_limit"):
        value = selection[name]
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise ValueError("{} must be a positive integer".format(name))
    for name in ("consistency_similarity", "consistency_fraction",
                 "quality_weight", "diversity_weight", "time_weight",
                 "unit_norm_tolerance"):
        value = selection[name]
        if not _finite_number(value):
            raise ValueError("{} must be finite".format(name))
    if not -1.0 <= selection["consistency_similarity"] <= 1.0:
        raise ValueError("consistency_similarity must be between -1 and 1")
    if not 0.5 <= selection["consistency_fraction"] <= 1.0:
        raise ValueError("consistency_fraction must be between 0.5 and 1")
    if min(selection["quality_weight"], selection["diversity_weight"],
           selection["time_weight"]) < 0:
        raise ValueError("selection weights must be nonnegative")
    if selection["quality_weight"] + selection["time_weight"] <= 0:
        raise ValueError("quality_weight and time_weight cannot both be zero")
    if selection["unit_norm_tolerance"] <= 0:
        raise ValueError("unit_norm_tolerance must be positive")


class CandidateSampler(object):
    """Collect and select person crops for one track.

    ``add`` is called for observed detections while a track is active. It
    rejects uncalibrated, low-quality, duplicate or over-budget candidates
    with a stable reason code. ``select`` filters by the confirmed event time
    window and invokes ``encoder.encode`` once for the chosen three to five
    crops. It returns separate unit vectors and never averages them.

    The sampler starts uncalibrated. Set ``calibrated=True`` only after the
    physical entry direction has been checked against known in/out footage.
    """

    def __init__(self, track_id=None, settings=None, calibrated=False):
        if not isinstance(calibrated, bool):
            raise ValueError("calibrated must be a boolean")
        if settings is not None and not isinstance(settings, dict):
            raise ValueError("settings must be a dictionary")
        if settings and ("a_quality" in settings or "a_keyframes" in settings):
            quality_settings = settings.get("a_quality")
            selection_settings = settings.get("a_keyframes")
        else:
            quality_settings = settings
            selection_settings = None
        self.quality = _merge_settings(
            DEFAULT_QUALITY_SETTINGS, quality_settings, "quality")
        self.selection = _merge_settings(
            DEFAULT_SELECTION_SETTINGS, selection_settings, "selection")
        _validate_settings(self.quality, self.selection)
        self.track_id = track_id
        self.calibrated = calibrated
        self._candidates = []
        self._last_time_ms = None

    @property
    def candidate_count(self):
        return len(self._candidates)

    def set_calibrated(self, calibrated):
        if not isinstance(calibrated, bool):
            raise ValueError("calibrated must be a boolean")
        self.calibrated = calibrated
        if not calibrated:
            self.reset()

    def reset(self):
        self._candidates = []
        self._last_time_ms = None

    def add(self, frame, person, others, time_ms, calibrated=None):
        """Quality-check and cache one real observed crop as lossless PNG."""
        np = _numpy()
        cv2 = _opencv()
        is_calibrated = self.calibrated if calibrated is None else calibrated
        if not isinstance(is_calibrated, bool):
            raise ValueError("calibrated must be a boolean")
        if not is_calibrated:
            return self._failure("direction_not_calibrated")
        if not _finite_number(time_ms):
            return self._failure("invalid_source_time")
        time_ms = float(time_ms)
        if self._last_time_ms is not None and time_ms <= self._last_time_ms:
            return self._failure("non_monotonic_source_time")
        self._last_time_ms = time_ms

        if not isinstance(person, dict):
            return self._failure("invalid_detection")
        box = person.get("box")
        confidence = person.get("confidence")
        if not isinstance(box, (list, tuple)) or len(box) < 4:
            return self._failure("invalid_person_box")
        try:
            coordinates = [float(value) for value in box[:4]]
            confidence = float(confidence)
        except (TypeError, ValueError):
            return self._failure("invalid_detection_values")
        if (not all(math.isfinite(value) for value in coordinates) or
                not math.isfinite(confidence) or not 0.0 <= confidence <= 1.0):
            return self._failure("invalid_detection_values")
        if coordinates[2] <= coordinates[0] or coordinates[3] <= coordinates[1]:
            return self._failure("invalid_person_box")
        person_track_id = person.get("track_id")
        if (person_track_id is None or isinstance(person_track_id, bool) or
                not isinstance(person_track_id, (str, int)) or
                (isinstance(person_track_id, str) and not person_track_id)):
            return self._failure("missing_track_id")
        if self.track_id is None:
            self.track_id = person_track_id
        elif str(person_track_id) != str(self.track_id):
            return self._failure("track_id_mismatch")
        if confidence < self.quality["min_detection_conf"]:
            return self._failure("low_detection_confidence")

        image = np.asarray(frame)
        if image.ndim != 3 or image.shape[2] != 3 or image.dtype != np.uint8:
            return self._failure("invalid_source_frame")
        frame_height, frame_width = image.shape[:2]
        crop = crop_person(image, coordinates)
        if crop is None or crop.size == 0:
            return self._failure("empty_person_crop")
        crop_height, crop_width = crop.shape[:2]
        if crop_height < self.quality["min_height"]:
            return self._failure("person_crop_too_short", {
                "height": int(crop_height), "width": int(crop_width)})
        if crop_width < self.quality["min_width"]:
            return self._failure("person_crop_too_narrow", {
                "height": int(crop_height), "width": int(crop_width)})

        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        blur = float(cv2.Laplacian(gray, cv2.CV_64F).var())
        if not math.isfinite(blur) or blur < self.quality["min_blur"]:
            return self._failure("person_crop_too_blurry", {
                "height": int(crop_height), "width": int(crop_width),
                "blur": blur if math.isfinite(blur) else None})

        torso_count = self._torso_joint_count(
            person.get("keypoints"), self.quality["joint_conf"])
        if torso_count < self.quality["minimum_torso_joints"]:
            return self._failure("insufficient_torso_keypoints", {
                "torso_joints": torso_count})

        overlap = self._max_occlusion(coordinates, person_track_id, others)
        if overlap > self.quality["max_overlap"]:
            return self._failure("person_occluded", {
                "overlap_fraction": round(overlap, 4)})

        x1, y1, x2, y2 = coordinates
        box_area = max(1.0, (x2 - x1) * (y2 - y1))
        visible_area = float(crop_width * crop_height)
        truncation = min(1.0, max(0.0, 1.0 - visible_area / box_area))
        touches_edge = (x1 <= 2.0 or y1 <= 2.0 or
                        x2 >= frame_width - 2.0 or y2 >= frame_height - 2.0)
        sharpness_score = min(1.0, blur / self.quality["blur_saturation"])
        size_score = min(
            1.0, float(crop_height) /
            max(float(frame_height) * self.quality["size_saturation"], 1.0))
        selection_quality = (
            0.45 * sharpness_score + 0.30 * size_score + 0.25 * confidence)
        selection_quality *= (1.0 - overlap)
        if touches_edge:
            selection_quality *= self.quality["edge_penalty"]
        if selection_quality < self.quality["minimum_selection_quality"]:
            return self._failure("low_selection_quality", {
                "selection_quality": round(selection_quality, 4),
                "touches_frame_edge": bool(touches_edge),
                "truncation_fraction": round(truncation, 4),
                "overlap_fraction": round(overlap, 4),
            })

        encoded_ok, encoded = cv2.imencode(
            ".png", crop, [cv2.IMWRITE_PNG_COMPRESSION, 1])
        if not encoded_ok or encoded is None:
            return self._failure("png_encode_failed")
        png_bytes = encoded.tostring()
        crop_hash = hashlib.sha256(
            str(crop.shape).encode("ascii") + crop.tostring()).hexdigest()
        quality = {
            "height": int(crop_height),
            "width": int(crop_width),
            "blur": round(blur, 3),
            "selection_quality": float(selection_quality),
            "occlusion_fraction": float(overlap),
            "torso_joints": int(torso_count),
            "touches_frame_edge": bool(touches_edge),
            "truncation_fraction": float(truncation),
        }
        candidate = {
            "time_ms": time_ms,
            "bin": int(math.floor(time_ms / self.selection["candidate_bin_ms"])),
            "crop_sha256": crop_hash,
            "png": png_bytes,
            "quality": quality,
            "track_id": self.track_id,
        }

        duplicate = next((item for item in self._candidates
                          if item["crop_sha256"] == crop_hash), None)
        if duplicate is not None:
            if selection_quality <= duplicate["quality"]["selection_quality"]:
                return self._failure("duplicate_crop", quality)
            self._candidates.remove(duplicate)

        same_bin = next((item for item in self._candidates
                         if item["bin"] == candidate["bin"]), None)
        if same_bin is not None:
            if selection_quality <= same_bin["quality"]["selection_quality"]:
                return self._failure("lower_quality_in_time_bin", quality)
            self._candidates.remove(same_bin)

        self._candidates.append(candidate)
        self._candidates.sort(key=lambda item: item["time_ms"])
        limit = self.selection["candidate_limit"]
        if len(self._candidates) > limit:
            weakest = min(
                range(len(self._candidates)),
                key=lambda index: self._candidates[index]["quality"]["selection_quality"])
            removed = self._candidates.pop(weakest)
            if removed is candidate:
                return self._failure("candidate_limit_reached", quality)
        return {
            "accepted": True,
            "reason": "candidate_cached",
            "time_ms": time_ms,
            "quality": quality,
            "candidate_count": len(self._candidates),
        }

    def select(self, event_start_ms, event_end_ms, encoder, calibrated=None):
        """Select an event-window subset and encode only those three to five crops."""
        np = _numpy()
        cv2 = _opencv()
        is_calibrated = self.calibrated if calibrated is None else calibrated
        if not isinstance(is_calibrated, bool):
            raise ValueError("calibrated must be a boolean")
        if not is_calibrated:
            return self._selection_failure("direction_not_calibrated")
        if not _finite_number(event_start_ms) or not _finite_number(event_end_ms):
            return self._selection_failure("invalid_event_time_window")
        start_ms = float(event_start_ms)
        end_ms = float(event_end_ms)
        if end_ms < start_ms:
            return self._selection_failure("invalid_event_time_window")
        if encoder is None or not callable(getattr(encoder, "encode", None)):
            return self._selection_failure("osnet_encoder_unavailable")

        eligible = [item for item in self._candidates
                    if start_ms <= item["time_ms"] <= end_ms]
        if not eligible:
            return self._selection_failure(
                "no_candidates_in_event_window", candidate_count=0)
        chosen, reason = self._select_candidates(eligible, start_ms, end_ms)
        if len(chosen) < self.selection["minimum"]:
            return self._selection_failure(
                reason, candidate_count=len(eligible),
                selected_count=len(chosen), required=self.selection["minimum"])

        crops = []
        for candidate in chosen:
            buffer = np.frombuffer(candidate["png"], dtype=np.uint8)
            crop = cv2.imdecode(buffer, cv2.IMREAD_COLOR)
            if crop is None or crop.size == 0:
                return self._selection_failure("cached_crop_decode_failed")
            crops.append(crop)

        try:
            encoded = encoder.encode(crops)
        except Exception as exc:
            return self._selection_failure(
                "osnet_encoding_failed", error_type=type(exc).__name__)
        features = np.asarray(encoded)
        if features.dtype != np.float32:
            return self._selection_failure("invalid_feature_dtype")
        if features.shape != (len(chosen), FEATURE_DIM):
            return self._selection_failure("invalid_feature_shape", feature_shape=list(
                features.shape))
        if not np.isfinite(features).all():
            return self._selection_failure("non_finite_feature")

        norms = np.linalg.norm(features, axis=1)
        if not np.isfinite(norms).all() or np.any(norms <= 1e-8):
            return self._selection_failure("zero_or_invalid_feature_norm")
        if np.any(np.abs(norms - 1.0) > self.selection["unit_norm_tolerance"]):
            return self._selection_failure("feature_not_l2_normalized")

        similarity = np.dot(features, features.T)
        if not np.isfinite(similarity).all():
            return self._selection_failure("non_finite_feature_similarity")
        support = (similarity >= self.selection["consistency_similarity"]).sum(axis=1)
        medoid_index = int(np.argmax(support))
        inlier_indices = [index for index in range(len(chosen))
                          if similarity[medoid_index, index] >=
                          self.selection["consistency_similarity"]]
        if (len(inlier_indices) < self.selection["minimum"] or
                len(inlier_indices) < self.selection["consistency_fraction"] * len(chosen)):
            return self._selection_failure(
                "inconsistent_track_appearance",
                candidate_count=len(eligible), selected_count=len(chosen),
                consistent_count=len(inlier_indices))

        samples = []
        for index in inlier_indices:
            candidate = chosen[index]
            samples.append({
                "time_ms": candidate["time_ms"],
                "crop": crops[index],
                "quality": dict(candidate["quality"]),
                "feature": features[index],
            })
        samples.sort(key=lambda item: item["time_ms"])
        result_features = np.empty((len(samples), FEATURE_DIM), dtype=np.float32)
        for index, sample in enumerate(samples):
            result_features[index] = sample["feature"]
        return {
            "ok": True,
            "reason": "selected",
            "track_id": self.track_id,
            "samples": samples,
            "features": result_features,
            "candidate_count": len(eligible),
            "encoded_count": len(chosen),
            "consistent_count": len(samples),
            "consistency_similarity": float(
                similarity[medoid_index, inlier_indices].min()),
        }

    def _select_candidates(self, candidates, start_ms, end_ms):
        minimum = self.selection["minimum"]
        maximum = self.selection["maximum"]
        if len(candidates) < minimum:
            return list(candidates), "insufficient_quality_frames"

        ranked = sorted(
            candidates,
            key=lambda item: item["quality"]["selection_quality"],
            reverse=True)
        chosen = [ranked[0]]
        span = max(1000.0, end_ms - start_ms)
        quality_weight = self.selection["quality_weight"]
        time_weight = self.selection["time_weight"]
        weight_total = quality_weight + time_weight
        while len(chosen) < maximum:
            available = []
            for candidate in ranked:
                if any(candidate is selected for selected in chosen):
                    continue
                if any(candidate["crop_sha256"] == selected["crop_sha256"]
                       for selected in chosen):
                    continue
                if any(abs(candidate["time_ms"] - selected["time_ms"]) <
                       self.selection["min_gap_ms"] for selected in chosen):
                    continue
                available.append(candidate)
            if not available:
                break

            def score(candidate):
                separation = min(
                    abs(candidate["time_ms"] - selected["time_ms"])
                    for selected in chosen) / span
                separation = min(1.0, separation)
                quality = candidate["quality"]["selection_quality"]
                return (quality_weight * quality + time_weight * separation) / weight_total

            chosen.append(max(available, key=score))
        chosen.sort(key=lambda item: item["time_ms"])
        if len(chosen) < minimum:
            return chosen, "insufficient_distinct_spaced_frames"
        return chosen, "selected"

    @staticmethod
    def _torso_joint_count(keypoints, joint_confidence):
        try:
            if keypoints is None or len(keypoints) <= 12:
                return 0
        except TypeError:
            return 0
        count = 0
        for index in (5, 6, 11, 12):
            try:
                confidence = float(keypoints[index][2])
            except (IndexError, TypeError, ValueError):
                continue
            if math.isfinite(confidence) and confidence >= joint_confidence:
                count += 1
        return count

    @staticmethod
    def _max_occlusion(box, track_id, others):
        x1, y1, x2, y2 = box
        area = max(1.0, (x2 - x1) * (y2 - y1))
        maximum = 0.0
        if others is None:
            return maximum
        for other in others:
            if not isinstance(other, dict):
                continue
            if str(other.get("track_id")) == str(track_id):
                continue
            other_box = other.get("box")
            if not isinstance(other_box, (list, tuple)) or len(other_box) < 4:
                continue
            try:
                ox1, oy1, ox2, oy2 = [float(value) for value in other_box[:4]]
            except (TypeError, ValueError):
                continue
            if not all(math.isfinite(value) for value in (ox1, oy1, ox2, oy2)):
                continue
            intersection = max(0.0, min(x2, ox2) - max(x1, ox1)) * max(
                0.0, min(y2, oy2) - max(y1, oy1))
            maximum = max(maximum, intersection / area)
        return min(1.0, maximum)

    @staticmethod
    def _failure(reason, quality=None):
        result = {"accepted": False, "reason": reason}
        if quality is not None:
            result["quality"] = quality
        return result

    def _selection_failure(self, reason, **details):
        result = {"ok": False, "reason": reason, "track_id": self.track_id}
        result.update(details)
        return result

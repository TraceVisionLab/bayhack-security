"""Write synchronized original and annotated H.264 MP4 recordings.

Both encoders consume each FramePacket once and in order. The original writer
receives the untouched BGR image. Drawing runs on a separate image copy. Only
H.264 fourcc tags are considered, so this module never falls back to MP4V.
"""

from __future__ import print_function

import math
import os


DEFAULT_H264_CODECS = ("H264", "avc1", "X264")
_ALLOWED_H264_CODECS = frozenset(("H264", "h264", "avc1", "AVC1", "X264", "x264"))


class PairedEncoderError(RuntimeError):
    """Base class for paired video encoding failures."""


class EncoderInitializationError(PairedEncoderError):
    """No requested H.264 encoder could open both output files."""


class EncoderWriteError(PairedEncoderError):
    """A paired frame could not be written safely."""


class EncoderTimelineError(PairedEncoderError):
    """An input frame would break the ordered shared timeline."""


def _is_finite_number(value):
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError, OverflowError):
        return False


def _frame_size_from_image(image):
    shape = getattr(image, "shape", None)
    if shape is None or len(shape) != 3 or shape[2] != 3:
        raise ValueError("FramePacket.image must be a BGR image with three channels")
    height = int(shape[0])
    width = int(shape[1])
    if width < 1 or height < 1:
        raise ValueError("FramePacket.image has invalid dimensions")
    dtype = getattr(image, "dtype", None)
    if dtype is not None and str(dtype) != "uint8":
        raise ValueError("FramePacket.image must use uint8 pixels")
    return width, height


class PairedVideoEncoder(object):
    """Encode one event into original and annotated MP4 files.

    Args:
        original_path: Destination for unmodified BGR frames.
        annotated_path: Destination for frames rendered from copies.
        fps: Constant frame rate passed to OpenCV's VideoWriter.
        frame_size: Optional ``(width, height)``. Inferred from the first frame
            when omitted.
        codec_candidates: H.264 fourcc tags tried in order. Other codecs are
            rejected, including MP4V.
        writer_factory: Optional OpenCV VideoWriter replacement, for testing.
        fourcc_factory: Optional replacement for VideoWriter_fourcc.

    ``draw_callback`` passed to :meth:`write` receives ``(frame_copy,
    frame_packet)``. It may draw into the copy and return None, or return a
    replacement BGR image. It must not run inference or mutate the packet as
    part of normal use.
    """

    def __init__(self, original_path, annotated_path, fps, frame_size=None,
                 codec_candidates=DEFAULT_H264_CODECS, writer_factory=None,
                 fourcc_factory=None):
        if not isinstance(original_path, str) or not isinstance(annotated_path, str):
            raise TypeError("output paths must be strings")
        if os.path.abspath(original_path) == os.path.abspath(annotated_path):
            raise ValueError("original and annotated output paths must differ")
        if os.path.basename(original_path) != os.path.basename(annotated_path):
            raise ValueError("paired outputs must use the same basename")
        if (os.path.splitext(original_path)[1].lower() != ".mp4" or
                os.path.splitext(annotated_path)[1].lower() != ".mp4"):
            raise ValueError("paired outputs must use the .mp4 extension")
        if isinstance(fps, bool) or not _is_finite_number(fps) or float(fps) <= 0:
            raise ValueError("fps must be a positive finite number")
        if float(fps) > 240.0:
            raise ValueError("fps must not exceed 240")

        if frame_size is not None:
            if (not isinstance(frame_size, (tuple, list)) or len(frame_size) != 2 or
                    any(isinstance(item, bool) or not isinstance(item, int) or item < 1
                        for item in frame_size)):
                raise ValueError("frame_size must be (width, height) in pixels")
            frame_size = (int(frame_size[0]), int(frame_size[1]))

        codecs = tuple(codec_candidates)
        if not codecs:
            raise ValueError("at least one H.264 codec candidate is required")
        for codec in codecs:
            if codec not in _ALLOWED_H264_CODECS:
                raise ValueError("codec candidates must contain H.264 tags only")

        if writer_factory is None or fourcc_factory is None:
            try:
                import cv2
            except ImportError as error:
                raise EncoderInitializationError(
                    "OpenCV is required to initialize the video encoder") from error
            if writer_factory is None:
                writer_factory = cv2.VideoWriter
            if fourcc_factory is None:
                fourcc_factory = cv2.VideoWriter_fourcc

        self.original_path = original_path
        self.annotated_path = annotated_path
        self.fps = float(fps)
        self.frame_size = frame_size
        self.codec_candidates = codecs
        self._writer_factory = writer_factory
        self._fourcc_factory = fourcc_factory
        self._original_writer = None
        self._annotated_writer = None
        self._selected_codec = None
        self._closed = False
        self._failed = False
        self._frame_count = 0
        self._timeline = []
        self._last_sequence = None
        self._last_pts_ms = None
        self._last_utc_seconds = None

    @property
    def selected_codec(self):
        return self._selected_codec

    @property
    def frame_count(self):
        return self._frame_count

    @property
    def timeline(self):
        """Return a copy of the packet sequence and source PTS written so far."""
        return list(self._timeline)

    @property
    def failed(self):
        return self._failed

    def _make_parent_directories(self):
        for path in (self.original_path, self.annotated_path):
            parent = os.path.dirname(os.path.abspath(path))
            if not os.path.isdir(parent):
                os.makedirs(parent)

    @staticmethod
    def _writer_opened(writer):
        if writer is None:
            return False
        is_opened = getattr(writer, "isOpened", None)
        if not callable(is_opened):
            return False
        try:
            return bool(is_opened())
        except Exception:
            return False

    @staticmethod
    def _release(writer):
        if writer is None:
            return
        release = getattr(writer, "release", None)
        if callable(release):
            release()

    def _initialize_writers(self, frame_size):
        if self.frame_size is not None and self.frame_size != frame_size:
            raise EncoderInitializationError(
                "input frame dimensions do not match configured frame_size")
        self.frame_size = frame_size
        try:
            self._make_parent_directories()
        except OSError as error:
            raise EncoderInitializationError(
                "could not prepare output directories ({})".format(
                    type(error).__name__)) from error
        failures = []

        for codec in self.codec_candidates:
            original_writer = None
            annotated_writer = None
            try:
                fourcc = self._fourcc_factory(*codec)
                original_writer = self._writer_factory(
                    self.original_path, fourcc, self.fps, frame_size)
                annotated_writer = self._writer_factory(
                    self.annotated_path, fourcc, self.fps, frame_size)
                original_open = self._writer_opened(original_writer)
                annotated_open = self._writer_opened(annotated_writer)
                if original_open and annotated_open:
                    self._original_writer = original_writer
                    self._annotated_writer = annotated_writer
                    self._selected_codec = codec
                    return
                failures.append("{}: original={}, annotated={}".format(
                    codec, "open" if original_open else "closed",
                    "open" if annotated_open else "closed"))
            except Exception as error:
                failures.append("{}: {}".format(codec, type(error).__name__))
            finally:
                if self._original_writer is None:
                    for writer in (original_writer, annotated_writer):
                        try:
                            self._release(writer)
                        except Exception:
                            pass

        raise EncoderInitializationError(
            "no H.264 codec opened both MP4 outputs ({})".format(
                "; ".join(failures)))

    @staticmethod
    def _packet_timing(packet):
        sequence = getattr(packet, "sequence", None)
        pts_ms = getattr(packet, "pts_ms", None)
        utc_timestamp = getattr(packet, "utc_timestamp", None)
        if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 0:
            raise EncoderTimelineError("FramePacket.sequence must be a nonnegative integer")
        if isinstance(pts_ms, bool) or not _is_finite_number(pts_ms) or float(pts_ms) < 0:
            raise EncoderTimelineError("FramePacket.pts_ms must be finite and nonnegative")
        if utc_timestamp is None or not callable(getattr(utc_timestamp, "timestamp", None)):
            raise EncoderTimelineError("FramePacket.utc_timestamp must be a timezone-aware datetime")
        try:
            utc_seconds = float(utc_timestamp.timestamp())
        except (OverflowError, OSError, TypeError, ValueError):
            raise EncoderTimelineError("FramePacket.utc_timestamp is invalid")
        if not _is_finite_number(utc_seconds):
            raise EncoderTimelineError("FramePacket.utc_timestamp is invalid")
        if (getattr(utc_timestamp, "tzinfo", None) is None or
                utc_timestamp.utcoffset() is None):
            raise EncoderTimelineError("FramePacket.utc_timestamp must include a timezone")
        return sequence, float(pts_ms), utc_timestamp, utc_seconds

    def _validate_timing(self, timing):
        sequence, pts_ms, utc_timestamp, utc_seconds = timing
        if self._last_sequence is not None and sequence != self._last_sequence + 1:
            raise EncoderTimelineError("FramePacket sequence has a gap or duplicate")
        if self._last_pts_ms is not None and pts_ms <= self._last_pts_ms:
            raise EncoderTimelineError("FramePacket PTS must be strictly increasing")
        if (self._last_utc_seconds is not None and
                utc_seconds <= self._last_utc_seconds):
            raise EncoderTimelineError("FramePacket UTC timestamps must be strictly increasing")

    def _check_writer_after_write(self, writer, label):
        if not self._writer_opened(writer):
            self._failed = True
            raise EncoderWriteError("{} H.264 writer failed while writing".format(label))

    def write(self, packet, draw_callback):
        """Write one raw FramePacket and its rendered copy as a synchronized pair."""
        if self._closed:
            raise EncoderWriteError("encoder is closed")
        if self._failed:
            raise EncoderWriteError("encoder is in a failed state")
        if not callable(draw_callback):
            raise TypeError("draw_callback must be callable")
        if not hasattr(packet, "image"):
            raise TypeError("packet must provide an image")

        try:
            timing = self._packet_timing(packet)
            self._validate_timing(timing)
        except EncoderTimelineError:
            self._failed = True
            self._release_active_writers()
            raise
        image = packet.image
        try:
            frame_size = _frame_size_from_image(image)
        except ValueError as error:
            self._failed = True
            self._release_active_writers()
            raise EncoderWriteError("invalid BGR frame in packet") from error
        if self.frame_size is None or self._original_writer is None:
            try:
                self._initialize_writers(frame_size)
            except EncoderInitializationError:
                self._failed = True
                raise
        elif self.frame_size != frame_size:
            self._failed = True
            raise EncoderWriteError("input frame dimensions changed during recording")

        try:
            self._original_writer.write(image)
            self._check_writer_after_write(self._original_writer, "original")

            copy_method = getattr(image, "copy", None)
            if not callable(copy_method):
                raise EncoderWriteError("FramePacket.image cannot be copied for annotation")
            annotated_image = copy_method()
            rendered = draw_callback(annotated_image, packet)
            if rendered is not None:
                annotated_image = rendered
            if annotated_image is image:
                raise EncoderWriteError("draw_callback returned the unmodified source frame")
            if _frame_size_from_image(annotated_image) != frame_size:
                raise EncoderWriteError("draw_callback changed the frame dimensions")

            self._annotated_writer.write(annotated_image)
            self._check_writer_after_write(self._annotated_writer, "annotated")
        except EncoderWriteError:
            self._failed = True
            self._release_active_writers()
            raise
        except Exception as error:
            self._failed = True
            self._release_active_writers()
            raise EncoderWriteError(
                "paired H.264 frame write failed ({})".format(type(error).__name__)) from error

        sequence, pts_ms, utc_timestamp, utc_seconds = timing
        self._frame_count += 1
        self._last_sequence = sequence
        self._last_pts_ms = pts_ms
        self._last_utc_seconds = utc_seconds
        utc_iso = getattr(packet, "utc_iso", None)
        if not isinstance(utc_iso, str):
            utc_iso = utc_timestamp.isoformat()
        self._timeline.append({
            "sequence": sequence,
            "pts_ms": pts_ms,
            "utc": utc_iso,
        })
        return self._frame_count

    def _release_active_writers(self):
        original_writer = self._original_writer
        annotated_writer = self._annotated_writer
        self._original_writer = None
        self._annotated_writer = None
        for writer in (original_writer, annotated_writer):
            try:
                self._release(writer)
            except Exception:
                pass

    def close(self):
        """Finalize both files and reject empty or incomplete recordings."""
        if self._closed:
            return
        self._closed = True
        original_writer = self._original_writer
        annotated_writer = self._annotated_writer
        self._original_writer = None
        self._annotated_writer = None
        release_errors = []
        for label, writer in (("original", original_writer),
                              ("annotated", annotated_writer)):
            try:
                self._release(writer)
            except Exception as error:
                release_errors.append("{}:{}".format(label, type(error).__name__))

        if self._failed:
            return
        if release_errors:
            raise EncoderWriteError(
                "could not finalize paired outputs ({})".format(
                    ", ".join(release_errors)))
        if self._frame_count < 1:
            raise EncoderWriteError("recording contains no complete frame pairs")
        for path, label in ((self.original_path, "original"),
                            (self.annotated_path, "annotated")):
            try:
                valid_output = os.path.isfile(path) and os.path.getsize(path) > 0
            except OSError:
                valid_output = False
            if not valid_output:
                raise EncoderWriteError("{} MP4 output is empty or missing".format(label))

    def __enter__(self):
        if self._closed:
            raise EncoderWriteError("encoder is closed")
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        try:
            self.close()
        except Exception:
            if exc_type is None:
                raise
        return False

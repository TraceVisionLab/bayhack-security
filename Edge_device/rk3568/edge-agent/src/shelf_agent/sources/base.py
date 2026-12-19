"""Unified frame source interface.

File replay and the live MIPI camera both yield Frame objects so the rest of
the pipeline cannot tell (and does not care) which one is feeding it.

Frame.time_ms is on the source timeline (media PTS for files, monotonic for
MIPI). Frame.utc is wall-clock UTC estimated at capture/yield time; for file
replay it is replay_start_wall + media offset, per project decision. The
absolute UTC values only leave the board in manifest timestamps.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass

import numpy as np


@dataclass
class Frame:
    index: int          # source frame index (global across segments/loops)
    image: np.ndarray   # BGR uint8
    time_ms: float      # source timeline milliseconds
    utc: object         # aware datetime, UTC


class FrameSource(ABC):
    width: int = 0
    height: int = 0
    fps: float = 0.0
    # Set by FileSource when the underlying file can be re-decoded by the
    # evidence packager for full-rate original video. None for live sources.
    replay_path: str = None

    @abstractmethod
    def __iter__(self):
        raise NotImplementedError

    def close(self):
        pass

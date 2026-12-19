"""Bounded latest-frame queue for inference workers.

When the consumer falls behind, put_latest removes the oldest queued frame
before inserting the new one. This queue is intended for inference only.
Recording must consume frames directly from the source's lossless callback.
"""
from collections import deque
from queue import Empty
import threading
import time


class QueueClosed(Exception):
    """Raised when a closed queue has been fully drained."""


class LatestFrameQueue(object):
    """Thread-safe bounded queue that favors recent frames over stale ones."""

    def __init__(self, capacity):
        if isinstance(capacity, bool) or not isinstance(capacity, int):
            raise TypeError("capacity must be an integer")
        if capacity < 1:
            raise ValueError("capacity must be at least one")
        self.capacity = capacity
        self._items = deque()
        self._condition = threading.Condition()
        self._closed = False
        self._submitted = 0
        self._dropped = 0
        self._consumed = 0
        self._maximum_depth = 0

    def put_latest(self, frame):
        """Insert a frame, evicting the oldest queued frame when full.

        Returns false when the queue has been closed. The caller still owns
        the frame in that case and can continue recording it.
        """
        with self._condition:
            if self._closed:
                return False
            self._submitted += 1
            if len(self._items) >= self.capacity:
                self._items.popleft()
                self._dropped += 1
            self._items.append(frame)
            if len(self._items) > self._maximum_depth:
                self._maximum_depth = len(self._items)
            self._condition.notify()
            return True

    def get(self, block=True, timeout=None):
        """Return the oldest remaining frame, waiting when requested.

        A consumer that needs the newest immediately available frame can call
        get_latest(). Empty is raised on a nonblocking/expired read. Once
        closed and drained, QueueClosed is raised.
        """
        if timeout is not None and timeout < 0:
            raise ValueError("timeout must be nonnegative")
        if not block and timeout is not None:
            raise ValueError("cannot specify timeout for a nonblocking get")
        deadline = None if timeout is None else time.monotonic() + timeout
        with self._condition:
            while not self._items:
                if self._closed:
                    raise QueueClosed()
                if not block:
                    raise Empty()
                if deadline is None:
                    self._condition.wait()
                else:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise Empty()
                    self._condition.wait(remaining)
            frame = self._items.popleft()
            self._consumed += 1
            return frame

    def get_latest(self, block=True, timeout=None):
        """Return the newest queued frame and count older queued frames lost."""
        if timeout is not None and timeout < 0:
            raise ValueError("timeout must be nonnegative")
        if not block and timeout is not None:
            raise ValueError("cannot specify timeout for a nonblocking get")
        deadline = None if timeout is None else time.monotonic() + timeout
        with self._condition:
            while not self._items:
                if self._closed:
                    raise QueueClosed()
                if not block:
                    raise Empty()
                if deadline is None:
                    self._condition.wait()
                else:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise Empty()
                    self._condition.wait(remaining)
            if len(self._items) > 1:
                self._dropped += len(self._items) - 1
                frame = self._items[-1]
                self._items.clear()
            else:
                frame = self._items.popleft()
            self._consumed += 1
        return frame

    def get_nowait(self):
        return self.get(block=False)

    def close(self, discard_pending=False):
        """Stop accepting frames and wake consumers.

        Pending frames remain readable by default. If discard_pending is true,
        each removed frame is included in dropped_count.
        """
        with self._condition:
            if self._closed:
                return
            self._closed = True
            if discard_pending:
                self._dropped += len(self._items)
                self._items.clear()
            self._condition.notify_all()

    @property
    def dropped_count(self):
        with self._condition:
            return self._dropped

    @property
    def dropped_frames(self):
        return self.dropped_count

    @property
    def submitted_count(self):
        with self._condition:
            return self._submitted

    @property
    def consumed_count(self):
        with self._condition:
            return self._consumed

    @property
    def max_depth(self):
        with self._condition:
            return self._maximum_depth

    def qsize(self):
        with self._condition:
            return len(self._items)

    def empty(self):
        return self.qsize() == 0

    def stats(self):
        with self._condition:
            return {
                "capacity": self.capacity,
                "depth": len(self._items),
                "max_depth": self._maximum_depth,
                "submitted": self._submitted,
                "consumed": self._consumed,
                "dropped": self._dropped,
                "closed": self._closed,
            }

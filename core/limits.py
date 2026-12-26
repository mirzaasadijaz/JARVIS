"""A small sliding-window rate limiter, in memory."""

import threading
import time
from collections import deque


class SlidingWindow:
    def __init__(self, seconds: float, max_keys: int = 10_000):
        self.seconds = seconds
        self.max_keys = max_keys
        self._hits: dict[str, deque] = {}
        self._lock = threading.Lock()

    def allow(self, key: str, limit: int) -> bool:
        """Counts this attempt and says whether it is within `limit` per window."""
        now = time.monotonic()
        with self._lock:
            if len(self._hits) >= self.max_keys:
                self._hits = {k: q for k, q in self._hits.items() if q and now - q[-1] < self.seconds}
            hits = self._hits.setdefault(key, deque())
            while hits and now - hits[0] >= self.seconds:
                hits.popleft()
            if len(hits) >= limit:
                return False
            hits.append(now)
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()

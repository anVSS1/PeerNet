"""Slowing down password guessing."""

import threading
import time
from collections import defaultdict
from typing import Dict, List


class AttemptLimiter:
    """Counts attempts per key inside a time window. In memory: the app runs as one process."""

    def __init__(self, limit: int, window_seconds: int = 900):
        self.limit = limit
        self.window = window_seconds
        self._attempts: Dict[str, List[float]] = defaultdict(list)
        self._lock = threading.Lock()

    def _recent(self, key: str) -> List[float]:
        oldest = time.monotonic() - self.window
        return [moment for moment in self._attempts.get(key, []) if moment > oldest]

    def blocked(self, key: str) -> bool:
        with self._lock:
            return len(self._recent(key)) >= self.limit

    def add(self, key: str) -> None:
        with self._lock:
            if len(self._attempts) > 10000:
                self._attempts = defaultdict(list, {k: r for k in list(self._attempts) if (r := self._recent(k))})
            self._attempts[key] = self._recent(key) + [time.monotonic()]

    def clear(self, key: str) -> None:
        with self._lock:
            self._attempts.pop(key, None)

import time
from datetime import UTC, datetime
from typing import Any


class TimedCache:
    """Remembers answers for some time. It lives in memory, so a restart clears it."""

    def __init__(self, seconds: float, size: int = 200) -> None:
        self._seconds, self._size = seconds, size
        self._saved: dict[Any, tuple[float, datetime, Any]] = {}

    def get(self, key: Any) -> tuple[datetime, Any] | None:
        """The answer and the moment it came, or None when there is nothing fresh."""
        found = self._saved.get(key)
        if found is None or time.monotonic() - found[0] > self._seconds:
            return None
        return found[1:]

    def put(self, key: Any, value: Any) -> datetime:
        now = datetime.now(UTC)
        self._saved.pop(key, None)
        self._saved[key] = (time.monotonic(), now, value)
        while len(self._saved) > self._size:
            del self._saved[next(iter(self._saved))]
        return now

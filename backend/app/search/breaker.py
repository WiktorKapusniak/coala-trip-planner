import logging
import time

from app.search.providers.base import ProviderError

log = logging.getLogger(__name__)


class Breaker:
    """Leaves a source alone after a few failures in a row. Each next break is twice as long.

    Free sources block an address that keeps asking, and then every question only prolongs it.
    """

    def __init__(self, name: str, failures: int, seconds: float, longest: float) -> None:
        self._name, self._allowed = name, failures
        self._seconds, self._longest = seconds, longest
        self._failures = 0
        self._silent_until = 0.0

    def check(self) -> None:
        if time.monotonic() < self._silent_until:
            raise ProviderError(f"{self._name} chwilowo nie odpowiada")

    def worked(self) -> None:
        self._failures = 0

    def failed(self, error: ProviderError) -> None:
        # Questions that were already on their way say nothing new.
        if time.monotonic() < self._silent_until:
            return
        self._failures += 1
        if self._failures < self._allowed:
            return
        pause = min(self._seconds * 2 ** (self._failures - self._allowed), self._longest)
        self._silent_until = time.monotonic() + pause
        log.warning("%s failed, no questions for %d s: %s", self._name, pause, error)

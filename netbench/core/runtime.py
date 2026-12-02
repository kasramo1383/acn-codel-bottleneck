"""Standard-library clock and thread-safe cancellation services."""

from datetime import datetime, timezone
import math
from threading import Lock
import time

from .contracts import Cancellation, Clock


class SystemClock(Clock):
    """Use the system monotonic clock for deadlines and UTC for timestamps."""

    def monotonic(self) -> float:
        """Return monotonic seconds in the system clock's time domain."""
        return time.monotonic()

    def utc_now(self) -> datetime:
        """Return a timezone-aware UTC datetime."""
        return datetime.now(timezone.utc)

    def wait_until(self, deadline: float) -> None:
        """Wait for a finite absolute monotonic deadline, without cancellation."""
        if not math.isfinite(deadline):
            raise ValueError("deadline must be finite")
        while True:
            remaining = deadline - self.monotonic()
            if remaining <= 0:
                return
            time.sleep(remaining)


class CancellationFlag(Cancellation):
    """Expose a read-only cancellation state and preserve the first reason."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._cancelled = False
        self._reason: str | None = None

    @property
    def cancelled(self) -> bool:
        """Return whether cancellation has been requested."""
        with self._lock:
            return self._cancelled

    @property
    def reason(self) -> str | None:
        """Return the first reason, or None if no reason was supplied."""
        with self._lock:
            return self._reason

    def cancel(self, reason: str | None = None) -> None:
        """Request cancellation once; later calls leave the state unchanged."""
        with self._lock:
            if not self._cancelled:
                self._reason = reason
                self._cancelled = True

"""Pure calculations with explicit units and no clock, I/O, or plugin imports."""

from dataclasses import dataclass
from math import floor, isfinite
from typing import Iterable


def _nonnegative_finite(value: float, name: str) -> None:
    """Reject nonnumeric, boolean, negative, and nonfinite measurements."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite nonnegative number")
    if not isfinite(value) or value < 0:
        raise ValueError(f"{name} must be a finite nonnegative number")


def _count(value: int, name: str) -> None:
    """Require a nonnegative integer count without accepting booleans."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a nonnegative integer")


def percentile(values: Iterable[float], probability: float) -> float | None:
    """Return a linearly interpolated quantile for probability in [0, 1]."""
    _nonnegative_finite(probability, "probability")
    if probability > 1:
        raise ValueError("probability must be in [0, 1]")
    samples = list(values)
    for sample in samples:
        if isinstance(sample, bool) or not isinstance(sample, (int, float)):
            raise ValueError("samples must be finite numbers")
        if not isfinite(sample):
            raise ValueError("samples must be finite numbers")
    if not samples:
        return None
    samples.sort()
    position = (len(samples) - 1) * probability
    lower = floor(position)
    upper = min(lower + 1, len(samples) - 1)
    fraction = position - lower
    return (1 - fraction) * samples[lower] + fraction * samples[upper]


def p95(values: Iterable[float]) -> float | None:
    """Return the 95th percentile, or None for no samples."""
    return percentile(values, 0.95)


@dataclass(frozen=True)
class CompletionStats:
    """Retain successful durations and failure counts for exact merging."""

    success_samples_ms: tuple[float, ...]
    failure_count: int
    request_timeout_ms: float

    def __post_init__(self) -> None:
        """Validate measurements and snapshot samples as an immutable tuple."""
        samples = tuple(self.success_samples_ms)
        for sample in samples:
            _nonnegative_finite(sample, "completion_ms")
        _count(self.failure_count, "failure_count")
        _nonnegative_finite(self.request_timeout_ms, "request_timeout_ms")
        if self.request_timeout_ms == 0:
            raise ValueError("request_timeout_ms must be positive")
        object.__setattr__(self, "success_samples_ms", samples)


def p95_timeout_penalized(
    success_samples_ms: Iterable[float],
    failure_count: int,
    request_timeout_ms: float,
) -> float | None:
    """Compute p95 after adding one full timeout per operational failure."""
    stats = CompletionStats(
        tuple(success_samples_ms), failure_count, request_timeout_ms
    )
    samples = stats.success_samples_ms + (request_timeout_ms,) * failure_count
    return p95(samples)


def merge_completion_stats(
    statistics: Iterable[CompletionStats],
) -> CompletionStats | None:
    """Pool raw samples and counts, requiring identical request timeouts."""
    batches = list(statistics)
    if not batches:
        return None
    timeout = batches[0].request_timeout_ms
    samples = []
    failures = 0
    for batch in batches:
        if batch.request_timeout_ms != timeout:
            raise ValueError("cannot merge different request timeouts")
        samples.extend(batch.success_samples_ms)
        failures += batch.failure_count
    return CompletionStats(tuple(samples), failures, timeout)


@dataclass(frozen=True)
class TrafficStats:
    """Store body bytes and seconds for one nonoverlapping measurement window."""

    body_bytes: int
    duration_s: float

    def __post_init__(self) -> None:
        """Reject impossible byte counts and invalid measurement durations."""
        _count(self.body_bytes, "body_bytes")
        _nonnegative_finite(self.duration_s, "duration_s")
        if self.duration_s == 0 and self.body_bytes != 0:
            raise ValueError("positive bytes require a positive duration")


def goodput_mbps(body_bytes: int, duration_s: float) -> float | None:
    """Return decimal body-data Mbps, or None for an empty zero-time window."""
    stats = TrafficStats(body_bytes, duration_s)
    if stats.duration_s == 0:
        return None
    return 8 * stats.body_bytes / stats.duration_s / 1_000_000


def post_warmup_goodput_mbps(
    post_warmup_body_bytes: int, measurement_seconds: float, warmup_s: float
) -> float | None:
    """Calculate goodput from already-counted post-warmup bytes and time.

    When measurement_seconds <= warmup_s, callers must supply zero bytes;
    None then means insufficient_measurement_window. Positive bytes without
    a positive window remain invalid, rather than being silently discarded.
    """
    _nonnegative_finite(measurement_seconds, "measurement_seconds")
    _nonnegative_finite(warmup_s, "warmup_s")
    duration_s = max(0.0, measurement_seconds - warmup_s)
    return goodput_mbps(post_warmup_body_bytes, duration_s)


def merge_traffic_stats(statistics: Iterable[TrafficStats]) -> TrafficStats:
    """Sum bytes and durations, never average individual window rates."""
    body_bytes = 0
    duration_s = 0.0
    for batch in statistics:
        body_bytes += batch.body_bytes
        duration_s += batch.duration_s
    return TrafficStats(body_bytes, duration_s)

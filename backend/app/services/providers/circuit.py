"""Per-provider circuit breaker and health record (standard library only).

States:

* ``closed`` — calls are allowed while a rolling consecutive-failure counter
  tracks outcomes.
* ``open`` — after ``failure_threshold`` consecutive failures, calls are
  rejected for ``cooldown_s`` seconds without touching the provider.
* ``half_open`` — after the cooldown, exactly one probe call is allowed.  A
  success closes the circuit; a failure reopens it and restarts the cooldown.

Both the breaker and the health record are keyed by provider id.  All mutable
state is guarded by a lock because the platform worker may call providers from
a thread other than the request thread.  No credential is ever stored here.

The clock is injectable (``clock``) so tests can advance time without sleeping
and without any network access.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable

__all__ = [
    "CLOSED",
    "OPEN",
    "HALF_OPEN",
    "DEFAULT_FAILURE_THRESHOLD",
    "DEFAULT_COOLDOWN_S",
    "HealthRecord",
    "CircuitBreaker",
]

CLOSED = "closed"
OPEN = "open"
HALF_OPEN = "half_open"

DEFAULT_FAILURE_THRESHOLD = 5
DEFAULT_COOLDOWN_S = 60.0


@dataclass
class HealthRecord:
    """Observed health for one provider.

    ``last_ok`` and ``opened_at`` are values from the breaker's clock (monotonic
    seconds by default), not wall-clock strings.  ``avg_latency_ms`` is the mean
    latency of all recorded outcomes so far; ``None`` means no sample exists.
    """

    state: str = CLOSED
    last_ok: float | None = None
    last_failure: float | None = None
    consecutive_failures: int = 0
    avg_latency_ms: float | None = None
    samples: int = 0
    opened_at: float | None = None
    probe_in_flight: bool = False

    def copy(self) -> "HealthRecord":
        """Return a detached snapshot safe to hand to callers."""
        return HealthRecord(
            state=self.state,
            last_ok=self.last_ok,
            last_failure=self.last_failure,
            consecutive_failures=self.consecutive_failures,
            avg_latency_ms=self.avg_latency_ms,
            samples=self.samples,
            opened_at=self.opened_at,
            probe_in_flight=self.probe_in_flight,
        )


class CircuitBreaker:
    """Track provider outcomes and reject calls to failing providers.

    Args:
        failure_threshold: Consecutive failures that trip the breaker.
        cooldown_s: Seconds an open breaker waits before allowing one probe.
        clock: Callable returning monotonic seconds (injectable for tests).
    """

    def __init__(
        self,
        *,
        failure_threshold: int = DEFAULT_FAILURE_THRESHOLD,
        cooldown_s: float = DEFAULT_COOLDOWN_S,
        clock: Callable[[], float] | None = None,
    ) -> None:
        if failure_threshold < 1:
            raise ValueError("failure_threshold must be >= 1")
        if cooldown_s < 0:
            raise ValueError("cooldown_s must be >= 0")
        self.failure_threshold = int(failure_threshold)
        self.cooldown_s = float(cooldown_s)
        self._clock = clock or time.monotonic
        self._records: dict[str, HealthRecord] = {}
        self._lock = threading.RLock()

    def _record(self, provider_id: str) -> HealthRecord:
        record = self._records.get(provider_id)
        if record is None:
            record = HealthRecord()
            self._records[provider_id] = record
        return record

    def _update_latency(self, record: HealthRecord, latency_ms: float) -> None:
        if latency_ms < 0:
            return
        record.samples += 1
        previous = record.avg_latency_ms or 0.0
        record.avg_latency_ms = previous + (latency_ms - previous) / record.samples

    def is_allowed(self, provider_id: str) -> bool:
        """Return whether a call may proceed, claiming a half-open probe.

        An open circuit becomes half-open once the cooldown has elapsed.  In
        half-open, exactly one probe is in flight at a time; subsequent callers
        are rejected until that probe records an outcome.
        """
        with self._lock:
            record = self._record(provider_id)
            now = self._clock()
            if record.state == OPEN:
                opened_at = record.opened_at or 0.0
                if now - opened_at < self.cooldown_s:
                    return False
                record.state = HALF_OPEN
                record.opened_at = None
            if record.state == HALF_OPEN:
                if record.probe_in_flight:
                    return False
                record.probe_in_flight = True
                return True
            return True

    def record_success(self, provider_id: str, *, latency_ms: float = 0.0) -> None:
        """Record a successful call; a half-open probe closes the circuit."""
        with self._lock:
            record = self._record(provider_id)
            record.state = CLOSED
            record.opened_at = None
            record.probe_in_flight = False
            record.consecutive_failures = 0
            record.last_ok = self._clock()
            self._update_latency(record, float(latency_ms))

    def record_failure(self, provider_id: str, *, latency_ms: float = 0.0) -> None:
        """Record a failed call; trip or re-trip the breaker when warranted."""
        with self._lock:
            record = self._record(provider_id)
            record.last_failure = self._clock()
            record.probe_in_flight = False
            record.consecutive_failures += 1
            if record.state == HALF_OPEN or record.consecutive_failures >= self.failure_threshold:
                record.state = OPEN
                record.opened_at = self._clock()
            self._update_latency(record, float(latency_ms))

    def state(self, provider_id: str) -> str:
        """Return the current state, transitioning to half-open if cooldown elapsed."""
        with self._lock:
            record = self._record(provider_id)
            if record.state == OPEN and self._clock() - (record.opened_at or 0.0) >= self.cooldown_s:
                record.state = HALF_OPEN
                record.opened_at = None
            return record.state

    def health(self, provider_id: str) -> HealthRecord:
        """Return a copy of the provider's health record."""
        with self._lock:
            return self._record(provider_id).copy()

    def reset(self, provider_id: str) -> None:
        """Clear all state for one provider (admin override / test seam)."""
        with self._lock:
            self._records.pop(provider_id, None)

    def snapshot(self) -> dict[str, dict[str, object]]:
        """Return a diagnostic snapshot of all providers (no credentials)."""
        with self._lock:
            return {
                provider_id: {
                    "state": record.state,
                    "last_ok": record.last_ok,
                    "consecutive_failures": record.consecutive_failures,
                    "avg_latency_ms": record.avg_latency_ms,
                    "opened_at": record.opened_at,
                }
                for provider_id, record in self._records.items()
            }

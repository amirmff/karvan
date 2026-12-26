"""Circuit breaker and retry helpers used for outbound service calls."""

from __future__ import annotations

import random
import threading
import time
from dataclasses import dataclass
from typing import Callable, Iterable, TypeVar

import httpx

T = TypeVar("T")


class CircuitOpenError(RuntimeError):
    def __init__(self, name: str):
        super().__init__(f"Circuit {name} is open")
        self.name = name


class CircuitBreaker:
    """Three-state breaker with a single probe request in half-open state."""

    def __init__(
        self,
        name: str,
        *,
        failure_threshold: int = 5,
        recovery_timeout: float = 15.0,
        clock: Callable[[], float] = time.monotonic,
        on_state_change: Callable[[str], None] | None = None,
    ):
        if failure_threshold < 1:
            raise ValueError("failure_threshold must be at least 1")
        if recovery_timeout < 0:
            raise ValueError("recovery_timeout cannot be negative")
        self.name = name
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self._clock = clock
        self._on_state_change = on_state_change
        self._lock = threading.Lock()
        self._state = "closed"
        self._failures = 0
        self._opened_at: float | None = None
        self._probe_in_flight = False

    @property
    def state(self) -> str:
        with self._lock:
            if (
                self._state == "open"
                and self._opened_at is not None
                and self._clock() - self._opened_at >= self.recovery_timeout
            ):
                return "half_open"
            return self._state

    def allow_request(self) -> bool:
        changed = False
        allowed = False
        with self._lock:
            now = self._clock()
            if self._state == "open":
                if self._opened_at is not None and now - self._opened_at >= self.recovery_timeout:
                    self._state = "half_open"
                    self._probe_in_flight = True
                    allowed = True
                    changed = True
            elif self._state == "half_open":
                if not self._probe_in_flight:
                    self._probe_in_flight = True
                    allowed = True
            else:
                allowed = True
            state = self._state
        if changed:
            self._notify(state)
        return allowed

    def record_success(self) -> None:
        changed = False
        with self._lock:
            if self._state != "closed" or self._failures:
                changed = True
            self._state = "closed"
            self._failures = 0
            self._opened_at = None
            self._probe_in_flight = False
        if changed:
            self._notify("closed")

    def record_failure(self) -> None:
        changed = False
        with self._lock:
            if self._state == "half_open":
                self._state = "open"
                self._opened_at = self._clock()
                self._probe_in_flight = False
                changed = True
            elif self._state == "closed":
                self._failures += 1
                if self._failures >= self.failure_threshold:
                    self._state = "open"
                    self._opened_at = self._clock()
                    self._probe_in_flight = False
                    changed = True
            state = self._state
        if changed:
            self._notify(state)

    def _notify(self, state: str) -> None:
        if self._on_state_change is not None:
            self._on_state_change(state)

    def snapshot(self) -> dict[str, object]:
        with self._lock:
            return {
                "name": self.name,
                "state": self._state,
                "failures": self._failures,
                "opened_at": self._opened_at,
                "probe_in_flight": self._probe_in_flight,
            }


@dataclass(frozen=True)
class RetryPolicy:
    attempts: int = 3
    base_delay: float = 0.2
    max_delay: float = 2.0
    retry_statuses: tuple[int, ...] = (502, 503, 504)


def call_with_retry(
    send: Callable[[], T],
    *,
    policy: RetryPolicy = RetryPolicy(),
    is_retryable: Callable[[T], bool] | None = None,
    sleep: Callable[[float], None] = time.sleep,
    rng: Callable[[], float] = random.random,
) -> T:
    """Call send() up to policy.attempts times with full-jitter backoff.

    The final result (including an unsuccessful one) is returned so callers can
    translate it into a domain error. Exceptions from the final attempt are raised.
    """
    if policy.attempts < 1:
        raise ValueError("attempts must be at least 1")
    last_error: Exception | None = None
    for attempt in range(policy.attempts):
        try:
            result = send()
            if is_retryable is None or not is_retryable(result) or attempt == policy.attempts - 1:
                return result
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last_error = exc
            if attempt == policy.attempts - 1:
                raise
        delay = min(policy.max_delay, policy.base_delay * (2**attempt))
        sleep(rng() * delay)
    if last_error is not None:
        raise last_error
    raise RuntimeError("retry loop exited without a result")

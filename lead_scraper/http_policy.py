"""Respectful request handling: pacing, bounded retries, honouring Retry-After.

Every outbound API call in this package (AI enrichment, Google Sheets) goes
through ``with_retries`` and, where the provider publishes a rate limit, a
``RateLimiter``. Retries are only for transient failures (timeouts, 429,
5xx) and are capped; anything else surfaces immediately with its message.
Clock and sleep are injectable so the behaviour is testable without waiting.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any, TypeVar

T = TypeVar("T")

RETRYABLE_STATUS = frozenset({408, 425, 429, 500, 502, 503, 504})
DEFAULT_ATTEMPTS = 3
DEFAULT_BASE_DELAY = 2.0
DEFAULT_MAX_DELAY = 30.0


class RateLimiter:
    """Enforces a minimum interval between calls (thread-safe)."""

    def __init__(
        self, min_interval: float, *, clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep
    ) -> None:
        if min_interval < 0:
            raise ValueError("min_interval must be >= 0")
        self._min_interval = min_interval
        self._clock = clock
        self._sleep = sleep
        self._next_allowed = float("-inf")
        self._lock = threading.Lock()

    def acquire(self) -> float:
        """Wait until the next call is allowed; returns the seconds waited."""
        with self._lock:
            now = self._clock()
            wait = max(0.0, self._next_allowed - now)
            if wait:
                self._sleep(wait)
            self._next_allowed = max(now, self._next_allowed) + self._min_interval
            return wait


def status_code_of(exc: BaseException) -> int | None:
    """HTTP status from common client exceptions (groq/httpx, gspread, requests), if any."""
    for candidate in (getattr(exc, "status_code", None), getattr(getattr(exc, "response", None), "status_code", None)):
        if isinstance(candidate, int):
            return candidate
    return None


def retry_after_of(exc: BaseException) -> float | None:
    """Seconds from a Retry-After header (numeric form), if the exception carries one."""
    headers = getattr(getattr(exc, "response", None), "headers", None)
    if not headers:
        return None
    try:
        value = headers.get("retry-after") or headers.get("Retry-After")
        return max(0.0, float(value)) if value is not None else None
    except (TypeError, ValueError, AttributeError):
        return None


def is_transient(exc: BaseException) -> bool:
    if isinstance(exc, (TimeoutError, ConnectionError)):
        return True
    status = status_code_of(exc)
    return status in RETRYABLE_STATUS if status is not None else False


def with_retries(
    fn: Callable[[], T],
    *,
    attempts: int = DEFAULT_ATTEMPTS,
    base_delay: float = DEFAULT_BASE_DELAY,
    max_delay: float = DEFAULT_MAX_DELAY,
    is_retryable: Callable[[BaseException], bool] = is_transient,
    sleep: Callable[[float], None] = time.sleep,
    on_retry: Callable[[int, BaseException, float], Any] | None = None,
) -> T:
    """Call ``fn``; on a transient failure wait (exponential backoff, or Retry-After) and try again."""
    if attempts < 1:
        raise ValueError("attempts must be >= 1")
    for attempt in range(1, attempts + 1):
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001 -- re-raised unless transient and attempts remain
            if attempt == attempts or not is_retryable(exc):
                raise
            delay = retry_after_of(exc)
            delay = min(max_delay, delay if delay is not None else base_delay * (2 ** (attempt - 1)))
            if on_retry:
                on_retry(attempt, exc, delay)
            sleep(delay)
    raise AssertionError("unreachable")  # pragma: no cover

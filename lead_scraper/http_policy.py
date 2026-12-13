"""Respectful request handling: pacing, bounded retries, honouring Retry-After.

Every outbound API call in this package (AI enrichment, Google Sheets) goes
through ``with_retries``; AI calls also go through a ``RateLimiter``. This is
the ONLY retry layer: the Groq client is created with ``max_retries=0`` and an
explicit timeout, so one completion costs at most ``DEFAULT_ATTEMPTS`` requests.

Transient failures are retried: HTTP 408/425/429/500/502/503/504, Python's
``TimeoutError``/``ConnectionError``, and client-library timeout and connection
errors recognised by class name (``TRANSIENT_ERROR_NAMES``: groq/openai
``APIConnectionError`` and ``APITimeoutError``, httpx ``TimeoutException`` and
``NetworkError``, requests ``Timeout`` and ``ConnectionError``), so the optional
libraries never need to be imported here. A numeric ``Retry-After`` (or
``retry-after-ms``) header is honoured: the next attempt waits at least that
long, and when the server asks for longer than ``max_delay`` the error is raised
instead of retrying early. Clock and sleep are injectable so the behaviour is
testable without waiting.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import TypeVar

logger = logging.getLogger(__name__)

T = TypeVar("T")

RETRYABLE_STATUS = frozenset({408, 425, 429, 500, 502, 503, 504})
# Exception classes (matched by name anywhere in the class hierarchy) that mean "try again later".
TRANSIENT_ERROR_NAMES = frozenset(
    {
        "APIConnectionError",  # groq / openai-style SDKs; APITimeoutError is a subclass
        "APITimeoutError",
        "TimeoutException",  # httpx: ConnectTimeout, ReadTimeout, WriteTimeout, PoolTimeout
        "NetworkError",  # httpx: ConnectError, ReadError, WriteError, CloseError
        "RemoteProtocolError",  # httpx: the server dropped the connection
        "Timeout",  # requests: ConnectTimeout, ReadTimeout
        "ConnectionError",  # requests (and the built-in)
    }
)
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
    """Seconds from a ``retry-after-ms`` or numeric ``Retry-After`` header, if the exception carries one.

    The HTTP-date form of Retry-After is not parsed (it is treated as absent).
    """
    headers = getattr(getattr(exc, "response", None), "headers", None)
    if not headers:
        return None
    for name, scale in (("retry-after-ms", 0.001), ("retry-after", 1.0), ("Retry-After", 1.0)):
        try:
            value = headers.get(name)
            seconds = float(value) * scale if value is not None else None
        except (TypeError, ValueError, AttributeError):
            seconds = None
        if seconds is not None and seconds == seconds:  # not NaN
            return max(0.0, seconds)
    return None


def _has_transient_name(exc: BaseException) -> bool:
    return any(cls.__name__ in TRANSIENT_ERROR_NAMES for cls in type(exc).__mro__)


def is_transient(exc: BaseException) -> bool:
    if isinstance(exc, (TimeoutError, ConnectionError)) or _has_transient_name(exc):
        return True
    status = status_code_of(exc)
    return status in RETRYABLE_STATUS if status is not None else False


def is_rate_limited(exc: BaseException) -> bool:
    """Only HTTP 429: the request was refused, so repeating a non-idempotent write cannot duplicate it."""
    return status_code_of(exc) == 429


def with_retries(
    fn: Callable[[], T],
    *,
    attempts: int = DEFAULT_ATTEMPTS,
    base_delay: float = DEFAULT_BASE_DELAY,
    max_delay: float = DEFAULT_MAX_DELAY,
    is_retryable: Callable[[BaseException], bool] = is_transient,
    sleep: Callable[[float], None] = time.sleep,
    on_retry: Callable[[int, BaseException, float], object] | None = None,
) -> T:
    """Call ``fn``; on a transient failure wait (Retry-After, else exponential backoff) and try again.

    A server that asks to wait longer than ``max_delay`` gets no early retry: the error is raised.
    """
    if attempts < 1:
        raise ValueError("attempts must be >= 1")
    for attempt in range(1, attempts + 1):
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001 -- re-raised unless transient and attempts remain
            if attempt == attempts or not is_retryable(exc):
                raise
            requested = retry_after_of(exc)
            if requested is not None and requested > max_delay:
                raise
            delay = requested if requested is not None else min(max_delay, base_delay * (2 ** (attempt - 1)))
            logger.warning("%s on attempt %d of %d; retrying in %.1f s", type(exc).__name__, attempt, attempts, delay)
            if on_retry:
                on_retry(attempt, exc, delay)
            sleep(delay)
    raise AssertionError("unreachable")  # pragma: no cover

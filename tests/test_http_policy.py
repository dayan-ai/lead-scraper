import pytest

from lead_scraper.http_policy import RateLimiter, is_transient, retry_after_of, status_code_of, with_retries


class FakeClock:
    def __init__(self):
        self.now = 100.0
        self.slept = []

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


class HttpError(Exception):
    def __init__(self, status, retry_after=None):
        super().__init__(f"HTTP {status}")
        self.status_code = status
        self.response = type("R", (), {"status_code": status, "headers": {"retry-after": retry_after} if retry_after else {}})()


def test_rate_limiter_spaces_calls():
    fc = FakeClock()
    limiter = RateLimiter(2.5, clock=fc.clock, sleep=fc.sleep)
    assert limiter.acquire() == 0
    assert limiter.acquire() == pytest.approx(2.5)
    fc.now += 10
    assert limiter.acquire() == 0
    assert fc.slept == [pytest.approx(2.5)]


def test_rate_limiter_rejects_negative_interval():
    with pytest.raises(ValueError):
        RateLimiter(-1)


def test_status_and_retry_after_extraction():
    assert status_code_of(HttpError(429)) == 429
    assert status_code_of(ValueError("x")) is None
    assert retry_after_of(HttpError(429, "7")) == 7.0
    assert retry_after_of(HttpError(429, "Wed, 21 Oct 2026 07:28:00 GMT")) is None
    assert retry_after_of(ValueError("x")) is None


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (HttpError(429), True),
        (HttpError(503), True),
        (HttpError(400), False),
        (HttpError(401), False),
        (TimeoutError(), True),
        (ConnectionError(), True),
        (ValueError(), False),
    ],
)
def test_is_transient(exc, expected):
    assert is_transient(exc) is expected


def test_with_retries_backs_off_then_succeeds():
    fc = FakeClock()
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) < 3:
            raise HttpError(503)
        return "ok"

    assert with_retries(flaky, attempts=3, base_delay=1, sleep=fc.sleep) == "ok"
    assert fc.slept == [1, 2]


def test_with_retries_waits_as_long_as_retry_after_asks():
    fc = FakeClock()
    attempts = iter([HttpError(429, "5"), HttpError(503, "12")])

    def fn():
        exc = next(attempts, None)
        if exc:
            raise exc
        return "done"

    assert with_retries(fn, attempts=3, base_delay=1, max_delay=30, sleep=fc.sleep) == "done"
    assert fc.slept == [5, 12]


def test_with_retries_never_retries_before_a_long_retry_after():
    # The old behaviour capped Retry-After 999 s to 30 s, i.e. retried before the server allowed it.
    fc = FakeClock()
    calls = []

    def fn():
        calls.append(1)
        raise HttpError(429, "999")

    with pytest.raises(HttpError):
        with_retries(fn, attempts=3, max_delay=30, sleep=fc.sleep)
    assert calls == [1] and fc.slept == []


def test_retry_after_ms_header_is_used():
    exc = HttpError(429)
    exc.response.headers = {"retry-after-ms": "1500"}
    assert retry_after_of(exc) == 1.5


def test_with_retries_does_not_retry_permanent_errors():
    fc = FakeClock()
    with pytest.raises(HttpError):
        with_retries(lambda: (_ for _ in ()).throw(HttpError(401)), sleep=fc.sleep)
    assert fc.slept == []


def test_with_retries_gives_up_after_attempts():
    fc = FakeClock()
    seen = []
    with pytest.raises(HttpError):
        with_retries(
            lambda: (_ for _ in ()).throw(HttpError(500)),
            attempts=2,
            base_delay=1,
            sleep=fc.sleep,
            on_retry=lambda n, e, d: seen.append((n, d)),
        )
    assert seen == [(1, 1)]


def test_with_retries_rejects_zero_attempts():
    with pytest.raises(ValueError):
        with_retries(lambda: 1, attempts=0)


# Fakes shaped like the real client libraries' exception hierarchies (no import needed).
class APIConnectionError(Exception):  # groq / openai
    pass


class APITimeoutError(APIConnectionError):
    pass


class TransportError(Exception):  # httpx
    pass


class TimeoutException(TransportError):
    pass


class ReadTimeout(TimeoutException):
    pass


class NetworkError(TransportError):
    pass


class ConnectError(NetworkError):
    pass


class RequestException(OSError):  # requests
    pass


class Timeout(RequestException):
    pass


class UnsupportedProtocol(TransportError):  # httpx: a configuration error, not transient
    pass


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (APITimeoutError("t"), True),
        (APIConnectionError("c"), True),
        (ReadTimeout("r"), True),
        (ConnectError("c"), True),
        (Timeout("t"), True),
        (UnsupportedProtocol("u"), False),
        (RequestException("other"), False),
    ],
)
def test_client_library_timeouts_are_transient(exc, expected):
    # Audit probe R1: SDK timeouts and connection errors were treated as permanent.
    assert is_transient(exc) is expected


def test_real_sdk_exception_classes_are_classified():
    groq = pytest.importorskip("groq")
    httpx = pytest.importorskip("httpx")
    request = httpx.Request("POST", "https://api.invalid/v1/chat")
    assert is_transient(groq.APITimeoutError(request=request))
    assert is_transient(groq.APIConnectionError(request=request))
    assert is_transient(httpx.ReadTimeout("slow", request=request))
    assert is_transient(httpx.ConnectError("refused", request=request))
    response = httpx.Response(429, headers={"retry-after": "3"}, request=request)
    rate_limited = groq.RateLimitError("slow down", response=response, body=None)
    assert is_transient(rate_limited) and retry_after_of(rate_limited) == 3.0
    bad_request = groq.BadRequestError("bad", response=httpx.Response(400, request=request), body=None)
    assert not is_transient(bad_request)

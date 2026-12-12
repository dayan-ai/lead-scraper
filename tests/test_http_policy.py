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


def test_with_retries_honours_retry_after_capped():
    fc = FakeClock()
    attempts = iter([HttpError(429, "5"), HttpError(429, "999")])

    def fn():
        exc = next(attempts, None)
        if exc:
            raise exc
        return "done"

    assert with_retries(fn, attempts=3, base_delay=1, max_delay=30, sleep=fc.sleep) == "done"
    assert fc.slept == [5, 30]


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

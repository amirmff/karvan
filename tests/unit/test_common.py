import httpx
import pytest

from karvan_common.auth import InvalidTokenError, make_token, read_token
from karvan_common.ids import new_id
from karvan_common.resilience import CircuitBreaker, RetryPolicy, call_with_retry

SECRET = "unit-test-secret-0123456789abcdef0123456789abcdef"
ISSUER = "karvan-user-service"


class FakeClock:
    def __init__(self, now=10.0):
        self.now = now

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


def token(token_type="access", secret=SECRET, issuer=ISSUER, ttl=1800):
    return make_token(
        "usr_abc",
        "buyer@example.com",
        "customer",
        secret=secret,
        issuer=issuer,
        token_type=token_type,
        ttl_seconds=ttl,
    )


def test_access_token_round_trip():
    principal = read_token(token(), secret=SECRET, issuer=ISSUER)
    assert principal.id == "usr_abc"
    assert principal.email == "buyer@example.com"
    assert principal.role == "customer"


def test_token_type_must_match_expected_purpose():
    refresh = token("refresh")
    assert read_token(refresh, secret=SECRET, issuer=ISSUER, expected_type="refresh").id == "usr_abc"
    with pytest.raises(InvalidTokenError):
        read_token(refresh, secret=SECRET, issuer=ISSUER, expected_type="access")


def test_tokens_with_wrong_secret_or_issuer_are_rejected():
    with pytest.raises(InvalidTokenError):
        read_token(token(secret="another-secret-0123456789abcdef0123456789"), secret=SECRET, issuer=ISSUER)
    with pytest.raises(InvalidTokenError):
        read_token(token(issuer="someone-else"), secret=SECRET, issuer=ISSUER)


def test_expired_token_is_rejected():
    expired = token(ttl=-1)
    with pytest.raises(InvalidTokenError):
        read_token(expired, secret=SECRET, issuer=ISSUER)


def test_tampered_token_is_rejected():
    value = token()
    tampered = value[:-2] + ("aa" if not value.endswith("aa") else "bb")
    with pytest.raises(InvalidTokenError):
        read_token(tampered, secret=SECRET, issuer=ISSUER)


def test_ids_are_prefixed_and_unique():
    first, second = new_id("ord"), new_id("ord")
    assert first.startswith("ord_") and first != second


def test_circuit_breaker_opens_after_threshold_and_recovers():
    clock = FakeClock()
    changes = []
    breaker = CircuitBreaker(
        "payment",
        failure_threshold=3,
        recovery_timeout=15,
        clock=clock,
        on_state_change=changes.append,
    )
    assert breaker.state == "closed"
    assert breaker.allow_request()
    breaker.record_failure()
    breaker.record_failure()
    assert breaker.state == "closed"
    breaker.record_failure()
    assert breaker.state == "open"
    assert changes == ["open"]
    assert not breaker.allow_request()

    clock.advance(15)
    assert breaker.state == "half_open"
    assert breaker.allow_request()  # the single probe
    assert not breaker.allow_request()  # other calls wait while the probe runs
    breaker.record_success()
    assert breaker.state == "closed"
    assert changes == ["open", "half_open", "closed"]
    assert breaker.snapshot()["failures"] == 0


def test_failed_probe_sends_circuit_back_to_open():
    clock = FakeClock()
    breaker = CircuitBreaker("payment", failure_threshold=1, recovery_timeout=5, clock=clock)
    breaker.record_failure()
    assert breaker.state == "open"
    clock.advance(5)
    assert breaker.allow_request()
    breaker.record_failure()
    assert breaker.state == "open"
    assert not breaker.allow_request()
    clock.advance(4.9)
    assert breaker.state == "open"
    clock.advance(0.2)
    assert breaker.state == "half_open"


def test_retry_returns_first_successful_result():
    results = [503, 503, 200]
    sleeps = []
    calls = []

    def send():
        calls.append(1)
        value = results.pop(0)
        return value

    result = call_with_retry(
        send,
        policy=RetryPolicy(attempts=3, base_delay=0.2, max_delay=2.0),
        is_retryable=lambda value: value != 200,
        sleep=sleeps.append,
        rng=lambda: 0.5,
    )
    assert result == 200
    assert len(calls) == 3
    assert sleeps == [0.1, 0.2]


def test_retry_returns_last_retryable_result_without_sleeping_after_it():
    sleeps = []
    result = call_with_retry(
        lambda: 503,
        policy=RetryPolicy(attempts=2, base_delay=0.2),
        is_retryable=lambda value: value == 503,
        sleep=sleeps.append,
        rng=lambda: 1.0,
    )
    assert result == 503
    assert sleeps == [0.2]


def test_retry_stops_early_for_non_retryable_response():
    calls = []

    def send():
        calls.append(1)
        return 400

    result = call_with_retry(
        send,
        policy=RetryPolicy(attempts=3),
        is_retryable=lambda value: value == 503,
        sleep=lambda _: None,
    )
    assert result == 400
    assert len(calls) == 1


def test_retry_reraises_last_exception_after_exhausting_attempts():
    calls = []

    def send():
        calls.append(1)
        raise httpx.ConnectError("down", request=httpx.Request("GET", "http://example.test"))

    with pytest.raises(httpx.ConnectError):
        call_with_retry(
            send,
            policy=RetryPolicy(attempts=3),
            is_retryable=lambda value: False,
            sleep=lambda _: None,
        )
    assert len(calls) == 3

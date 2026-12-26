import httpx
import pytest

from karvan_common.resilience import CircuitBreaker, RetryPolicy
from order_service.upstream import (
    CatalogUnavailable,
    PaymentGatewayClient,
    ProductCatalogClient,
    ProductNotFound,
)


class FakeClock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


def payment_client(handler, *, threshold=2, recovery=10.0):
    clock = FakeClock()
    breaker = CircuitBreaker(
        "payment", failure_threshold=threshold, recovery_timeout=recovery, clock=clock
    )
    client = PaymentGatewayClient(
        "http://payments.test",
        timeout=1.0,
        retry_policy=RetryPolicy(attempts=3, base_delay=0.1, max_delay=1.0),
        breaker=breaker,
        transport=httpx.MockTransport(handler),
        sleep=lambda _: None,
        rng=lambda: 0.0,
    )
    return client, breaker, clock


def charge(client, token="tok_success"):
    return client.charge(
        order_id="ord_1234567890",
        amount_cents=12900,
        currency="USD",
        payment_token=token,
        authorization="Bearer test-token",
        request_id="req_test",
    )


def payment_body(status="succeeded", **extra):
    body = {
        "id": "pay_abc",
        "order_id": "ord_1234567890",
        "status": status,
        "failure_code": None,
        "failure_message": None,
    }
    body.update(extra)
    return body


def test_payment_retries_503_and_then_succeeds():
    calls = []

    def handler(request):
        calls.append(request)
        if len(calls) < 3:
            return httpx.Response(503, json={"detail": "temporarily unavailable"})
        return httpx.Response(201, json=payment_body())

    client, breaker, _ = payment_client(handler)
    outcome = charge(client)
    assert outcome.status == "succeeded"
    assert outcome.payment_id == "pay_abc"
    assert len(calls) == 3
    assert breaker.state == "closed"
    assert calls[0].headers["Idempotency-Key"] == "ord_1234567890"
    assert calls[0].headers["Authorization"] == "Bearer test-token"
    assert calls[0].headers["X-Request-ID"] == "req_test"
    assert calls[0].url == "http://payments.test/payments"


def test_payment_timeout_is_retried_with_same_idempotency_key():
    calls = []

    def handler(request):
        calls.append(request)
        if len(calls) == 1:
            raise httpx.ReadTimeout("simulated slow response", request=request)
        return httpx.Response(200, json=payment_body())

    client, breaker, _ = payment_client(handler)
    outcome = charge(client, "tok_timeout")
    assert outcome.status == "succeeded"
    assert len(calls) == 2
    assert {call.headers["Idempotency-Key"] for call in calls} == {"ord_1234567890"}
    assert breaker.state == "closed"


def test_exhausted_503_opens_circuit_and_fails_fast():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(503, json={"detail": "down"})

    client, breaker, clock = payment_client(handler, threshold=1)
    first = charge(client)
    assert first.status == "unavailable"
    assert first.failure_code == "payment_service_unavailable"
    assert len(calls) == 3
    assert breaker.state == "open"

    second = charge(client)
    assert second.status == "unavailable"
    assert len(calls) == 3

    clock.advance(10.0)
    assert breaker.state == "half_open"

    def recovered(request):
        calls.append(request)
        return httpx.Response(201, json=payment_body())

    client._client = httpx.Client(transport=httpx.MockTransport(recovered), timeout=1.0)
    third = charge(client)
    assert third.status == "succeeded"
    assert len(calls) == 4
    assert breaker.state == "closed"


def test_failed_half_open_probe_reopens_circuit():
    clock = FakeClock()
    breaker = CircuitBreaker("payment", failure_threshold=1, recovery_timeout=5.0, clock=clock)

    def handler(request):
        return httpx.Response(503, json={"detail": "down"})

    client = PaymentGatewayClient(
        "http://payments.test",
        timeout=1.0,
        retry_policy=RetryPolicy(attempts=1),
        breaker=breaker,
        transport=httpx.MockTransport(handler),
        sleep=lambda _: None,
        rng=lambda: 0.0,
    )
    assert charge(client).status == "unavailable"
    assert breaker.state == "open"
    clock.advance(6.0)
    assert charge(client).status == "unavailable"
    assert breaker.state == "open"


def test_business_decline_is_not_retried_or_counted_as_outage():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(
            201,
            json=payment_body(
                status="failed",
                failure_code="card_declined",
                failure_message="The card was declined.",
            ),
        )

    client, breaker, _ = payment_client(handler)
    outcome = charge(client, "tok_declined")
    assert outcome.status == "failed"
    assert outcome.payment_id == "pay_abc"
    assert outcome.failure_code == "card_declined"
    assert outcome.failure_message == "The card was declined."
    assert len(calls) == 1
    assert breaker.state == "closed"


def test_unexpected_4xx_is_reported_without_retry():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(422, json={"detail": "bad request"})

    client, breaker, _ = payment_client(handler)
    outcome = charge(client)
    assert outcome.status == "failed"
    assert outcome.failure_code == "payment_request_rejected"
    assert len(calls) == 1
    assert breaker.state == "closed"


def test_network_error_returns_unavailable():
    def handler(request):
        raise httpx.ConnectError("connection refused", request=request)

    client, breaker, _ = payment_client(handler, threshold=5)
    outcome = charge(client)
    assert outcome.status == "unavailable"
    assert breaker.state == "closed"
    assert breaker.snapshot()["failures"] == 1


def catalog_client(handler, *, threshold=2, recovery=10.0):
    clock = FakeClock()
    breaker = CircuitBreaker(
        "product", failure_threshold=threshold, recovery_timeout=recovery, clock=clock
    )
    client = ProductCatalogClient(
        "http://catalog.test",
        timeout=1.0,
        retry_policy=RetryPolicy(attempts=2, base_delay=0.1, max_delay=0.5),
        breaker=breaker,
        transport=httpx.MockTransport(handler),
        sleep=lambda _: None,
        rng=lambda: 0.0,
    )
    return client, breaker, clock


def test_catalog_returns_product_and_handles_404():
    calls = []

    def handler(request):
        calls.append(request)
        if request.url.path.endswith("missing"):
            return httpx.Response(404, json={"detail": "Product not found"})
        return httpx.Response(
            200,
            json={
                "id": "prd_arc_lamp",
                "name": "Arc Desk Lamp",
                "price_cents": 12900,
                "stock": 3,
                "currency": "USD",
            },
        )

    client, breaker, _ = catalog_client(handler)
    product = client.fetch_product("prd_arc_lamp", request_id="req_1")
    assert product["price_cents"] == 12900
    assert calls[0].headers["X-Request-ID"] == "req_1"

    with pytest.raises(ProductNotFound):
        client.fetch_product("missing", request_id="req_2")
    assert len(calls) == 2
    assert breaker.state == "closed"


def test_catalog_outage_retries_then_raises_and_opens():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(503, json={"detail": "down"})

    client, breaker, _ = catalog_client(handler, threshold=1)
    with pytest.raises(CatalogUnavailable):
        client.fetch_product("prd_arc_lamp", request_id="req_1")
    assert len(calls) == 2
    assert breaker.state == "open"
    with pytest.raises(CatalogUnavailable):
        client.fetch_product("prd_arc_lamp", request_id="req_1")
    assert len(calls) == 2

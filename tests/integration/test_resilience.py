"""End-to-end check of the order service's retry and circuit-breaker behaviour.

This test deliberately makes the payment dependency fail, so it runs after the
happy-path checks and waits for the breaker to recover before finishing.
"""

import time
import uuid

import pytest

from tests.integration.conftest import address

pytestmark = pytest.mark.integration


def place(api, headers, token):
    started = time.perf_counter()
    response = api.post(
        "/api/orders",
        headers={**headers, "X-Request-ID": f"it-breaker-{uuid.uuid4().hex[:8]}"},
        json={
            "items": [{"product_id": "prd_field_notes", "quantity": 1}],
            "shipping": address(),
            "payment_token": token,
        },
    )
    elapsed = time.perf_counter() - started
    assert response.status_code == 201, response.text
    return response.json(), elapsed


def test_payment_circuit_opens_fast_fails_and_recovers(api, customer):
    # The order service opens the payment circuit after three failed upstream calls.
    # Each tok_error order makes three payment attempts with backoff, then records one
    # failed breaker call. After the third such order the circuit is open.
    for attempt in range(3):
        order, elapsed = place(api, customer["headers"], "tok_error")
        assert order["status"] == "PAYMENT_FAILED", f"failure order {attempt + 1}"
        assert order["payment"]["status"] == "unavailable"
        assert order["payment"]["failure_code"] == "payment_service_unavailable"
        assert order["payment"]["payment_id"] is None
        assert order["events"][-1]["event_type"] == "payment.failed"
        assert elapsed < 5.0, f"attempt {attempt + 1} took {elapsed:.2f}s; retries should be bounded"

    # The fourth call must be rejected by the open circuit without waiting for retries.
    fast_order, fast_elapsed = place(api, customer["headers"], "tok_success")
    assert fast_order["status"] == "PAYMENT_FAILED"
    assert fast_order["payment"]["failure_code"] == "payment_service_unavailable"
    assert fast_order["payment"]["payment_id"] is None
    assert fast_elapsed < 1.0, f"open circuit should fail fast, took {fast_elapsed:.2f}s"

    # After the recovery window the half-open probe is allowed through. A successful
    # charge closes the circuit and normal orders work again.
    time.sleep(float(16.0))
    recovered, _ = place(api, customer["headers"], "tok_success")
    assert recovered["status"] == "PAID", recovered["payment"]
    assert recovered["payment"]["status"] == "succeeded"
    following, _ = place(api, customer["headers"], "tok_success")
    assert following["status"] == "PAID"

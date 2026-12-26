from __future__ import annotations

import logging
import random
import time
from dataclasses import dataclass

import httpx

from karvan_common.resilience import CircuitBreaker, RetryPolicy, call_with_retry

log = logging.getLogger("order_service.upstream")


class CatalogUnavailable(RuntimeError):
    pass


class ProductNotFound(RuntimeError):
    def __init__(self, product_id: str):
        super().__init__(product_id)
        self.product_id = product_id


@dataclass(frozen=True)
class PaymentOutcome:
    status: str
    payment_id: str | None = None
    failure_code: str | None = None
    failure_message: str | None = None

    @classmethod
    def unavailable(cls) -> "PaymentOutcome":
        return cls(
            status="unavailable",
            failure_code="payment_service_unavailable",
            failure_message="The payment service could not be reached. No charge was made.",
        )


class PaymentGatewayClient:
    def __init__(
        self,
        base_url: str,
        *,
        timeout: float,
        retry_policy: RetryPolicy,
        breaker: CircuitBreaker,
        transport: httpx.BaseTransport | None = None,
        sleep=time.sleep,
        rng=random.random,
    ):
        self.base_url = base_url.rstrip("/")
        self.retry = retry_policy
        self.breaker = breaker
        self._sleep = sleep
        self._rng = rng
        self._client = httpx.Client(timeout=httpx.Timeout(timeout), transport=transport)

    def close(self) -> None:
        self._client.close()

    def charge(
        self,
        *,
        order_id: str,
        amount_cents: int,
        currency: str,
        payment_token: str,
        authorization: str,
        request_id: str,
    ) -> PaymentOutcome:
        if not self.breaker.allow_request():
            log.warning("payment circuit is open; skipping call for order %s", order_id)
            return PaymentOutcome.unavailable()

        headers = {
            "Authorization": authorization,
            "Idempotency-Key": order_id,
            "X-Request-ID": request_id,
        }
        body = {
            "order_id": order_id,
            "amount_cents": amount_cents,
            "currency": currency,
            "payment_token": payment_token,
        }

        def send() -> httpx.Response:
            return self._client.post(f"{self.base_url}/payments", json=body, headers=headers)

        try:
            response = call_with_retry(
                send,
                policy=self.retry,
                is_retryable=lambda result: result.status_code in self.retry.retry_statuses,
                sleep=self._sleep,
                rng=self._rng,
            )
        except httpx.HTTPError as exc:
            self.breaker.record_failure()
            log.warning("payment call failed for order %s: %s", order_id, exc.__class__.__name__)
            return PaymentOutcome.unavailable()

        if response.status_code >= 500:
            self.breaker.record_failure()
            log.warning(
                "payment service returned %d for order %s after %d attempts",
                response.status_code,
                order_id,
                self.retry.attempts,
            )
            return PaymentOutcome.unavailable()

        self.breaker.record_success()

        if response.status_code in (200, 201):
            try:
                payload = response.json()
                payment_status = str(payload["status"])
                if payment_status == "succeeded":
                    return PaymentOutcome(
                        status="succeeded",
                        payment_id=payload.get("id"),
                    )
                return PaymentOutcome(
                    status="failed",
                    payment_id=payload.get("id"),
                    failure_code=payload.get("failure_code") or "payment_failed",
                    failure_message=payload.get("failure_message")
                    or "The payment was not completed.",
                )
            except (ValueError, KeyError, TypeError):
                log.error("payment service returned an unreadable body for order %s", order_id)
                return PaymentOutcome(
                    status="failed",
                    failure_code="invalid_payment_response",
                    failure_message="The payment service returned an unexpected response.",
                )

        log.error(
            "payment service rejected the request for order %s with HTTP %d",
            order_id,
            response.status_code,
        )
        return PaymentOutcome(
            status="failed",
            failure_code="payment_request_rejected",
            failure_message="The payment request was rejected by the payment service.",
        )


class ProductCatalogClient:
    def __init__(
        self,
        base_url: str,
        *,
        timeout: float,
        retry_policy: RetryPolicy,
        breaker: CircuitBreaker,
        transport: httpx.BaseTransport | None = None,
        sleep=time.sleep,
        rng=random.random,
    ):
        self.base_url = base_url.rstrip("/")
        self.retry = retry_policy
        self.breaker = breaker
        self._sleep = sleep
        self._rng = rng
        self._client = httpx.Client(timeout=httpx.Timeout(timeout), transport=transport)

    def close(self) -> None:
        self._client.close()

    def fetch_product(self, product_id: str, *, request_id: str) -> dict:
        if not self.breaker.allow_request():
            log.warning("catalog circuit is open; skipping lookup for %s", product_id)
            raise CatalogUnavailable(product_id)

        url = f"{self.base_url}/products/{product_id}"
        try:
            response = call_with_retry(
                lambda: self._client.get(url, headers={"X-Request-ID": request_id}),
                policy=self.retry,
                is_retryable=lambda result: result.status_code in self.retry.retry_statuses,
                sleep=self._sleep,
                rng=self._rng,
            )
        except httpx.HTTPError as exc:
            self.breaker.record_failure()
            log.warning("catalog lookup failed for %s: %s", product_id, exc.__class__.__name__)
            raise CatalogUnavailable(product_id) from exc

        if response.status_code == 404:
            self.breaker.record_success()
            raise ProductNotFound(product_id)
        if response.status_code >= 500:
            self.breaker.record_failure()
            log.warning(
                "catalog service returned %d for %s after %d attempts",
                response.status_code,
                product_id,
                self.retry.attempts,
            )
            raise CatalogUnavailable(product_id)
        if response.status_code != 200:
            self.breaker.record_success()
            log.error("catalog lookup for %s was rejected with HTTP %d", product_id, response.status_code)
            raise CatalogUnavailable(product_id)

        self.breaker.record_success()
        try:
            return response.json()
        except ValueError as exc:
            log.error("catalog service returned an unreadable body for %s", product_id)
            raise CatalogUnavailable(product_id) from exc

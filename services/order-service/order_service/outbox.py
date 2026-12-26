from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable

import pika
from sqlalchemy import func, select

from karvan_common.ids import new_id
from karvan_common.timeutil import utcnow
from order_service.metrics import (
    OUTBOX_PENDING,
    OUTBOX_PUBLISHED,
    OUTBOX_PUBLISH_FAILURES,
)
from order_service.models import Order, OutboxEvent

log = logging.getLogger("order_service.outbox")

EXCHANGE = "karvan.events"
BATCH_SIZE = 50


def _iso(value) -> str:
    return value.isoformat().replace("+00:00", "Z")


def build_outbox_event(order: Order, event_type: str) -> OutboxEvent:
    event_id = new_id("evt")
    occurred_at = utcnow()
    payload = {
        "event_id": event_id,
        "event_type": event_type,
        "occurred_at": _iso(occurred_at),
        "data": {
            "order_id": order.id,
            "customer": {
                "id": order.user_id,
                "email": order.user_email,
                "name": order.customer_name,
            },
            "items": [
                {
                    "product_id": item.product_id,
                    "name": item.name,
                    "quantity": item.quantity,
                    "unit_price_cents": item.unit_price_cents,
                    "line_total_cents": item.line_total_cents,
                }
                for item in order.items
            ],
            "subtotal_cents": order.subtotal_cents,
            "shipping_cents": order.shipping_cents,
            "total_cents": order.total_cents,
            "currency": order.currency,
            "shipping": {
                "full_name": order.shipping_name,
                "address_line": order.shipping_address_line,
                "city": order.shipping_city,
                "postal_code": order.shipping_postal_code,
                "country": order.shipping_country,
            },
            "failure_code": order.failure_code,
            "failure_message": order.failure_message,
        },
    }
    return OutboxEvent(
        id=event_id,
        event_type=event_type,
        payload=payload,
        created_at=occurred_at,
    )


class OutboxPublisher:
    """Publishes order events after the database transaction has committed."""

    def __init__(
        self,
        session_factory,
        rabbitmq_url: str,
        *,
        poll_interval: float = 1.0,
        connection_factory: Callable[[], object] | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.session_factory = session_factory
        self.rabbitmq_url = rabbitmq_url
        self.poll_interval = poll_interval
        self._connection_factory = connection_factory or self._open_connection
        self._sleep = sleep
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._connection = None
        self._channel = None
        self._last_log_at = 0.0

    def _open_connection(self):
        params = pika.URLParameters(self.rabbitmq_url)
        params.socket_timeout = 3
        params.connection_attempts = 1
        params.retry_delay = 0.5
        params.blocked_connection_timeout = 5
        return pika.BlockingConnection(params)

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="outbox-publisher", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout)
        self._close_connection()

    def _close_connection(self) -> None:
        connection, self._connection = self._connection, None
        self._channel = None
        if connection is not None:
            try:
                if not connection.is_closed:
                    connection.close()
            except Exception:
                pass

    def _ensure_channel(self):
        if self._channel is not None and not self._channel.is_closed:
            return self._channel
        self._close_connection()
        connection = self._connection_factory()
        channel = connection.channel()
        channel.exchange_declare(exchange=EXCHANGE, exchange_type="topic", durable=True)
        channel.confirm_delivery()
        self._connection = connection
        self._channel = channel
        return channel

    def _pending_count(self) -> int:
        with self.session_factory() as session:
            return int(
                session.scalar(
                    select(func.count()).select_from(OutboxEvent).where(
                        OutboxEvent.published_at.is_(None)
                    )
                )
                or 0
            )

    def _record_failure(self, event_id: str, error: Exception) -> None:
        with self.session_factory() as session:
            event = session.get(OutboxEvent, event_id)
            if event is not None:
                event.attempts += 1
                event.last_error = f"{error.__class__.__name__}: {error}"[:1000]
                session.commit()
        OUTBOX_PUBLISH_FAILURES.inc()

    def _record_published(self, event_id: str) -> None:
        with self.session_factory() as session:
            event = session.get(OutboxEvent, event_id)
            if event is not None:
                event.attempts += 1
                event.published_at = utcnow()
                event.last_error = None
                session.commit()
        OUTBOX_PUBLISHED.inc()

    def flush_once(self) -> int:
        with self.session_factory() as session:
            events = list(
                session.scalars(
                    select(OutboxEvent)
                    .where(OutboxEvent.published_at.is_(None))
                    .order_by(OutboxEvent.created_at)
                    .limit(BATCH_SIZE)
                ).all()
            )
        if not events:
            OUTBOX_PENDING.set(0)
            return 0

        published = 0
        try:
            channel = self._ensure_channel()
            for event in events:
                body = json.dumps(event.payload, separators=(",", ":")).encode("utf-8")
                properties = pika.BasicProperties(
                    content_type="application/json",
                    delivery_mode=2,
                    message_id=event.id,
                    type=event.event_type,
                )
                try:
                    channel.basic_publish(
                        exchange=EXCHANGE,
                        routing_key=event.event_type,
                        body=body,
                        properties=properties,
                        mandatory=True,
                    )
                except Exception as exc:
                    self._record_failure(event.id, exc)
                    raise
                self._record_published(event.id)
                published += 1
        finally:
            try:
                OUTBOX_PENDING.set(self._pending_count())
            except Exception:
                pass
        return published

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.flush_once()
                delay = self.poll_interval
            except Exception as exc:
                now = time.monotonic()
                if now - self._last_log_at >= 5:
                    log.warning("outbox publish failed, will retry: %s", exc)
                    self._last_log_at = now
                self._close_connection()
                delay = min(2.0, self.poll_interval)
            if self._stop.wait(delay):
                break
        self._close_connection()

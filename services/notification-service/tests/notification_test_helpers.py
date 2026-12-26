from __future__ import annotations

import smtplib
import threading
import uuid
from datetime import datetime

from prometheus_client import REGISTRY

from karvan_common.auth import make_token
from karvan_common.timeutil import utcnow
from notification_service.config import Settings
from notification_service.models import Notification

JWT_SECRET = "test-secret-for-notification-service-0123456789abcdef"
JWT_ISSUER = "karvan-user-service"


def make_settings(**overrides) -> Settings:
    values = {
        "database_url": "sqlite://",
        "jwt_secret": JWT_SECRET,
        "jwt_issuer": JWT_ISSUER,
        "rabbitmq_url": "amqp://karvan:karvan@localhost:5672/%2F",
        "rabbitmq_enabled": False,
        "rabbitmq_reconnect_seconds": 0.01,
        "rabbitmq_requeue_delay_seconds": 0.0,
        "smtp_host": "localhost",
        "smtp_port": 1025,
        "smtp_username": None,
        "smtp_password": None,
        "smtp_from": "Karvan <orders@karvan.local>",
        "smtp_starttls": False,
        "smtp_timeout_seconds": 1.0,
        "smtp_max_attempts": 3,
        "smtp_retry_base_seconds": 0.0,
        "log_level": "WARNING",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def access_token(
    user_id: str,
    role: str = "customer",
    *,
    email: str | None = None,
    secret: str = JWT_SECRET,
    issuer: str = JWT_ISSUER,
) -> str:
    return make_token(
        user_id,
        email or f"{user_id}@example.com",
        role,
        secret=secret,
        issuer=issuer,
    )


def auth_headers(user_id: str, role: str = "customer", **kwargs) -> dict[str, str]:
    return {"Authorization": f"Bearer {access_token(user_id, role, **kwargs)}"}


def paid_event(
    *,
    event_id: str | None = None,
    order_id: str | None = None,
    user_id: str = "usr_buyer",
    email: str = "buyer@example.com",
    name: str = "Buyer Name",
    items: list[dict] | None = None,
    shipping: object = ...,
    subtotal_cents: int = 12900,
    shipping_cents: int = 0,
    total_cents: int = 12900,
    currency: str = "USD",
) -> dict:
    default_shipping = {
        "full_name": "Buyer Name",
        "address_line": "12 Example St",
        "city": "Berlin",
        "postal_code": "10115",
        "country": "DE",
    }
    if shipping is ...:
        shipping_value = default_shipping
    else:
        shipping_value = shipping
    return {
        "event_id": event_id or f"evt_{uuid.uuid4().hex[:20]}",
        "event_type": "order.paid",
        "occurred_at": "2026-12-26T06:00:00Z",
        "data": {
            "order_id": order_id or f"ord_{uuid.uuid4().hex[:16]}",
            "customer": {"id": user_id, "email": email, "name": name},
            "items": items
            if items is not None
            else [
                {
                    "product_id": "prd_lamp",
                    "name": "Arc Desk Lamp",
                    "quantity": 1,
                    "unit_price_cents": 12900,
                    "line_total_cents": 12900,
                }
            ],
            "subtotal_cents": subtotal_cents,
            "shipping_cents": shipping_cents,
            "total_cents": total_cents,
            "currency": currency,
            "shipping": shipping_value,
            "failure_code": None,
            "failure_message": None,
        },
    }


def failed_event(
    *,
    event_id: str | None = None,
    order_id: str | None = None,
    user_id: str = "usr_buyer",
    email: str = "buyer@example.com",
    name: str = "Buyer Name",
    failure_code: str | None = "card_declined",
    failure_message: str | None = None,
    items: list[dict] | None = None,
) -> dict:
    event = paid_event(
        event_id=event_id,
        order_id=order_id,
        user_id=user_id,
        email=email,
        name=name,
        items=items,
    )
    event["event_type"] = "order.payment_failed"
    event["data"]["failure_code"] = failure_code
    event["data"]["failure_message"] = failure_message
    return event


class FakeSender:
    def __init__(
        self,
        *,
        provider_id: str = "msg_test_0001",
        failures: int = 0,
        error: BaseException | None = None,
    ) -> None:
        self.provider_id = provider_id
        self.failures = failures
        self.error = error or smtplib.SMTPServerDisconnected("connection lost")
        self.calls = 0
        self.messages = []
        self.before_send = None
        self._lock = threading.Lock()

    def send(self, message):
        with self._lock:
            self.calls += 1
            attempt = self.calls
            if self.before_send is not None:
                self.before_send(message, attempt)
            if attempt <= self.failures:
                raise self.error
            self.messages.append(message)
            return self.provider_id


def insert_notification(
    session_factory,
    *,
    notification_id: str | None = None,
    event_id: str | None = None,
    event_type: str = "order.paid",
    order_id: str = "ord_seed",
    user_id: str = "usr_alice",
    recipient_email: str | None = None,
    recipient_name: str = "Alice Buyer",
    subject: str = "Your Karvan order is confirmed",
    body_text: str = "Hi Alice Buyer,\n\nThank you for your order.",
    status: str = "sent",
    attempts: int = 1,
    error: str | None = None,
    provider_message_id: str | None = None,
    created_at: datetime | None = None,
    sent_at: datetime | None = None,
) -> str:
    now = created_at or utcnow()
    row = Notification(
        id=notification_id or f"ntf_{uuid.uuid4().hex[:24]}",
        event_id=event_id or f"evt_{uuid.uuid4().hex[:24]}",
        event_type=event_type,
        order_id=order_id,
        user_id=user_id,
        recipient_email=recipient_email or f"{user_id}@example.com",
        recipient_name=recipient_name,
        subject=subject,
        body_text=body_text,
        status=status,
        attempts=attempts,
        error=error,
        provider_message_id=provider_message_id,
        created_at=now,
        updated_at=now,
        sent_at=sent_at,
    )
    with session_factory() as session:
        session.add(row)
        session.commit()
    return row.id


def metric_value(name: str, **labels) -> float:
    value = REGISTRY.get_sample_value(name, labels)
    return value or 0.0

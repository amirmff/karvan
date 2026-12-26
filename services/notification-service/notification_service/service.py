from __future__ import annotations

import logging
import time
from collections.abc import Callable, Mapping
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from karvan_common.ids import new_id
from karvan_common.timeutil import utcnow
from notification_service.email_sender import EmailSender, compose_message
from notification_service.metrics import NOTIFICATIONS_TOTAL, PROCESSING_SECONDS
from notification_service.models import Notification
from notification_service.schemas import EventEnvelope
from notification_service.templates import EmailContent, build_email

log = logging.getLogger("notification_service.processor")


class NotificationStoreError(RuntimeError):
    """The notification could not be claimed, so the message should be redelivered."""


class NotificationService:
    def __init__(
        self,
        session_factory: sessionmaker[Session] | Callable[[], Session],
        sender: EmailSender,
        *,
        from_address: str = "Karvan <orders@karvan.local>",
        max_attempts: int = 3,
        retry_base_seconds: float = 0.3,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        if retry_base_seconds < 0:
            raise ValueError("retry_base_seconds cannot be negative")
        self._session_factory = session_factory
        self._sender = sender
        self._from_address = from_address
        self._max_attempts = max_attempts
        self._retry_base_seconds = retry_base_seconds
        self._sleep = sleep

    def handle_envelope(self, envelope: Mapping[str, Any] | EventEnvelope) -> bool:
        """Handle one event. Return True to ack it; False sends it to the dead-letter queue."""
        try:
            event = (
                envelope
                if isinstance(envelope, EventEnvelope)
                else EventEnvelope.model_validate(envelope)
            )
        except ValidationError as exc:
            log.warning("discarding invalid event envelope: %s", exc.errors(include_url=False))
            return False

        try:
            content = build_email(event)
        except Exception:
            log.exception("could not render notification for event_id=%s", event.event_id)
            return False

        try:
            existing_type = self._find_existing(event.event_id)
            if existing_type is not None:
                self._record_duplicate(existing_type or event.event_type, event.event_id)
                return True
            notification_id = self._claim(event, content)
        except SQLAlchemyError as exc:
            raise NotificationStoreError("could not claim notification event") from exc

        if notification_id is None:
            # Another worker committed the same event_id between the lookup and the insert.
            self._record_duplicate(event.event_type, event.event_id)
            return True

        started = time.perf_counter()
        try:
            sent = self._deliver(notification_id, event, content)
        finally:
            PROCESSING_SECONDS.labels(event.event_type).observe(time.perf_counter() - started)
        if sent:
            NOTIFICATIONS_TOTAL.labels(event.event_type, "sent").inc()
            return True
        NOTIFICATIONS_TOTAL.labels(event.event_type, "failed").inc()
        return False

    def _find_existing(self, event_id: str) -> str | None:
        with self._session_factory() as session:
            return session.scalar(
                select(Notification.event_type).where(Notification.event_id == event_id)
            )

    def _record_duplicate(self, event_type: str, event_id: str) -> None:
        NOTIFICATIONS_TOTAL.labels(event_type, "duplicate").inc()
        log.info("duplicate event skipped event_id=%s", event_id)

    def _claim(self, event: EventEnvelope, content: EmailContent) -> str | None:
        """Insert the pending row before any email leaves, so event_id is the idempotency guard."""
        notification_id = new_id("ntf")
        now = utcnow()
        record = Notification(
            id=notification_id,
            event_id=event.event_id,
            event_type=event.event_type,
            order_id=event.data.order_id,
            user_id=event.data.customer.id,
            recipient_email=event.data.customer.email.strip(),
            recipient_name=event.data.customer.name.strip(),
            subject=content.subject,
            body_text=content.text,
            status="pending",
            attempts=0,
            created_at=now,
            updated_at=now,
        )
        with self._session_factory() as session:
            session.add(record)
            try:
                session.commit()
            except IntegrityError:
                session.rollback()
                return None
        return notification_id

    def _deliver(
        self, notification_id: str, event: EventEnvelope, content: EmailContent
    ) -> bool:
        last_error = "delivery was not attempted"
        for attempt in range(1, self._max_attempts + 1):
            try:
                message = compose_message(
                    from_address=self._from_address,
                    to_email=event.data.customer.email.strip(),
                    to_name=event.data.customer.name,
                    subject=content.subject,
                    body_text=content.text,
                    body_html=content.html,
                )
                provider_message_id = self._sender.send(message)
            except Exception as exc:
                last_error = _short_error(exc)
                log.warning(
                    "notification attempt %d/%d failed id=%s event_id=%s error=%s",
                    attempt,
                    self._max_attempts,
                    notification_id,
                    event.event_id,
                    last_error,
                )
                try:
                    self._record_attempt_failure(notification_id, attempt, last_error)
                except SQLAlchemyError:
                    log.exception(
                        "could not record failed attempt %d for notification id=%s",
                        attempt,
                        notification_id,
                    )
                if attempt < self._max_attempts:
                    delay = round(self._retry_base_seconds * (3 ** (attempt - 1)), 6)
                    self._sleep(delay)
                continue

            try:
                marked = self._mark_sent(notification_id, attempt, provider_message_id)
            except SQLAlchemyError:
                log.exception(
                    "notification id=%s was sent with provider id=%s but could not be marked sent",
                    notification_id,
                    provider_message_id,
                )
                return False
            if not marked:
                log.error(
                    "notification id=%s was sent with provider id=%s but its row is missing",
                    notification_id,
                    provider_message_id,
                )
                return False
            log.info(
                "notification sent id=%s event_id=%s event_type=%s order_id=%s attempts=%d",
                notification_id,
                event.event_id,
                event.event_type,
                event.data.order_id,
                attempt,
            )
            return True

        try:
            self._mark_failed(notification_id, self._max_attempts, last_error)
        except SQLAlchemyError:
            log.exception(
                "notification id=%s failed delivery and its status could not be saved",
                notification_id,
            )
        log.error(
            "notification delivery failed id=%s event_id=%s event_type=%s order_id=%s error=%s",
            notification_id,
            event.event_id,
            event.event_type,
            event.data.order_id,
            last_error,
        )
        return False

    def _record_attempt_failure(self, notification_id: str, attempt: int, error: str) -> None:
        with self._session_factory() as session:
            row = session.get(Notification, notification_id)
            if row is None:
                return
            row.attempts = attempt
            row.error = error
            row.updated_at = utcnow()
            session.commit()

    def _mark_sent(
        self, notification_id: str, attempt: int, provider_message_id: str | None
    ) -> bool:
        with self._session_factory() as session:
            row = session.get(Notification, notification_id)
            if row is None:
                return False
            now = utcnow()
            row.status = "sent"
            row.attempts = attempt
            row.provider_message_id = provider_message_id
            row.error = None
            row.sent_at = now
            row.updated_at = now
            session.commit()
        return True

    def _mark_failed(self, notification_id: str, attempts: int, error: str) -> None:
        with self._session_factory() as session:
            row = session.get(Notification, notification_id)
            if row is None:
                return
            row.status = "failed"
            row.attempts = attempts
            row.error = error
            row.updated_at = utcnow()
            session.commit()


def _short_error(exc: BaseException) -> str:
    detail = f"{type(exc).__name__}: {exc}".strip()
    return detail[:1000]

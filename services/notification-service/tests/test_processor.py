import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from notification_test_helpers import failed_event, insert_notification, metric_value, paid_event
from notification_service.models import Notification
from notification_service.service import NotificationService, NotificationStoreError


def load_rows(session_factory):
    with session_factory() as session:
        return list(session.scalars(select(Notification).order_by(Notification.created_at)).all())


def test_paid_event_is_sent_and_stored(processor, sender, session_factory):
    event = paid_event(
        event_id="evt_paid_001",
        order_id="ord_paid_001",
        user_id="usr_alice",
        name="Alice Buyer",
        email="alice@example.com",
    )
    before = metric_value(
        "karvan_notifications_total", event_type="order.paid", status="sent"
    )

    assert processor.handle_envelope(event) is True

    assert sender.calls == 1
    assert len(sender.messages) == 1
    stored = load_rows(session_factory)
    assert len(stored) == 1
    row = stored[0]
    assert row.id.startswith("ntf_")
    assert row.event_id == "evt_paid_001"
    assert row.event_type == "order.paid"
    assert row.order_id == "ord_paid_001"
    assert row.user_id == "usr_alice"
    assert row.recipient_email == "alice@example.com"
    assert row.recipient_name == "Alice Buyer"
    assert row.status == "sent"
    assert row.attempts == 1
    assert row.error is None
    assert row.provider_message_id == sender.provider_id
    assert row.sent_at is not None
    assert row.created_at is not None
    assert row.subject == "Your Karvan order ord_paid_001 is confirmed"
    assert "Hi Alice Buyer," in row.body_text
    assert "Arc Desk Lamp" in row.body_text
    assert "Total: $129.00" in row.body_text
    assert metric_value(
        "karvan_notifications_total", event_type="order.paid", status="sent"
    ) == before + 1


def test_sent_message_targets_the_event_recipient(processor, sender):
    event = paid_event(
        event_id="evt_paid_recipient",
        order_id="ord_paid_recipient",
        user_id="usr_carol",
        name="Carol Recipient",
        email="carol@example.com",
    )

    assert processor.handle_envelope(event) is True

    message = sender.messages[0]
    assert "carol@example.com" in message["To"]
    assert "Carol Recipient" in message["To"]
    assert message["From"] == "Karvan <orders@karvan.local>"
    assert message["Subject"] == "Your Karvan order ord_paid_recipient is confirmed"
    plain = message.get_body(preferencelist=("plain",)).get_content()
    html = message.get_body(preferencelist=("html",)).get_content()
    assert "Hi Carol Recipient," in plain
    assert "Hi Carol Recipient," in html
    assert "Arc Desk Lamp" in plain
    assert "Arc Desk Lamp" in html


def test_failed_payment_event_sends_failure_copy_and_marks_sent(
    processor, sender, session_factory
):
    event = failed_event(
        event_id="evt_failed_001",
        order_id="ord_failed_001",
        user_id="usr_alice",
        failure_code="insufficient_funds",
        failure_message="issuer returned 51",
    )
    before = metric_value(
        "karvan_notifications_total", event_type="order.payment_failed", status="sent"
    )

    assert processor.handle_envelope(event) is True

    assert sender.calls == 1
    row = load_rows(session_factory)[0]
    assert row.event_type == "order.payment_failed"
    assert row.status == "sent"
    assert row.subject == "Payment for order ord_failed_001 did not go through"
    assert "There weren't enough funds available on your card." in row.body_text
    assert "No charge was completed" in row.body_text
    assert "You can try again when you're ready." in row.body_text
    assert "issuer returned 51" not in row.body_text
    html = sender.messages[0].get_body(preferencelist=("html",)).get_content()
    assert "There weren&#x27;t enough funds available on your card." in html
    assert "No charge was completed" in html
    assert metric_value(
        "karvan_notifications_total", event_type="order.payment_failed", status="sent"
    ) == before + 1


def test_duplicate_event_is_acked_and_not_sent_again(processor, sender, session_factory):
    event = paid_event(event_id="evt_dup_001", order_id="ord_dup_001", user_id="usr_alice")
    before = metric_value(
        "karvan_notifications_total", event_type="order.paid", status="duplicate"
    )

    assert processor.handle_envelope(event) is True
    assert processor.handle_envelope(event) is True

    assert sender.calls == 1
    stored = load_rows(session_factory)
    assert len(stored) == 1
    assert stored[0].status == "sent"
    assert stored[0].attempts == 1
    assert metric_value(
        "karvan_notifications_total", event_type="order.paid", status="duplicate"
    ) == before + 1


def test_duplicate_guard_survives_a_new_processor_instance(sender, session_factory, sleeps):
    event = paid_event(event_id="evt_dup_restart", order_id="ord_dup_restart")
    first = NotificationService(session_factory, sender, sleep=sleeps.append)
    assert first.handle_envelope(event) is True

    second_sender = type(sender)()
    second = NotificationService(session_factory, second_sender, sleep=sleeps.append)
    assert second.handle_envelope(event) is True

    assert second_sender.calls == 0
    assert len(load_rows(session_factory)) == 1


def test_existing_pending_row_is_treated_as_duplicate(processor, sender, session_factory):
    insert_notification(
        session_factory,
        event_id="evt_pending_001",
        order_id="ord_pending_001",
        user_id="usr_alice",
        event_type="order.paid",
        status="pending",
        attempts=0,
    )
    before = metric_value(
        "karvan_notifications_total", event_type="order.paid", status="duplicate"
    )

    event = paid_event(event_id="evt_pending_001", order_id="ord_pending_001", user_id="usr_alice")
    assert processor.handle_envelope(event) is True

    assert sender.calls == 0
    stored = load_rows(session_factory)
    assert len(stored) == 1
    assert stored[0].status == "pending"
    assert stored[0].attempts == 0
    assert metric_value(
        "karvan_notifications_total", event_type="order.paid", status="duplicate"
    ) == before + 1


def test_row_is_claimed_before_sender_is_called(processor, sender, session_factory):
    observed = {}

    def inspect_pending(message, attempt):
        with session_factory() as session:
            row = session.scalar(
                select(Notification).where(Notification.event_id == "evt_claim_001")
            )
            observed["exists"] = row is not None
            observed["status"] = row.status if row else None
            observed["attempts"] = row.attempts if row else None
            observed["subject"] = row.subject if row else None

    sender.before_send = inspect_pending

    assert processor.handle_envelope(
        paid_event(event_id="evt_claim_001", order_id="ord_claim_001")
    ) is True

    assert observed == {
        "exists": True,
        "status": "pending",
        "attempts": 0,
        "subject": "Your Karvan order ord_claim_001 is confirmed",
    }


def test_sender_failure_retries_with_exponential_backoff_then_fails(
    processor, sender, session_factory, sleeps
):
    sender.failures = 99
    event = paid_event(event_id="evt_fail_001", order_id="ord_fail_001", user_id="usr_alice")
    before = metric_value(
        "karvan_notifications_total", event_type="order.paid", status="failed"
    )

    assert processor.handle_envelope(event) is False

    assert sender.calls == 3
    assert sender.messages == []
    assert sleeps == [0.3, 0.9]
    stored = load_rows(session_factory)
    assert len(stored) == 1
    row = stored[0]
    assert row.status == "failed"
    assert row.attempts == 3
    assert row.sent_at is None
    assert row.provider_message_id is None
    assert row.error is not None
    assert "SMTPServerDisconnected" in row.error
    assert "connection lost" in row.error
    assert row.subject == "Your Karvan order ord_fail_001 is confirmed"
    assert metric_value(
        "karvan_notifications_total", event_type="order.paid", status="failed"
    ) == before + 1


def test_sender_recovering_on_second_attempt_clears_the_error(
    processor, sender, session_factory, sleeps
):
    sender.failures = 1
    event = paid_event(event_id="evt_recover_001", order_id="ord_recover_001")

    assert processor.handle_envelope(event) is True

    assert sender.calls == 2
    assert sleeps == [0.3]
    row = load_rows(session_factory)[0]
    assert row.status == "sent"
    assert row.attempts == 2
    assert row.error is None
    assert row.provider_message_id == sender.provider_id
    assert row.sent_at is not None


def test_retry_settings_can_be_overridden(session_factory, sender, sleeps):
    sender.failures = 99
    service = NotificationService(
        session_factory,
        sender,
        max_attempts=2,
        retry_base_seconds=0.5,
        sleep=sleeps.append,
    )

    assert service.handle_envelope(
        paid_event(event_id="evt_config_001", order_id="ord_config_001")
    ) is False

    assert sender.calls == 2
    assert sleeps == [0.5]
    row = load_rows(session_factory)[0]
    assert row.attempts == 2
    assert row.status == "failed"


def test_invalid_envelopes_are_dead_lettered_without_a_row(processor, sender, session_factory):
    unknown_type = paid_event(event_id="evt_bad_type")
    unknown_type["event_type"] = "order.created"
    blank_email = paid_event(event_id="evt_bad_email")
    blank_email["data"]["customer"]["email"] = ""
    zero_quantity = paid_event(event_id="evt_bad_quantity")
    zero_quantity["data"]["items"][0]["quantity"] = 0
    missing_order = paid_event(event_id="evt_bad_order")
    del missing_order["data"]["order_id"]

    for bad in [
        {},
        {"event_id": "evt_bad_shape", "event_type": "order.paid"},
        unknown_type,
        blank_email,
        zero_quantity,
        missing_order,
    ]:
        assert processor.handle_envelope(bad) is False

    assert sender.calls == 0
    assert load_rows(session_factory) == []


class BrokenSessionFactory:
    def __call__(self):
        raise OperationalError("SELECT 1", {}, RuntimeError("database is down"))


def test_claim_failure_asks_the_consumer_to_redeliver(sender):
    service = NotificationService(BrokenSessionFactory(), sender)

    with pytest.raises(NotificationStoreError):
        service.handle_envelope(
            paid_event(event_id="evt_db_down_001", order_id="ord_db_down_001")
        )

    assert sender.calls == 0


def test_processing_time_is_recorded_only_for_new_events(processor, sender):
    event = paid_event(event_id="evt_timing_001", order_id="ord_timing_001")
    before = metric_value(
        "karvan_notification_processing_seconds_count", event_type="order.paid"
    )

    assert processor.handle_envelope(event) is True
    assert processor.handle_envelope(event) is True

    after = metric_value(
        "karvan_notification_processing_seconds_count", event_type="order.paid"
    )
    assert after == before + 1
    assert sender.calls == 1


def test_error_text_is_bounded(processor, sender, session_factory):
    sender.failures = 99
    sender.error = RuntimeError("x" * 5000)

    assert processor.handle_envelope(
        paid_event(event_id="evt_big_error", order_id="ord_big_error")
    ) is False

    row = load_rows(session_factory)[0]
    assert row.error is not None
    assert len(row.error) <= 1000
    assert row.error.startswith("RuntimeError: ")

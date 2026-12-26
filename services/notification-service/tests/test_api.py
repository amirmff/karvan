import re
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from notification_test_helpers import (
    access_token,
    auth_headers,
    insert_notification,
    make_settings,
    paid_event,
)
from notification_service.main import create_app
from notification_service.service import NotificationService

NOTIFICATION_FIELDS = {
    "id",
    "event_id",
    "event_type",
    "order_id",
    "user_id",
    "recipient_email",
    "recipient_name",
    "subject",
    "body_text",
    "status",
    "error",
    "provider_message_id",
    "created_at",
    "updated_at",
    "sent_at",
}

BASE_TIME = datetime(2026, 1, 10, 12, 0, 0, tzinfo=timezone.utc)


@pytest.fixture
def app_settings():
    return make_settings()


@pytest.fixture
def app(engine, session_factory, sender, sleeps, app_settings):
    processor = NotificationService(
        session_factory,
        sender,
        from_address="Karvan <orders@karvan.local>",
        max_attempts=3,
        retry_base_seconds=0.0,
        sleep=sleeps.append,
    )
    return create_app(
        settings=app_settings,
        engine=engine,
        session_factory=session_factory,
        processor=processor,
    )


@pytest.fixture
def client(app):
    with TestClient(app) as test_client:
        yield test_client


class FakeConsumer:
    def __init__(self):
        self.is_connected = False
        self.started = False
        self.stopped = False

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True
        self.is_connected = False


def test_health_is_public_and_reports_the_service(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "notification-service",
        "version": "1.0.0",
    }


def test_ready_reports_database_ok_when_rabbitmq_is_disabled(client):
    response = client.get("/ready")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "service": "notification-service",
        "database": "ok",
        "rabbitmq": "disabled",
    }


def test_ready_returns_503_when_database_is_unavailable(client, monkeypatch):
    monkeypatch.setattr("notification_service.main.database_is_up", lambda engine: False)

    response = client.get("/ready")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "not_ready"
    assert body["database"] == "unavailable"
    assert client.get("/health").status_code == 200
    assert client.get("/health").json()["status"] == "ok"


def test_ready_gates_on_consumer_connection_and_tracks_disconnect(engine, session_factory):
    settings = make_settings(rabbitmq_enabled=True)
    fake_consumer = FakeConsumer()
    app = create_app(
        settings=settings,
        engine=engine,
        session_factory=session_factory,
        consumer=fake_consumer,
    )

    with TestClient(app) as client:
        assert fake_consumer.started is True
        not_ready = client.get("/ready")
        assert not_ready.status_code == 503
        assert not_ready.json()["status"] == "not_ready"
        assert not_ready.json()["database"] == "ok"
        assert not_ready.json()["rabbitmq"] == "disconnected"

        fake_consumer.is_connected = True
        ready = client.get("/ready")
        assert ready.status_code == 200
        assert ready.json()["status"] == "ready"
        assert ready.json()["rabbitmq"] == "connected"

        fake_consumer.is_connected = False
        lost = client.get("/ready")
        assert lost.status_code == 503
        assert lost.json()["rabbitmq"] == "disconnected"
        assert client.get("/health").status_code == 200

    assert fake_consumer.stopped is True


def test_disabled_rabbitmq_does_not_start_an_injected_consumer(engine, session_factory):
    fake_consumer = FakeConsumer()
    app = create_app(
        settings=make_settings(rabbitmq_enabled=False),
        engine=engine,
        session_factory=session_factory,
        consumer=fake_consumer,
    )

    with TestClient(app) as client:
        assert fake_consumer.started is False
        assert client.get("/ready").status_code == 200
    assert fake_consumer.stopped is True


def test_create_app_accepts_only_an_injected_session_factory(session_factory):
    app = create_app(
        settings=make_settings(),
        session_factory=session_factory,
    )
    with TestClient(app) as client:
        assert client.get("/ready").status_code == 200
        assert client.get("/notifications", headers=auth_headers("usr_alice")).json()["total"] == 0


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer not-a-token"}])
def test_list_and_get_require_authentication(client, headers):
    assert client.get("/notifications", headers=headers).status_code == 401
    assert client.get("/notifications/ntf_missing", headers=headers).status_code == 401


def test_token_from_another_issuer_is_rejected(client):
    headers = {"Authorization": f"Bearer {access_token('usr_alice', issuer='other-issuer')}"}
    response = client.get("/notifications", headers=headers)
    assert response.status_code == 401


def test_list_returns_own_notifications_newest_first(client, session_factory):
    older = insert_notification(
        session_factory,
        user_id="usr_alice",
        event_id="evt_list_a1",
        order_id="ord_a1",
        created_at=BASE_TIME,
    )
    newer = insert_notification(
        session_factory,
        user_id="usr_alice",
        event_id="evt_list_a2",
        order_id="ord_a2",
        created_at=BASE_TIME + timedelta(minutes=5),
    )
    insert_notification(
        session_factory,
        user_id="usr_bob",
        event_id="evt_list_b1",
        order_id="ord_b1",
        created_at=BASE_TIME + timedelta(minutes=10),
    )

    response = client.get("/notifications", headers=auth_headers("usr_alice"))

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    assert body["page"] == 1
    assert body["limit"] == 20
    assert body["pages"] == 1
    assert [item["id"] for item in body["items"]] == [newer, older]
    assert all(item["user_id"] == "usr_alice" for item in body["items"])
    assert set(body["items"][0]) == NOTIFICATION_FIELDS
    assert "body_html" not in body["items"][0]


def test_admin_sees_notifications_for_every_user(client, session_factory):
    insert_notification(
        session_factory,
        user_id="usr_alice",
        event_id="evt_admin_a1",
        created_at=BASE_TIME,
    )
    insert_notification(
        session_factory,
        user_id="usr_alice",
        event_id="evt_admin_a2",
        created_at=BASE_TIME + timedelta(minutes=1),
    )
    insert_notification(
        session_factory,
        user_id="usr_bob",
        event_id="evt_admin_b1",
        created_at=BASE_TIME + timedelta(minutes=2),
    )

    response = client.get("/notifications", headers=auth_headers("usr_admin", "admin"))

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 3
    assert {item["user_id"] for item in body["items"]} == {"usr_alice", "usr_bob"}
    assert body["items"][0]["user_id"] == "usr_bob"
    assert body["items"][0]["event_id"] == "evt_admin_b1"


def test_order_id_filter_respects_visibility(client, session_factory):
    alice_one = insert_notification(
        session_factory,
        user_id="usr_alice",
        event_id="evt_order_a1",
        order_id="ord_shared",
        created_at=BASE_TIME,
    )
    alice_two = insert_notification(
        session_factory,
        user_id="usr_alice",
        event_id="evt_order_a2",
        order_id="ord_shared",
        created_at=BASE_TIME + timedelta(minutes=1),
    )
    insert_notification(
        session_factory,
        user_id="usr_alice",
        event_id="evt_order_a3",
        order_id="ord_other",
        created_at=BASE_TIME + timedelta(minutes=2),
    )
    insert_notification(
        session_factory,
        user_id="usr_bob",
        event_id="evt_order_b1",
        order_id="ord_shared",
        created_at=BASE_TIME + timedelta(minutes=3),
    )

    alice = client.get(
        "/notifications",
        headers=auth_headers("usr_alice"),
        params={"order_id": "ord_shared"},
    )
    assert alice.status_code == 200
    assert alice.json()["total"] == 2
    assert [item["id"] for item in alice.json()["items"]] == [alice_two, alice_one]

    bob = client.get(
        "/notifications",
        headers=auth_headers("usr_bob"),
        params={"order_id": "ord_other"},
    )
    assert bob.status_code == 200
    assert bob.json() == {"items": [], "page": 1, "limit": 20, "total": 0, "pages": 0}

    admin = client.get(
        "/notifications",
        headers=auth_headers("usr_admin", "admin"),
        params={"order_id": "ord_shared"},
    )
    assert admin.status_code == 200
    assert admin.json()["total"] == 3


def test_status_filter_and_combined_filters(client, session_factory):
    sent_id = insert_notification(
        session_factory,
        user_id="usr_alice",
        event_id="evt_status_sent",
        order_id="ord_status_1",
        status="sent",
        created_at=BASE_TIME,
    )
    failed_id = insert_notification(
        session_factory,
        user_id="usr_alice",
        event_id="evt_status_failed",
        order_id="ord_status_1",
        status="failed",
        created_at=BASE_TIME + timedelta(minutes=1),
    )
    failed_two = insert_notification(
        session_factory,
        user_id="usr_alice",
        event_id="evt_status_failed_2",
        order_id="ord_status_2",
        status="failed",
        created_at=BASE_TIME + timedelta(minutes=2),
    )
    pending_id = insert_notification(
        session_factory,
        user_id="usr_alice",
        event_id="evt_status_pending",
        order_id="ord_status_3",
        status="pending",
        attempts=0,
        created_at=BASE_TIME + timedelta(minutes=3),
    )

    failed = client.get(
        "/notifications", headers=auth_headers("usr_alice"), params={"status": "failed"}
    )
    assert failed.status_code == 200
    assert failed.json()["total"] == 2
    assert [item["id"] for item in failed.json()["items"]] == [failed_two, failed_id]
    assert all(item["status"] == "failed" for item in failed.json()["items"])

    pending = client.get(
        "/notifications", headers=auth_headers("usr_alice"), params={"status": "pending"}
    )
    assert pending.json()["total"] == 1
    assert pending.json()["items"][0]["id"] == pending_id

    sent = client.get(
        "/notifications", headers=auth_headers("usr_alice"), params={"status": "sent"}
    )
    assert [item["id"] for item in sent.json()["items"]] == [sent_id]

    combined = client.get(
        "/notifications",
        headers=auth_headers("usr_alice"),
        params={"status": "failed", "order_id": "ord_status_1"},
    )
    assert combined.status_code == 200
    assert combined.json()["total"] == 1
    assert combined.json()["items"][0]["id"] == failed_id


def test_pagination_returns_newest_first_and_reports_pages(client, session_factory):
    seeded = []
    for index in range(5):
        seeded.append(
            insert_notification(
                session_factory,
                user_id="usr_alice",
                event_id=f"evt_page_{index}",
                order_id=f"ord_page_{index}",
                created_at=BASE_TIME + timedelta(minutes=index),
            )
        )

    first = client.get(
        "/notifications", headers=auth_headers("usr_alice"), params={"page": 1, "limit": 2}
    )
    assert first.status_code == 200
    assert first.json()["total"] == 5
    assert first.json()["pages"] == 3
    assert first.json()["page"] == 1
    assert first.json()["limit"] == 2
    assert [item["id"] for item in first.json()["items"]] == [seeded[4], seeded[3]]

    second = client.get(
        "/notifications", headers=auth_headers("usr_alice"), params={"page": 2, "limit": 2}
    )
    assert [item["id"] for item in second.json()["items"]] == [seeded[2], seeded[1]]

    third = client.get(
        "/notifications", headers=auth_headers("usr_alice"), params={"page": 3, "limit": 2}
    )
    assert [item["id"] for item in third.json()["items"]] == [seeded[0]]

    beyond = client.get(
        "/notifications", headers=auth_headers("usr_alice"), params={"page": 4, "limit": 2}
    )
    assert beyond.status_code == 200
    assert beyond.json()["items"] == []
    assert beyond.json()["total"] == 5
    assert beyond.json()["pages"] == 3


@pytest.mark.parametrize(
    "params",
    [
        {"limit": 0},
        {"limit": 101},
        {"limit": -1},
        {"page": 0},
        {"page": -3},
        {"status": "bogus"},
    ],
)
def test_invalid_query_parameters_are_rejected(client, params):
    response = client.get("/notifications", headers=auth_headers("usr_alice"), params=params)
    assert response.status_code == 422


def test_get_notification_returns_the_owners_record(client, session_factory):
    notification_id = insert_notification(
        session_factory,
        user_id="usr_alice",
        event_id="evt_get_owner",
        order_id="ord_get_owner",
        event_type="order.payment_failed",
        status="failed",
        attempts=3,
        error="SMTPServerDisconnected: connection lost",
        provider_message_id=None,
        sent_at=None,
        recipient_email="alice@example.com",
        recipient_name="Alice Buyer",
        subject="Payment for order ord_get_owner did not go through",
        body_text="Hi Alice Buyer,\n\nWe couldn't complete the payment for order ord_get_owner.",
        created_at=BASE_TIME,
    )

    response = client.get(
        f"/notifications/{notification_id}", headers=auth_headers("usr_alice")
    )

    assert response.status_code == 200
    body = response.json()
    assert set(body) == NOTIFICATION_FIELDS
    assert body["id"] == notification_id
    assert body["event_id"] == "evt_get_owner"
    assert body["event_type"] == "order.payment_failed"
    assert body["order_id"] == "ord_get_owner"
    assert body["user_id"] == "usr_alice"
    assert body["recipient_email"] == "alice@example.com"
    assert body["recipient_name"] == "Alice Buyer"
    assert body["subject"] == "Payment for order ord_get_owner did not go through"
    assert "We couldn't complete the payment" in body["body_text"]
    assert body["status"] == "failed"
    assert body["error"] == "SMTPServerDisconnected: connection lost"
    assert body["provider_message_id"] is None
    assert body["sent_at"] is None
    assert "body_html" not in body
    for field in ("created_at", "updated_at"):
        parsed = datetime.fromisoformat(body[field].replace("Z", "+00:00"))
        assert parsed.tzinfo is not None
        assert parsed == BASE_TIME


def test_admin_can_read_any_notification(client, session_factory):
    notification_id = insert_notification(
        session_factory, user_id="usr_alice", event_id="evt_get_admin", order_id="ord_get_admin"
    )

    response = client.get(
        f"/notifications/{notification_id}", headers=auth_headers("usr_admin", "admin")
    )

    assert response.status_code == 200
    assert response.json()["id"] == notification_id
    assert response.json()["user_id"] == "usr_alice"


def test_other_users_cannot_read_a_notification(client, session_factory):
    notification_id = insert_notification(
        session_factory, user_id="usr_alice", event_id="evt_get_other", order_id="ord_get_other"
    )

    response = client.get(
        f"/notifications/{notification_id}", headers=auth_headers("usr_bob")
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "You do not have access to this notification"
    owner = client.get(
        f"/notifications/{notification_id}", headers=auth_headers("usr_alice")
    )
    assert owner.status_code == 200


@pytest.mark.parametrize("user_id,role", [("usr_alice", "customer"), ("usr_admin", "admin")])
def test_missing_notification_returns_404(client, user_id, role):
    response = client.get(
        "/notifications/ntf_does_not_exist", headers=auth_headers(user_id, role)
    )
    assert response.status_code == 404
    assert response.json()["detail"] == "Notification not found"


def test_processed_event_is_visible_through_the_api(client, processor, sender):
    event = paid_event(
        event_id="evt_api_flow_001",
        order_id="ord_api_flow_001",
        user_id="usr_alice",
        name="Alice Buyer",
        email="alice@example.com",
    )
    assert processor.handle_envelope(event) is True

    listing = client.get("/notifications", headers=auth_headers("usr_alice"))
    assert listing.status_code == 200
    assert listing.json()["total"] == 1
    item = listing.json()["items"][0]
    assert item["status"] == "sent"
    assert item["event_id"] == "evt_api_flow_001"
    assert "Total: $129.00" in item["body_text"]
    assert item["provider_message_id"] == sender.provider_id
    assert item["sent_at"] is not None

    detail = client.get(
        f"/notifications/{item['id']}", headers=auth_headers("usr_alice")
    )
    assert detail.status_code == 200
    assert detail.json()["body_text"] == item["body_text"]
    assert sender.calls == 1


def test_metrics_endpoint_is_public_and_exposes_business_metrics(
    client, processor, sender
):
    assert processor.handle_envelope(
        paid_event(event_id="evt_metrics_001", order_id="ord_metrics_001")
    ) is True

    response = client.get("/metrics")

    assert response.status_code == 200
    assert "text/plain" in response.headers["content-type"]
    text = response.text
    for name in (
        "karvan_notifications_total",
        "karvan_notification_consumer_up",
        "karvan_notification_processing_seconds",
        "karvan_http_requests_total",
    ):
        assert name in text
    assert re.search(
        r'karvan_notifications_total\{[^}]*event_type="order\.paid"[^}]*status="sent"[^}]*\}',
        text,
    )
    assert re.search(r"^karvan_notification_consumer_up 1\.0$", text, re.MULTILINE)
    assert re.search(
        r'karvan_notification_processing_seconds_count\{[^}]*event_type="order\.paid"[^}]*\}',
        text,
    )

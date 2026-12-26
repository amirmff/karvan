import threading
import time
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from prometheus_client.parser import text_string_to_metric_families
from sqlalchemy import select

from karvan_common.auth import make_token
from karvan_common.ids import new_id
from karvan_common.timeutil import utcnow
from payment_service.config import Settings
from payment_service.main import create_app
from payment_service.models import Payment

SECRET = "payment-service-test-secret-0123456789abcdef0123456789abcdef"
ISSUER = "karvan-user-service"
ALICE = "usr_alice"
BOB = "usr_bob"
ADMIN = "usr_admin"
TIMEOUT_DELAY = 0.05

PAYMENT_FIELDS = {
    "id",
    "idempotency_key",
    "order_id",
    "user_id",
    "amount_cents",
    "currency",
    "status",
    "failure_code",
    "failure_message",
    "provider_reference",
    "created_at",
    "updated_at",
}


def make_settings(**overrides) -> Settings:
    values = {
        "database_url": "sqlite+pysqlite:///:memory:",
        "jwt_secret": SECRET,
        "jwt_issuer": ISSUER,
        "payment_timeout_delay_seconds": TIMEOUT_DELAY,
        "log_level": "WARNING",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


@pytest.fixture()
def app():
    return create_app(make_settings())


@pytest.fixture()
def client(app):
    with TestClient(app) as test_client:
        yield test_client


def bearer(
    user_id=ALICE,
    role="customer",
    *,
    secret=SECRET,
    issuer=ISSUER,
    token_type="access",
):
    token = make_token(
        user_id,
        f"{user_id}@example.com",
        role,
        secret=secret,
        issuer=issuer,
        token_type=token_type,
    )
    return {"Authorization": f"Bearer {token}"}


def post_payment(
    client,
    *,
    key=None,
    token="tok_success",
    order_id="ord_1001",
    amount_cents=1500,
    currency=None,
    headers=None,
):
    request_headers = dict(headers) if headers is not None else bearer()
    if key is not None:
        request_headers["Idempotency-Key"] = key
    payload = {"order_id": order_id, "amount_cents": amount_cents, "payment_token": token}
    if currency is not None:
        payload["currency"] = currency
    return client.post("/payments", json=payload, headers=request_headers)


def stored_payments(app):
    with app.state.session_factory() as session:
        return list(session.scalars(select(Payment).order_by(Payment.created_at, Payment.id)).all())


def seed_payment(
    app,
    *,
    key,
    user_id=ALICE,
    order_id="ord_seed",
    amount_cents=1000,
    currency="USD",
    status="succeeded",
    failure_code=None,
    failure_message=None,
    provider_reference="sim_seeded",
    created_at=None,
):
    now = created_at or utcnow()
    payment = Payment(
        id=new_id("pay"),
        idempotency_key=key,
        order_id=order_id,
        user_id=user_id,
        amount_cents=amount_cents,
        currency=currency,
        status=status,
        failure_code=failure_code,
        failure_message=failure_message,
        provider_reference=provider_reference,
        created_at=now,
        updated_at=now,
    )
    with app.state.session_factory() as session:
        session.add(payment)
        session.commit()
    return payment


def _metric_samples(client, name):
    response = client.get("/metrics")
    assert response.status_code == 200
    return [
        sample
        for family in text_string_to_metric_families(response.text)
        for sample in family.samples
        if sample.name == name
    ]


def metric_value(client, name, **labels):
    for sample in _metric_samples(client, name):
        if all(sample.labels.get(key) == value for key, value in labels.items()):
            return sample.value
    return 0.0


def metric_total(client, name):
    return sum(sample.value for sample in _metric_samples(client, name))


def parse_utc(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def test_health_returns_service_identity(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "payment-service",
        "version": "1.0.0",
    }


def test_health_does_not_need_a_configured_database():
    app = create_app(
        make_settings(
            database_url="postgresql+psycopg://karvan:karvan@127.0.0.1:1/karvan_payments"
        )
    )

    # No context manager: lifespan would wait for the unreachable database. Health must not.
    response = TestClient(app).get("/health")

    assert response.status_code == 200


def test_ready_returns_200_when_database_is_available(client):
    response = client.get("/ready")

    assert response.status_code == 200
    assert response.json()["status"] == "ready"


def test_ready_returns_503_when_database_is_unavailable(client, monkeypatch):
    monkeypatch.setattr("payment_service.main.database_is_up", lambda engine: False)

    response = client.get("/ready")

    assert response.status_code == 503


def test_success_creates_and_persists_a_succeeded_payment(client, app):
    response = post_payment(client, key="idem-success", amount_cents=2599)

    assert response.status_code == 201
    body = response.json()
    assert set(body) == PAYMENT_FIELDS
    assert body["id"].startswith("pay_")
    assert len(body["id"]) == 28
    int(body["id"][4:], 16)
    assert body["idempotency_key"] == "idem-success"
    assert body["order_id"] == "ord_1001"
    assert body["user_id"] == ALICE
    assert body["amount_cents"] == 2599
    assert body["currency"] == "USD"
    assert body["status"] == "succeeded"
    assert body["failure_code"] is None
    assert body["failure_message"] is None
    assert body["provider_reference"].startswith("sim_")
    int(body["provider_reference"][4:], 16)
    assert "payment_token" not in body
    assert "tok_success" not in response.text

    created_at = parse_utc(body["created_at"])
    updated_at = parse_utc(body["updated_at"])
    assert created_at.utcoffset() == timedelta(0)
    assert updated_at.utcoffset() == timedelta(0)
    assert created_at == updated_at

    rows = stored_payments(app)
    assert len(rows) == 1
    assert rows[0].id == body["id"]
    assert rows[0].status == "succeeded"
    assert rows[0].provider_reference == body["provider_reference"]
    assert rows[0].failure_code is None

    fetched = client.get(f"/payments/{body['id']}", headers=bearer())
    assert fetched.status_code == 200
    assert fetched.json() == body


def test_declined_card_returns_201_with_a_failed_payment(client, app):
    response = post_payment(client, key="idem-declined", token="tok_declined", amount_cents=4200)

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "failed"
    assert body["failure_code"] == "card_declined"
    assert body["failure_message"] == "The card was declined."
    assert body["provider_reference"] is None
    assert body["amount_cents"] == 4200
    assert body["currency"] == "USD"
    assert "tok_declined" not in response.text

    rows = stored_payments(app)
    assert len(rows) == 1
    assert rows[0].status == "failed"
    assert rows[0].failure_code == "card_declined"
    assert rows[0].failure_message == "The card was declined."
    assert rows[0].provider_reference is None


def test_insufficient_funds_returns_201_with_a_failed_payment(client, app):
    response = post_payment(
        client, key="idem-insufficient", token="tok_insufficient_funds", amount_cents=99999
    )

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "failed"
    assert body["failure_code"] == "insufficient_funds"
    assert body["failure_message"] == "The card has insufficient funds."
    assert body["provider_reference"] is None
    assert "tok_insufficient_funds" not in response.text

    rows = stored_payments(app)
    assert len(rows) == 1
    assert rows[0].status == "failed"
    assert rows[0].failure_code == "insufficient_funds"
    assert rows[0].provider_reference is None


def test_processor_error_returns_503_stores_nothing_and_can_be_retried(client, app):
    processed_before = metric_total(client, "karvan_payments_processed_total")

    response = post_payment(client, key="idem-error", token="tok_error", amount_cents=5000)

    assert response.status_code == 503
    assert response.json() == {"detail": "Payment processor is temporarily unavailable"}
    assert response.headers["Retry-After"] == "1"
    assert stored_payments(app) == []
    assert client.get("/payments", headers=bearer()).json()["total"] == 0
    assert metric_total(client, "karvan_payments_processed_total") == processed_before

    retry = post_payment(client, key="idem-error", token="tok_success", amount_cents=5000)
    assert retry.status_code == 201
    assert retry.json()["status"] == "succeeded"
    assert len(stored_payments(app)) == 1


def test_timeout_charges_persists_delays_the_response_and_replays_without_delay():
    slow_app = create_app(make_settings(payment_timeout_delay_seconds=0.2))
    with TestClient(slow_app) as slow_client:
        started = time.perf_counter()
        first = post_payment(
            slow_client, key="idem-timeout", token="tok_timeout", amount_cents=6000
        )
        first_elapsed = time.perf_counter() - started

        assert first.status_code == 201
        body = first.json()
        assert body["status"] == "succeeded"
        assert body["provider_reference"].startswith("sim_")
        assert body["failure_code"] is None
        assert body["failure_message"] is None
        assert first_elapsed >= 0.19
        rows = stored_payments(slow_app)
        assert len(rows) == 1
        assert rows[0].id == body["id"]
        assert rows[0].status == "succeeded"
        assert rows[0].provider_reference == body["provider_reference"]

        started = time.perf_counter()
        replay = post_payment(
            slow_client, key="idem-timeout", token="tok_timeout", amount_cents=6000
        )
        replay_elapsed = time.perf_counter() - started

        assert replay.status_code == 200
        assert replay.json() == body
        assert replay_elapsed < 0.15
        assert len(stored_payments(slow_app)) == 1


def test_timeout_commits_the_payment_before_sleeping(app, client, monkeypatch):
    import payment_service.main as main_module

    observed = {}

    def fake_sleep(seconds):
        with app.state.session_factory() as session:
            row = session.scalar(select(Payment).where(Payment.idempotency_key == "idem-commit"))
        observed["seconds"] = seconds
        observed["payment"] = row

    monkeypatch.setattr(main_module.time, "sleep", fake_sleep)

    response = post_payment(client, key="idem-commit", token="tok_timeout", amount_cents=1234)

    assert response.status_code == 201
    assert observed["seconds"] == pytest.approx(TIMEOUT_DELAY)
    payment = observed["payment"]
    assert payment is not None
    assert payment.id == response.json()["id"]
    assert payment.status == "succeeded"
    assert payment.provider_reference == response.json()["provider_reference"]


def test_retry_finds_the_committed_payment_while_the_timeout_response_is_pending():
    slow_app = create_app(make_settings(payment_timeout_delay_seconds=0.4))
    with TestClient(slow_app) as slow_client:
        outcome = {}

        def first_request():
            outcome["response"] = post_payment(
                slow_client,
                key="idem-slow",
                token="tok_timeout",
                order_id="ord_slow",
                amount_cents=3200,
            )

        worker = threading.Thread(target=first_request)
        worker.start()
        try:
            row = None
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                with slow_app.state.session_factory() as session:
                    row = session.scalar(
                        select(Payment).where(Payment.idempotency_key == "idem-slow")
                    )
                if row is not None:
                    break
                time.sleep(0.01)

            assert row is not None, "the timeout payment should be committed before the response"
            started = time.perf_counter()
            replay = post_payment(
                slow_client,
                key="idem-slow",
                token="tok_timeout",
                order_id="ord_slow",
                amount_cents=3200,
            )
            replay_elapsed = time.perf_counter() - started
            assert replay.status_code == 200
            assert replay.json()["id"] == row.id
            assert replay_elapsed < 0.35
        finally:
            worker.join(timeout=5)

        assert not worker.is_alive()
        assert outcome["response"].status_code == 201
        assert replay.json() == outcome["response"].json()


def test_replay_returns_200_with_the_existing_payment_and_ignores_the_token(client, app):
    first = post_payment(client, key="idem-replay", token="tok_success", amount_cents=1800)
    assert first.status_code == 201
    processed_before = metric_value(
        client, "karvan_payments_processed_total", status="succeeded", failure_code="none"
    )
    amount_before = metric_value(client, "karvan_payment_amount_cents_total", status="succeeded")

    replay = post_payment(client, key="idem-replay", token="tok_declined", amount_cents=1800)

    assert replay.status_code == 200
    assert replay.json() == first.json()
    assert len(stored_payments(app)) == 1
    assert (
        metric_value(
            client, "karvan_payments_processed_total", status="succeeded", failure_code="none"
        )
        == processed_before
    )
    assert (
        metric_value(client, "karvan_payment_amount_cents_total", status="succeeded")
        == amount_before
    )


def test_replay_of_a_failed_payment_ignores_the_token_too(client, app):
    first = post_payment(client, key="idem-failed-replay", token="tok_declined", amount_cents=700)
    assert first.status_code == 201

    replay = post_payment(client, key="idem-failed-replay", token="tok_success", amount_cents=700)

    assert replay.status_code == 200
    assert replay.json() == first.json()
    assert replay.json()["status"] == "failed"
    assert len(stored_payments(app)) == 1


def test_replay_with_an_error_token_returns_the_stored_payment(client, app):
    first = post_payment(client, key="idem-error-replay", token="tok_success", amount_cents=900)
    assert first.status_code == 201

    replay = post_payment(client, key="idem-error-replay", token="tok_error", amount_cents=900)

    assert replay.status_code == 200
    assert replay.json() == first.json()
    assert len(stored_payments(app)) == 1


@pytest.mark.parametrize(
    "change",
    [
        pytest.param({"order_id": "ord_2002"}, id="different-order"),
        pytest.param({"amount_cents": 1501}, id="different-amount"),
        pytest.param({"user_id": BOB}, id="different-user"),
    ],
)
def test_reusing_a_key_for_a_different_request_returns_409(client, app, change):
    first = post_payment(
        client, key="idem-conflict", token="tok_success", order_id="ord_1001", amount_cents=1500
    )
    assert first.status_code == 201

    headers = bearer(change["user_id"]) if "user_id" in change else None
    request = {"order_id": "ord_1001", "amount_cents": 1500}
    request.update({key: value for key, value in change.items() if key != "user_id"})
    conflict = post_payment(
        client, key="idem-conflict", token="tok_success", headers=headers, **request
    )

    assert conflict.status_code == 409
    assert conflict.json() == {
        "detail": "Idempotency-Key was already used for a different payment request"
    }
    rows = stored_payments(app)
    assert len(rows) == 1
    assert rows[0].id == first.json()["id"]
    assert rows[0].amount_cents == 1500


def test_reusing_a_key_for_a_payment_in_another_currency_returns_409(client, app):
    seed_payment(
        app, key="idem-eur", currency="EUR", order_id="ord_1001", amount_cents=1500, user_id=ALICE
    )

    response = post_payment(
        client, key="idem-eur", token="tok_success", order_id="ord_1001", amount_cents=1500
    )

    assert response.status_code == 409
    assert response.json() == {
        "detail": "Idempotency-Key was already used for a different payment request"
    }
    assert len(stored_payments(app)) == 1


def test_concurrent_duplicate_insert_replays_the_winning_payment(app, client, monkeypatch):
    existing = seed_payment(app, key="idem-race", order_id="ord_race", amount_cents=2500)
    import payment_service.main as main_module

    real_find = main_module._find_by_key
    calls = {"count": 0}

    def find_with_a_stale_first_lookup(session, idempotency_key):
        calls["count"] += 1
        if calls["count"] == 1:
            # Simulate the winning request committing after our lookup but before our insert.
            return None
        return real_find(session, idempotency_key)

    monkeypatch.setattr(main_module, "_find_by_key", find_with_a_stale_first_lookup)
    processed_before = metric_value(
        client, "karvan_payments_processed_total", status="succeeded", failure_code="none"
    )
    amount_before = metric_value(client, "karvan_payment_amount_cents_total", status="succeeded")

    response = post_payment(
        client, key="idem-race", token="tok_success", order_id="ord_race", amount_cents=2500
    )

    assert response.status_code == 200
    assert response.json()["id"] == existing.id
    assert calls["count"] == 2
    assert len(stored_payments(app)) == 1
    assert (
        metric_value(
            client, "karvan_payments_processed_total", status="succeeded", failure_code="none"
        )
        == processed_before
    )
    assert (
        metric_value(client, "karvan_payment_amount_cents_total", status="succeeded")
        == amount_before
    )


def test_concurrent_duplicate_insert_with_a_different_request_returns_409(
    app, client, monkeypatch
):
    existing = seed_payment(app, key="idem-race-mismatch", order_id="ord_race", amount_cents=2500)
    import payment_service.main as main_module

    real_find = main_module._find_by_key
    calls = {"count": 0}

    def find_with_a_stale_first_lookup(session, idempotency_key):
        calls["count"] += 1
        if calls["count"] == 1:
            return None
        return real_find(session, idempotency_key)

    monkeypatch.setattr(main_module, "_find_by_key", find_with_a_stale_first_lookup)

    response = post_payment(
        client, key="idem-race-mismatch", token="tok_success", order_id="ord_race", amount_cents=999
    )

    assert response.status_code == 409
    assert response.json() == {
        "detail": "Idempotency-Key was already used for a different payment request"
    }
    assert calls["count"] == 2
    rows = stored_payments(app)
    assert len(rows) == 1
    assert rows[0].id == existing.id
    assert rows[0].amount_cents == 2500


def test_a_new_key_creates_a_new_payment_for_the_same_order(client, app):
    first = post_payment(client, key="idem-first", order_id="ord_same", amount_cents=1500)
    second = post_payment(client, key="idem-second", order_id="ord_same", amount_cents=1500)

    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json()["id"] != second.json()["id"]
    assert first.json()["provider_reference"] != second.json()["provider_reference"]
    assert len(stored_payments(app)) == 2


def test_unknown_payment_token_is_rejected(client, app):
    response = post_payment(client, key="idem-unknown-token", token="tok_magic", amount_cents=1000)

    assert response.status_code == 422
    assert stored_payments(app) == []


def _payload(**overrides):
    values = {"order_id": "ord_1001", "amount_cents": 1500, "payment_token": "tok_success"}
    values.update(overrides)
    return values


INVALID_PAYLOADS = [
    pytest.param(_payload(order_id="ab"), id="short-order"),
    pytest.param(_payload(order_id="o" * 65), id="long-order"),
    pytest.param(_payload(amount_cents=0), id="zero-amount"),
    pytest.param(_payload(amount_cents=-25), id="negative-amount"),
    pytest.param(_payload(amount_cents=12.5), id="fractional-amount"),
    pytest.param(_payload(amount_cents="1500"), id="string-amount"),
    pytest.param(_payload(currency="EUR"), id="unsupported-currency"),
    pytest.param(_payload(currency="usd"), id="lowercase-currency"),
    pytest.param(_payload(payment_token="tok_magic"), id="unknown-token"),
    pytest.param({"order_id": "ord_1001", "amount_cents": 1500}, id="missing-token"),
    pytest.param({"order_id": "ord_1001", "payment_token": "tok_success"}, id="missing-amount"),
    pytest.param({"amount_cents": 1500, "payment_token": "tok_success"}, id="missing-order"),
]


@pytest.mark.parametrize("payload", INVALID_PAYLOADS)
def test_invalid_payment_payloads_are_rejected(client, app, payload):
    headers = {**bearer(), "Idempotency-Key": "idem-invalid"}

    response = client.post("/payments", json=payload, headers=headers)

    assert response.status_code == 422
    assert stored_payments(app) == []


@pytest.mark.parametrize(
    "key",
    [
        pytest.param(None, id="missing"),
        pytest.param("", id="empty"),
        pytest.param("   ", id="blank"),
        pytest.param("k" * 129, id="too-long"),
    ],
)
def test_idempotency_key_is_required_and_bounded(client, app, key):
    response = post_payment(client, key=key, token="tok_success")

    assert response.status_code == 422
    assert stored_payments(app) == []


def test_idempotency_key_of_128_characters_is_accepted(client):
    key = "k" * 128

    response = post_payment(client, key=key, token="tok_success")

    assert response.status_code == 201
    assert response.json()["idempotency_key"] == key


@pytest.mark.parametrize(
    "headers",
    [
        pytest.param({}, id="missing"),
        pytest.param({"Authorization": "Bearer not-a-token"}, id="garbage"),
        pytest.param({"Authorization": "Basic dXNlcjpwYXNz"}, id="wrong-scheme"),
        pytest.param(
            bearer(secret="wrong-secret-0123456789abcdef0123456789abcdef"), id="wrong-secret"
        ),
        pytest.param(bearer(issuer="some-other-issuer"), id="wrong-issuer"),
        pytest.param(bearer(token_type="refresh"), id="refresh-token"),
    ],
)
def test_payment_creation_requires_a_valid_access_token(client, app, headers):
    request_headers = {**headers, "Idempotency-Key": "idem-auth"}
    payload = {"order_id": "ord_1001", "amount_cents": 1500, "payment_token": "tok_success"}

    response = client.post("/payments", json=payload, headers=request_headers)

    assert response.status_code == 401
    assert "www-authenticate" in response.headers
    assert stored_payments(app) == []


def test_listing_and_reading_require_authentication(client):
    created = post_payment(client, key="idem-read-auth", token="tok_success")
    assert created.status_code == 201

    assert client.get("/payments").status_code == 401
    assert client.get(f"/payments/{created.json()['id']}").status_code == 401


def test_owner_can_read_and_other_customers_cannot(client):
    created = post_payment(client, key="idem-owner", token="tok_success", amount_cents=1999)
    payment_id = created.json()["id"]

    owner_view = client.get(f"/payments/{payment_id}", headers=bearer(ALICE))
    assert owner_view.status_code == 200
    assert owner_view.json() == created.json()

    other_view = client.get(f"/payments/{payment_id}", headers=bearer(BOB))
    assert other_view.status_code == 403
    assert other_view.json() == {"detail": "You do not have access to this payment"}

    admin_view = client.get(f"/payments/{payment_id}", headers=bearer(ADMIN, role="admin"))
    assert admin_view.status_code == 200
    assert admin_view.json() == created.json()


def test_unknown_payment_returns_404(client):
    response = client.get("/payments/pay_missing", headers=bearer())

    assert response.status_code == 404
    assert response.json() == {"detail": "Payment not found"}


def test_listing_is_scoped_to_the_owner_and_newest_first(client):
    created = []
    for user_id, key, order_id, amount_cents in [
        (ALICE, "list-a1", "ord_a1", 1100),
        (BOB, "list-b1", "ord_b1", 1200),
        (ALICE, "list-a2", "ord_a2", 1300),
        (BOB, "list-b2", "ord_b2", 1400),
        (ALICE, "list-a3", "ord_a3", 1500),
    ]:
        response = post_payment(
            client,
            key=key,
            headers=bearer(user_id),
            order_id=order_id,
            amount_cents=amount_cents,
        )
        assert response.status_code == 201
        created.append(response.json())

    alice = client.get("/payments", headers=bearer(ALICE))
    assert alice.status_code == 200
    body = alice.json()
    assert body["page"] == 1
    assert body["limit"] == 20
    assert body["total"] == 3
    assert body["pages"] == 1
    assert [item["id"] for item in body["items"]] == [
        created[4]["id"],
        created[2]["id"],
        created[0]["id"],
    ]
    assert all(item["user_id"] == ALICE for item in body["items"])

    bob = client.get("/payments", headers=bearer(BOB)).json()
    assert [item["id"] for item in bob["items"]] == [created[3]["id"], created[1]["id"]]
    assert bob["total"] == 2


def test_admin_lists_every_users_payments_newest_first(client):
    first = post_payment(
        client, key="admin-a", headers=bearer(ALICE), order_id="ord_alice", amount_cents=100
    )
    second = post_payment(
        client, key="admin-b", headers=bearer(BOB), order_id="ord_bob", amount_cents=200
    )
    third = post_payment(
        client,
        key="admin-c",
        headers=bearer(ADMIN, role="admin"),
        order_id="ord_admin",
        amount_cents=300,
    )
    assert first.status_code == second.status_code == third.status_code == 201

    body = client.get("/payments", headers=bearer(ADMIN, role="admin")).json()

    assert body["total"] == 3
    assert body["pages"] == 1
    assert [item["id"] for item in body["items"]] == [
        third.json()["id"],
        second.json()["id"],
        first.json()["id"],
    ]
    assert {item["user_id"] for item in body["items"]} == {ALICE, BOB, ADMIN}


def test_listing_filters_by_order_status_and_owner(client):
    first = post_payment(client, key="filter-1", order_id="ord_alpha", amount_cents=1000)
    second = post_payment(
        client, key="filter-2", order_id="ord_alpha", amount_cents=2000, token="tok_declined"
    )
    third = post_payment(
        client,
        key="filter-3",
        order_id="ord_beta",
        amount_cents=3000,
        token="tok_insufficient_funds",
    )
    bobs = post_payment(
        client,
        key="filter-4",
        headers=bearer(BOB),
        order_id="ord_alpha",
        amount_cents=4000,
        token="tok_success",
    )
    assert first.status_code == second.status_code == third.status_code == bobs.status_code == 201

    by_order = client.get("/payments?order_id=ord_alpha", headers=bearer(ALICE)).json()
    assert by_order["total"] == 2
    assert [item["id"] for item in by_order["items"]] == [
        second.json()["id"],
        first.json()["id"],
    ]

    failed = client.get("/payments?status=failed", headers=bearer(ALICE)).json()
    assert failed["total"] == 2
    assert [item["id"] for item in failed["items"]] == [
        third.json()["id"],
        second.json()["id"],
    ]

    combined = client.get(
        "/payments?order_id=ord_alpha&status=failed", headers=bearer(ALICE)
    ).json()
    assert combined["total"] == 1
    assert [item["id"] for item in combined["items"]] == [second.json()["id"]]

    admin_view = client.get(
        "/payments?order_id=ord_alpha", headers=bearer(ADMIN, role="admin")
    ).json()
    assert admin_view["total"] == 3
    assert {item["user_id"] for item in admin_view["items"]} == {ALICE, BOB}

    empty = client.get("/payments?order_id=ord_missing", headers=bearer(ALICE))
    assert empty.status_code == 200
    assert empty.json() == {"items": [], "page": 1, "limit": 20, "total": 0, "pages": 0}


def test_listing_paginates_in_newest_first_order(client):
    for index in range(1, 6):
        response = post_payment(
            client,
            key=f"page-{index}",
            order_id="ord_page",
            amount_cents=index * 100,
        )
        assert response.status_code == 201

    first_page = client.get("/payments?page=1&limit=2", headers=bearer()).json()
    assert [item["amount_cents"] for item in first_page["items"]] == [500, 400]
    assert first_page["page"] == 1
    assert first_page["limit"] == 2
    assert first_page["total"] == 5
    assert first_page["pages"] == 3

    second_page = client.get("/payments?page=2&limit=2", headers=bearer()).json()
    assert [item["amount_cents"] for item in second_page["items"]] == [300, 200]
    assert second_page["total"] == 5

    third_page = client.get("/payments?page=3&limit=2", headers=bearer()).json()
    assert [item["amount_cents"] for item in third_page["items"]] == [100]
    assert third_page["pages"] == 3

    beyond = client.get("/payments?page=4&limit=2", headers=bearer()).json()
    assert beyond["items"] == []
    assert beyond["page"] == 4
    assert beyond["total"] == 5
    assert beyond["pages"] == 3

    defaults = client.get("/payments", headers=bearer()).json()
    assert defaults["page"] == 1
    assert defaults["limit"] == 20
    assert defaults["pages"] == 1
    assert [item["amount_cents"] for item in defaults["items"]] == [500, 400, 300, 200, 100]


@pytest.mark.parametrize(
    "query",
    ["page=0", "page=-1", "page=abc", "limit=0", "limit=101", "status=refunded"],
)
def test_listing_rejects_invalid_query_parameters(client, query):
    response = client.get(f"/payments?{query}", headers=bearer())

    assert response.status_code == 422


def test_business_metrics_count_each_new_payment_once(client):
    def snapshot():
        return {
            "succeeded": metric_value(
                client, "karvan_payments_processed_total", status="succeeded", failure_code="none"
            ),
            "declined": metric_value(
                client,
                "karvan_payments_processed_total",
                status="failed",
                failure_code="card_declined",
            ),
            "insufficient": metric_value(
                client,
                "karvan_payments_processed_total",
                status="failed",
                failure_code="insufficient_funds",
            ),
            "amount_succeeded": metric_value(
                client, "karvan_payment_amount_cents_total", status="succeeded"
            ),
            "amount_failed": metric_value(
                client, "karvan_payment_amount_cents_total", status="failed"
            ),
            "processed_sum": metric_total(client, "karvan_payments_processed_total"),
        }

    before = snapshot()

    success = post_payment(client, key="metrics-success", amount_cents=2500, token="tok_success")
    assert success.status_code == 201
    replay = post_payment(client, key="metrics-success", amount_cents=2500, token="tok_success")
    assert replay.status_code == 200
    declined = post_payment(client, key="metrics-declined", amount_cents=700, token="tok_declined")
    assert declined.status_code == 201
    insufficient = post_payment(
        client, key="metrics-insufficient", amount_cents=900, token="tok_insufficient_funds"
    )
    assert insufficient.status_code == 201
    outage = post_payment(client, key="metrics-error", amount_cents=500, token="tok_error")
    assert outage.status_code == 503
    timeout = post_payment(client, key="metrics-timeout", amount_cents=1100, token="tok_timeout")
    assert timeout.status_code == 201

    after = snapshot()

    assert after["succeeded"] - before["succeeded"] == 2
    assert after["declined"] - before["declined"] == 1
    assert after["insufficient"] - before["insufficient"] == 1
    assert after["amount_succeeded"] - before["amount_succeeded"] == 2500 + 1100
    assert after["amount_failed"] - before["amount_failed"] == 700 + 900
    assert after["processed_sum"] - before["processed_sum"] == 4

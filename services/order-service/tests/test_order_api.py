import copy

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from karvan_common.auth import make_token
from order_service.config import Settings
from order_service.main import create_app
from order_service.models import Order, OutboxEvent
from order_service.upstream import CatalogUnavailable, PaymentOutcome, ProductNotFound

SECRET = "unit-test-secret-0123456789abcdef0123456789abcdef"
ISSUER = "karvan-user-service"

PRODUCTS = {
    "prd_notes": {
        "id": "prd_notes",
        "sku": "KAR-STA-01",
        "name": "Field Notes Trio",
        "price_cents": 2400,
        "currency": "USD",
        "stock": 2,
    },
    "prd_mat": {
        "id": "prd_mat",
        "sku": "KAR-DESK-01",
        "name": "Linen Desk Mat",
        "price_cents": 3900,
        "currency": "USD",
        "stock": 40,
    },
    "prd_lamp": {
        "id": "prd_lamp",
        "sku": "KAR-LGT-01",
        "name": "Arc Desk Lamp",
        "price_cents": 12900,
        "currency": "USD",
        "stock": 5,
    },
    "prd_throw": {
        "id": "prd_throw",
        "sku": "KAR-HOME-02",
        "name": "Wool Throw",
        "price_cents": 10000,
        "currency": "USD",
        "stock": 3,
    },
}

ADDRESS = {
    "full_name": "Maya Buyer",
    "address_line": "12 Niloofar Street",
    "city": "Tehran",
    "postal_code": "1234567890",
    "country": "IR",
}


def token(user_id="usr_buyer", email="buyer@example.com", role="customer"):
    return make_token(user_id, email, role, secret=SECRET, issuer=ISSUER)


def headers(user_id="usr_buyer", email="buyer@example.com", role="customer"):
    return {"Authorization": f"Bearer {token(user_id, email, role)}"}


class FakeCatalog:
    def __init__(self, products=None, unavailable=False):
        self.products = copy.deepcopy(products or PRODUCTS)
        self.unavailable = unavailable
        self.calls = []

    def fetch_product(self, product_id, *, request_id):
        self.calls.append((product_id, request_id))
        if self.unavailable:
            raise CatalogUnavailable(product_id)
        if product_id not in self.products:
            raise ProductNotFound(product_id)
        return dict(self.products[product_id])


class FakeGateway:
    def __init__(self, outcome=None):
        self.outcome = outcome or PaymentOutcome(status="succeeded", payment_id="pay_test")
        self.calls = []

    def charge(self, **kwargs):
        self.calls.append(kwargs)
        return self.outcome


@pytest.fixture()
def build(tmp_path):
    def factory(catalog=None, gateway=None):
        settings = Settings(
            database_url=f"sqlite+pysqlite:///{tmp_path.as_posix()}/orders.db",
            jwt_secret=SECRET,
            outbox_publisher_enabled=False,
            shipping_flat_cents=599,
            free_shipping_threshold_cents=10000,
        )
        catalog = catalog or FakeCatalog()
        gateway = gateway or FakeGateway()
        app = create_app(settings, catalog_client=catalog, payment_gateway=gateway)
        return TestClient(app), app, catalog, gateway

    return factory


def place_order(client, headers_, items=None, payment_token="tok_success", shipping=ADDRESS):
    return client.post(
        "/orders",
        headers=headers_,
        json={
            "items": items if items is not None else [{"product_id": "prd_lamp", "quantity": 1}],
            "shipping": shipping,
            "payment_token": payment_token,
        },
    )


def outbox_rows(app):
    with app.state.session_factory() as session:
        return list(session.scalars(select(OutboxEvent).order_by(OutboxEvent.created_at)).all())


def test_create_paid_order_with_free_shipping(build):
    client, app, catalog, gateway = build()
    with client:
        response = place_order(client, headers())
        assert response.status_code == 201
        body = response.json()
        assert body["status"] == "PAID"
        assert body["subtotal_cents"] == 12900
        assert body["shipping_cents"] == 0
        assert body["total_cents"] == 12900
        assert body["payment"]["status"] == "succeeded"
        assert body["payment"]["payment_id"] == "pay_test"
        assert body["items"] == [
            {
                "product_id": "prd_lamp",
                "sku": "KAR-LGT-01",
                "name": "Arc Desk Lamp",
                "unit_price_cents": 12900,
                "quantity": 1,
                "line_total_cents": 12900,
            }
        ]
        assert [event["event_type"] for event in body["events"]] == [
            "order.created",
            "payment.succeeded",
        ]
        assert body["shipping"]["city"] == "Tehran"

        call = gateway.calls[0]
        assert call["order_id"] == body["id"]
        assert call["amount_cents"] == 12900
        assert call["payment_token"] == "tok_success"
        assert call["authorization"].startswith("Bearer ")

        rows = outbox_rows(app)
        assert len(rows) == 1
        assert rows[0].event_type == "order.paid"
        payload = rows[0].payload
        assert payload["event_id"] == rows[0].id
        assert payload["event_type"] == "order.paid"
        assert payload["data"]["order_id"] == body["id"]
        assert payload["data"]["customer"] == {
            "id": "usr_buyer",
            "email": "buyer@example.com",
            "name": "Maya Buyer",
        }
        assert payload["data"]["items"][0]["name"] == "Arc Desk Lamp"
        assert payload["data"]["total_cents"] == 12900
        assert payload["data"]["shipping"]["postal_code"] == "1234567890"
        assert payload["data"]["failure_code"] is None


def test_multi_item_totals_include_shipping(build):
    client, _, _, _ = build()
    with client:
        response = place_order(
            client,
            headers(),
            items=[
                {"product_id": "prd_notes", "quantity": 2},
                {"product_id": "prd_mat", "quantity": 1},
            ],
        )
        assert response.status_code == 201
        body = response.json()
        assert body["subtotal_cents"] == 8700
        assert body["shipping_cents"] == 599
        assert body["total_cents"] == 9299
        assert len(body["items"]) == 2
        assert body["items"][0]["line_total_cents"] == 4800


def test_free_shipping_threshold_is_inclusive(build):
    client, _, _, _ = build()
    with client:
        response = place_order(
            client, headers(), items=[{"product_id": "prd_throw", "quantity": 1}]
        )
        assert response.status_code == 201
        assert response.json()["shipping_cents"] == 0
        assert response.json()["total_cents"] == 10000


def test_order_input_validation(build):
    client, _, _, _ = build()
    with client:
        assert place_order(client, headers(), items=[]).status_code == 422
        assert (
            place_order(
                client,
                headers(),
                items=[
                    {"product_id": "prd_mat", "quantity": 1},
                    {"product_id": "prd_mat", "quantity": 2},
                ],
            ).status_code
            == 422
        )
        assert place_order(
            client, headers(), items=[{"product_id": "prd_mat", "quantity": 0}]
        ).status_code == 422
        assert place_order(
            client, headers(), items=[{"product_id": "prd_mat", "quantity": 21}]
        ).status_code == 422
        assert place_order(client, headers(), payment_token="tok_magic").status_code == 422
        bad_address = dict(ADDRESS, city="   ")
        assert place_order(client, headers(), shipping=bad_address).status_code == 422
        assert client.post("/orders", json={}).status_code == 401
        assert client.post("/orders", headers=headers(), json={}).status_code == 422


def test_stock_and_product_errors(build):
    client, app, catalog, _ = build()
    with client:
        too_many = place_order(
            client, headers(), items=[{"product_id": "prd_notes", "quantity": 3}]
        )
        assert too_many.status_code == 409
        assert too_many.json()["detail"] == "Only 2 of Field Notes Trio left in stock"

        catalog.products["prd_notes"]["stock"] = 0
        out = place_order(client, headers(), items=[{"product_id": "prd_notes", "quantity": 1}])
        assert out.status_code == 409
        assert out.json()["detail"] == "Field Notes Trio is out of stock"

        unknown = place_order(
            client, headers(), items=[{"product_id": "prd_unknown", "quantity": 1}]
        )
        assert unknown.status_code == 422
        assert "was not found" in unknown.json()["detail"]

    with app.state.session_factory() as session:
        assert session.scalar(select(Order)) is None


def test_catalog_outage_returns_503_before_creating_order(build):
    catalog = FakeCatalog(unavailable=True)
    client, app, _, _ = build(catalog=catalog)
    with client:
        response = place_order(client, headers())
        assert response.status_code == 503
        assert "catalog is temporarily unavailable" in response.json()["detail"]
    with app.state.session_factory() as session:
        assert session.scalar(select(Order)) is None
        assert session.scalar(select(OutboxEvent)) is None


def test_declined_payment_marks_order_failed_and_queues_failure_event(build):
    outcome = PaymentOutcome(
        status="failed",
        payment_id="pay_declined",
        failure_code="card_declined",
        failure_message="The card was declined.",
    )
    gateway = FakeGateway(outcome)
    client, app, _, _ = build(gateway=gateway)
    with client:
        response = place_order(client, headers(), payment_token="tok_declined")
        assert response.status_code == 201
        body = response.json()
        assert body["status"] == "PAYMENT_FAILED"
        assert body["payment"] == {
            "payment_id": "pay_declined",
            "status": "failed",
            "failure_code": "card_declined",
            "failure_message": "The card was declined.",
        }
        assert [event["event_type"] for event in body["events"]] == [
            "order.created",
            "payment.failed",
        ]
        assert gateway.calls[0]["payment_token"] == "tok_declined"

        rows = outbox_rows(app)
        assert rows[0].event_type == "order.payment_failed"
        assert rows[0].payload["data"]["failure_code"] == "card_declined"
        assert rows[0].payload["data"]["failure_message"] == "The card was declined."


def test_unavailable_payment_is_recorded_as_failed_order(build):
    client, app, _, _ = build(gateway=FakeGateway(PaymentOutcome.unavailable()))
    with client:
        response = place_order(client, headers(), payment_token="tok_error")
        assert response.status_code == 201
        body = response.json()
        assert body["status"] == "PAYMENT_FAILED"
        assert body["payment"]["payment_id"] is None
        assert body["payment"]["status"] == "unavailable"
        assert body["payment"]["failure_code"] == "payment_service_unavailable"
        rows = outbox_rows(app)
        assert rows[0].event_type == "order.payment_failed"


def test_order_listing_and_ownership(build):
    client, app, _, _ = build()
    with client:
        first = place_order(client, headers()).json()
        second = place_order(
            client, headers(), items=[{"product_id": "prd_mat", "quantity": 1}]
        ).json()
        third_headers = headers("usr_other", "other@example.com")
        place_order(client, third_headers, items=[{"product_id": "prd_notes", "quantity": 1}])

        own = client.get("/orders", headers=headers())
        assert own.status_code == 200
        assert own.json()["total"] == 2
        assert own.json()["pages"] == 1
        assert {order["id"] for order in own.json()["items"]} == {first["id"], second["id"]}

        other = client.get("/orders", headers=third_headers)
        assert other.json()["total"] == 1

        forbidden = client.get("/orders?all=true", headers=headers())
        assert forbidden.status_code == 403
        admin_headers = headers("usr_admin", "admin@karvan.store", "admin")
        all_orders = client.get("/orders?all=true", headers=admin_headers)
        assert all_orders.status_code == 200
        assert all_orders.json()["total"] == 3

        filtered = client.get("/orders?status=PAYMENT_FAILED", headers=headers())
        assert filtered.json()["total"] == 0
        assert client.get("/orders?status=NONSENSE", headers=headers()).status_code == 422
        assert client.get("/orders").status_code == 401

        own_detail = client.get(f"/orders/{first['id']}", headers=headers())
        assert own_detail.status_code == 200
        assert client.get(f"/orders/{first['id']}", headers=third_headers).status_code == 404
        assert client.get(f"/orders/{first['id']}", headers=admin_headers).status_code == 200
        assert client.get("/orders/ord_missing", headers=headers()).status_code == 404

        page = client.get("/orders?page=2&limit=1", headers=headers())
        assert page.json()["total"] == 2
        assert page.json()["pages"] == 2
        assert len(page.json()["items"]) == 1


def test_admin_status_transitions_are_tracked(build):
    client, _, _, _ = build()
    admin_headers = headers("usr_admin", "admin@karvan.store", "admin")
    with client:
        created = place_order(client, headers()).json()
        order_id = created["id"]

        assert (
            client.patch(
                f"/orders/{order_id}/status", headers=headers(), json={"status": "SHIPPED"}
            ).status_code
            == 403
        )
        assert (
            client.patch(
                f"/orders/{order_id}/status",
                headers=admin_headers,
                json={"status": "CANCELLED"},
            ).status_code
            == 409
        )
        shipped = client.patch(
            f"/orders/{order_id}/status",
            headers=admin_headers,
            json={"status": "SHIPPED", "note": "Left the warehouse with Post"},
        )
        assert shipped.status_code == 200
        assert shipped.json()["status"] == "SHIPPED"
        assert shipped.json()["events"][-1]["event_type"] == "order.shipped"
        assert shipped.json()["events"][-1]["note"] == "Left the warehouse with Post"

        delivered = client.patch(
            f"/orders/{order_id}/status", headers=admin_headers, json={"status": "DELIVERED"}
        )
        assert delivered.status_code == 200
        assert delivered.json()["status"] == "DELIVERED"
        assert delivered.json()["events"][-1]["event_type"] == "order.delivered"

        again = client.patch(
            f"/orders/{order_id}/status", headers=admin_headers, json={"status": "SHIPPED"}
        )
        assert again.status_code == 409
        assert client.patch(
            "/orders/ord_missing/status", headers=admin_headers, json={"status": "SHIPPED"}
        ).status_code == 404
        assert client.patch(
            f"/orders/{order_id}/status", headers=admin_headers, json={"status": "PAID"}
        ).status_code == 422


def test_failed_order_can_be_cancelled(build):
    outcome = PaymentOutcome(
        status="failed", payment_id="pay_x", failure_code="insufficient_funds",
        failure_message="Insufficient funds.",
    )
    client, _, _, _ = build(gateway=FakeGateway(outcome))
    admin_headers = headers("usr_admin", "admin@karvan.store", "admin")
    with client:
        failed = place_order(client, headers(), payment_token="tok_insufficient_funds").json()
        assert failed["status"] == "PAYMENT_FAILED"
        cancelled = client.patch(
            f"/orders/{failed['id']}/status",
            headers=admin_headers,
            json={"status": "CANCELLED"},
        )
        assert cancelled.status_code == 200
        assert cancelled.json()["status"] == "CANCELLED"
        assert cancelled.json()["events"][-1]["event_type"] == "order.cancelled"


def test_health_ready_and_metrics(build):
    client, _, _, _ = build()
    with client:
        assert client.get("/health").json()["service"] == "order-service"
        assert client.get("/ready").status_code == 200
        place_order(client, headers())
        metrics = client.get("/metrics").text
        assert "karvan_orders_created_total" in metrics
        assert 'karvan_orders_created_total{status="paid"}' in metrics
        assert "karvan_circuit_breaker_state" in metrics
        assert "karvan_outbox_events_pending" in metrics

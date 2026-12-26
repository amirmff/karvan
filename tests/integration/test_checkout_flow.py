import time
import uuid

import httpx
import pytest

from tests.integration.conftest import address

pytestmark = pytest.mark.integration


def wait_for_notification(client, headers, order_id, event_type, timeout=25.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get("/api/notifications", params={"order_id": order_id}, headers=headers)
        if response.status_code == 200:
            items = response.json()["items"]
            if items and items[0]["status"] == "sent" and items[0]["event_type"] == event_type:
                return items[0]
        time.sleep(0.5)
    raise AssertionError(f"notification {event_type} for {order_id} did not arrive within {timeout}s")


def expected_totals(catalog, lines):
    subtotal = sum(catalog[product_id]["price_cents"] * quantity for product_id, quantity in lines)
    shipping = 0 if subtotal >= 10000 else 599
    return subtotal, shipping, subtotal + shipping


def test_public_catalog_search_and_categories(api, catalog):
    assert len(catalog) >= 12
    assert {"prd_linen_mat", "prd_field_notes", "prd_arc_lamp"} <= set(catalog)
    assert catalog["prd_linen_mat"]["currency"] == "USD"
    assert catalog["prd_linen_mat"]["price_cents"] == 3900
    assert catalog["prd_field_notes"]["price_cents"] == 2400

    search = api.get("/api/products", params={"q": "lamp"})
    assert search.status_code == 200
    assert any("lamp" in item["name"].lower() for item in search.json()["items"])

    stationery = api.get("/api/products", params={"category": "stationery", "in_stock": "true"})
    assert stationery.status_code == 200
    assert stationery.json()["total"] >= 1
    assert all(item["category"].lower() == "stationery" for item in stationery.json()["items"])

    cheap = api.get("/api/products", params={"max_price": 3000, "sort": "price_asc"})
    prices = [item["price_cents"] for item in cheap.json()["items"]]
    assert prices and prices == sorted(prices) and max(prices) <= 3000

    categories = api.get("/api/categories")
    assert categories.status_code == 200
    names = {entry["name"]: entry["product_count"] for entry in categories.json()}
    assert "Desk" in names and names["Desk"] >= 2


def test_register_login_refresh_and_profile(api, customer):
    tokens = customer["tokens"]
    assert tokens["token_type"] == "bearer"
    login = api.post(
        "/api/auth/login", json={"email": customer["email"], "password": customer["password"]}
    )
    assert login.status_code == 200
    refreshed = api.post("/api/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert refreshed.status_code == 200
    assert refreshed.json()["access_token"] != tokens["access_token"]
    assert refreshed.json()["user"]["id"] == customer["id"]

    me = api.get("/api/users/me", headers=customer["headers"])
    assert me.status_code == 200 and me.json()["full_name"] == "Nima Shopper"
    updated = api.patch(
        "/api/users/me",
        headers=customer["headers"],
        json={"city": "Isfahan", "country": "IR", "full_name": "Nima S. Shopper"},
    )
    assert updated.status_code == 200
    assert updated.json()["city"] == "Isfahan" and updated.json()["full_name"] == "Nima S. Shopper"
    assert "password" not in updated.text

    wrong = api.post(
        "/api/auth/login",
        json={"email": customer["email"], "password": "wrong-password"},
    )
    assert wrong.status_code == 401


def test_product_crud_and_admin_guard(api, admin_headers, customer):
    suffix = uuid.uuid4().hex[:8]
    payload = {
        "sku": f"TST-{suffix.upper()}",
        "name": f"Integration Test Notebook {suffix}",
        "slug": f"integration-notebook-{suffix}",
        "description": "A temporary product for the integration suite.",
        "category": "Stationery",
        "price_cents": 1800,
        "stock": 4,
        "tags": ["test"],
    }
    forbidden = api.post("/api/products", headers=customer["headers"], json=payload)
    assert forbidden.status_code == 403
    anonymous = api.post("/api/products", json=payload)
    assert anonymous.status_code == 401

    created = api.post("/api/products", headers=admin_headers, json=payload)
    assert created.status_code == 201, created.text
    product = created.json()
    assert product["slug"] == payload["slug"]

    duplicate = api.post("/api/products", headers=admin_headers, json=payload)
    assert duplicate.status_code == 409

    updated = api.patch(
        f"/api/products/{product['id']}",
        headers=admin_headers,
        json={"price_cents": 2100, "stock": 7},
    )
    assert updated.status_code == 200
    assert updated.json()["price_cents"] == 2100 and updated.json()["stock"] == 7
    assert api.get(f"/api/products/{product['slug']}").json()["price_cents"] == 2100

    found = api.get("/api/products", params={"q": f"Notebook {suffix}"})
    assert any(item["id"] == product["id"] for item in found.json()["items"])

    deleted = api.delete(f"/api/products/{product['id']}", headers=admin_headers)
    assert deleted.status_code == 204
    assert api.get(f"/api/products/{product['id']}").status_code == 404


def test_paid_order_end_to_end(api, customer, admin_headers, catalog):
    lines = [("prd_linen_mat", 1), ("prd_field_notes", 2)]
    subtotal, shipping, total = expected_totals(catalog, lines)
    response = api.post(
        "/api/orders",
        headers=customer["headers"],
        json={
            "items": [{"product_id": product_id, "quantity": quantity} for product_id, quantity in lines],
            "shipping": address("Nima Shopper"),
            "payment_token": "tok_success",
        },
    )
    assert response.status_code == 201, response.text
    order = response.json()
    assert order["status"] == "PAID"
    assert order["user_id"] == customer["id"]
    assert order["subtotal_cents"] == subtotal
    assert order["shipping_cents"] == shipping
    assert order["total_cents"] == total
    assert order["currency"] == "USD"
    assert [event["event_type"] for event in order["events"]] == [
        "order.created",
        "payment.succeeded",
    ]
    assert order["payment"]["status"] == "succeeded"
    assert order["payment"]["payment_id"].startswith("pay_")
    assert order["items"][0]["unit_price_cents"] == catalog["prd_linen_mat"]["price_cents"]

    fetched = api.get(f"/api/orders/{order['id']}", headers=customer["headers"])
    assert fetched.status_code == 200
    assert fetched.json()["id"] == order["id"]
    listing = api.get("/api/orders", headers=customer["headers"])
    assert any(item["id"] == order["id"] for item in listing.json()["items"])

    payments = api.get(
        "/api/payments", params={"order_id": order["id"]}, headers=customer["headers"]
    )
    assert payments.status_code == 200
    assert payments.json()["total"] == 1
    payment = payments.json()["items"][0]
    assert payment["status"] == "succeeded"
    assert payment["amount_cents"] == total
    assert payment["id"] == order["payment"]["payment_id"]

    notice = wait_for_notification(api, customer["headers"], order["id"], "order.paid")
    assert notice["recipient_email"] == customer["email"]
    assert order["id"] in notice["subject"]
    assert catalog["prd_linen_mat"]["name"] in notice["body_text"]
    assert catalog["prd_field_notes"]["name"] in notice["body_text"]
    assert "Shipping address:" in notice["body_text"]
    assert notice["provider_message_id"]

    admin_view = api.get("/api/orders", params={"all": "true", "limit": 100}, headers=admin_headers)
    assert admin_view.status_code == 200
    assert any(item["id"] == order["id"] for item in admin_view.json()["items"])

    shipped = api.patch(
        f"/api/orders/{order['id']}/status",
        headers=admin_headers,
        json={"status": "SHIPPED", "note": "Packed and handed to the courier"},
    )
    assert shipped.status_code == 200
    assert shipped.json()["events"][-1]["event_type"] == "order.shipped"
    delivered = api.patch(
        f"/api/orders/{order['id']}/status", headers=admin_headers, json={"status": "DELIVERED"}
    )
    assert delivered.status_code == 200
    assert delivered.json()["status"] == "DELIVERED"
    invalid = api.patch(
        f"/api/orders/{order['id']}/status", headers=admin_headers, json={"status": "SHIPPED"}
    )
    assert invalid.status_code == 409


def test_declined_card_creates_failed_order_and_email(api, customer, catalog):
    response = api.post(
        "/api/orders",
        headers=customer["headers"],
        json={
            "items": [{"product_id": "prd_field_notes", "quantity": 1}],
            "shipping": address("Nima Shopper"),
            "payment_token": "tok_declined",
        },
    )
    assert response.status_code == 201, response.text
    order = response.json()
    assert order["status"] == "PAYMENT_FAILED"
    assert order["payment"]["status"] == "failed"
    assert order["payment"]["failure_code"] == "card_declined"
    assert order["payment"]["failure_message"] == "The card was declined."
    assert order["payment"]["payment_id"].startswith("pay_")
    assert [event["event_type"] for event in order["events"]] == [
        "order.created",
        "payment.failed",
    ]

    notice = wait_for_notification(
        api, customer["headers"], order["id"], "order.payment_failed"
    )
    assert order["id"] in notice["subject"]
    assert "declined" in notice["body_text"].lower()
    assert "no charge" in notice["body_text"].lower() or "not charged" in notice["body_text"].lower()
    assert notice["status"] == "sent"


def test_timeout_retry_creates_one_payment(api, customer, catalog):
    response = api.post(
        "/api/orders",
        headers={**customer["headers"], "X-Request-ID": f"it-timeout-{uuid.uuid4().hex[:8]}"},
        json={
            "items": [{"product_id": "prd_field_notes", "quantity": 1}],
            "shipping": address(),
            "payment_token": "tok_timeout",
        },
    )
    assert response.status_code == 201, response.text
    order = response.json()
    assert order["status"] == "PAID"
    assert order["payment"]["status"] == "succeeded"
    assert order["shipping_cents"] == 599
    assert order["total_cents"] == 2999

    payments = api.get(
        "/api/payments", params={"order_id": order["id"]}, headers=customer["headers"]
    )
    assert payments.status_code == 200
    assert payments.json()["total"] == 1
    assert payments.json()["items"][0]["id"] == order["payment"]["payment_id"]
    assert order["payment"]["payment_id"].startswith("pay_")


def test_authentication_and_ownership_boundaries(api, customer):
    assert api.get("/api/orders").status_code == 401
    assert api.get("/api/users/me", headers={"Authorization": "Bearer not-a-token"}).status_code == 401
    assert api.get("/api/orders", params={"all": "true"}, headers=customer["headers"]).status_code == 403

    other_email = f"other-{uuid.uuid4().hex[:8]}@example.com"
    registered = api.post(
        "/api/auth/register",
        json={"email": other_email, "password": "Another!Pass9", "full_name": "Other Buyer"},
    ).json()
    other_headers = {"Authorization": f"Bearer {registered['access_token']}"}
    created = api.post(
        "/api/orders",
        headers=customer["headers"],
        json={
            "items": [{"product_id": "prd_field_notes", "quantity": 1}],
            "shipping": address(),
            "payment_token": "tok_success",
        },
    )
    assert created.status_code == 201
    order_id = created.json()["id"]
    assert api.get(f"/api/orders/{order_id}", headers=other_headers).status_code == 404
    assert (
        api.patch(
            f"/api/orders/{order_id}/status", headers=other_headers, json={"status": "SHIPPED"}
        ).status_code
        == 403
    )
    assert (
        api.get(
            "/api/notifications", params={"order_id": order_id}, headers=other_headers
        ).json()["total"]
        == 0
    )
    payments = api.get(
        "/api/payments", params={"order_id": order_id}, headers=other_headers
    )
    assert payments.status_code == 200 and payments.json()["total"] == 0

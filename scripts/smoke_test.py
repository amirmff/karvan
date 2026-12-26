#!/usr/bin/env python3
"""Exercise the main Karvan journey through the gateway or Kubernetes ingress."""

from __future__ import annotations

import argparse
import os
import sys
import time
import uuid
from typing import Any

import httpx

ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "admin@karvan.store")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "KarvanAdmin!2026")


class SmokeFailure(RuntimeError):
    pass


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise SmokeFailure(message)
    print(f"  ok  {message}")


def expect_status(response: httpx.Response, expected: int, label: str) -> None:
    if response.status_code != expected:
        body = response.text[:500]
        raise SmokeFailure(f"{label}: expected HTTP {expected}, got {response.status_code}: {body}")
    print(f"  ok  {label} (HTTP {response.status_code})")


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def poll_notification(
    client: httpx.Client,
    headers: dict[str, str],
    order_id: str,
    *,
    event_type: str,
    timeout: float = 25.0,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    last_seen = "nothing"
    while time.monotonic() < deadline:
        response = client.get("/api/notifications", params={"order_id": order_id}, headers=headers)
        if response.status_code == 200:
            items = response.json().get("items", [])
            if items:
                item = items[0]
                last_seen = str(item.get("status"))
                if item.get("status") == "sent" and item.get("event_type") == event_type:
                    return item
        time.sleep(0.5)
    raise SmokeFailure(
        f"notification for {order_id} ({event_type}) was not sent within {timeout:.0f}s; last status: {last_seen}"
    )


def run(args: argparse.Namespace) -> None:
    host = args.host
    client = httpx.Client(
        base_url=args.base_url.rstrip("/"),
        timeout=httpx.Timeout(args.timeout),
        headers={"Host": host, "Accept": "application/json"},
        trust_env=False,
    )
    run_id = uuid.uuid4().hex[:8]
    print(f"Karvan smoke test against {args.base_url} (Host: {host})")

    with client:
        deadline = time.monotonic() + 45
        while True:
            try:
                health = client.get("/health")
                if health.status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            if time.monotonic() > deadline:
                raise SmokeFailure("the gateway did not answer /health within 45s")
            time.sleep(1)
        print("  ok  gateway is answering")

        print("Authentication")
        admin_response = client.post(
            "/api/auth/login",
            json={"email": args.admin_email, "password": args.admin_password},
        )
        expect_status(admin_response, 200, "administrator login")
        admin_token = admin_response.json()["access_token"]
        admin_headers = auth(admin_token)

        email = f"smoke-{run_id}@example.com"
        password = "SmokeTest!2026"
        register = client.post(
            "/api/auth/register",
            json={"email": email, "password": password, "full_name": "Smoke Tester"},
        )
        expect_status(register, 201, "customer registration")
        customer = register.json()
        customer_token = customer["access_token"]
        customer_headers = auth(customer_token)
        expect(
            customer["user"]["role"] == "customer" and customer["user"]["email"] == email,
            "new account has the customer role",
        )

        login = client.post("/api/auth/login", json={"email": email, "password": password})
        expect_status(login, 200, "customer login")
        profile = client.get("/api/users/me", headers=customer_headers)
        expect_status(profile, 200, "read own profile")
        expect(profile.json()["full_name"] == "Smoke Tester", "profile belongs to the new account")

        print("Catalog and product administration")
        catalog = client.get("/api/products", params={"limit": 100})
        expect_status(catalog, 200, "list products")
        products = {item["id"]: item for item in catalog.json()["items"]}
        expect(len(products) >= 12, "catalog has at least 12 seeded products")
        expect("prd_linen_mat" in products, "seed product prd_linen_mat is present")
        expect("prd_field_notes" in products, "seed product prd_field_notes is present")

        search = client.get("/api/products", params={"q": "lamp", "in_stock": "true"})
        expect_status(search, 200, "search products for 'lamp'")
        expect(len(search.json()["items"]) >= 1, "search returns a matching product")

        sku = f"SMK-{run_id.upper()}"
        slug = f"smoke-notebook-{run_id}"
        create_product = client.post(
            "/api/products",
            headers=admin_headers,
            json={
                "sku": sku,
                "name": f"Smoke Test Notebook {run_id}",
                "slug": slug,
                "description": "Temporary item created by the smoke check.",
                "category": "Stationery",
                "price_cents": 1500,
                "stock": 3,
                "tags": ["smoke"],
            },
        )
        expect_status(create_product, 201, "admin creates a product")
        created = create_product.json()
        expect(created["slug"] == slug and created["price_cents"] == 1500, "created product matches")

        forbidden = client.post(
            "/api/products",
            headers=customer_headers,
            json={
                "sku": f"NOPE-{run_id.upper()}",
                "name": "Not allowed",
                "category": "Stationery",
                "price_cents": 100,
                "stock": 1,
            },
        )
        expect_status(forbidden, 403, "customers cannot create products")

        update_product = client.patch(
            f"/api/products/{created['id']}", headers=admin_headers, json={"price_cents": 1800}
        )
        expect_status(update_product, 200, "admin updates a product")
        expect(update_product.json()["price_cents"] == 1800, "updated price is stored")
        expect(
            client.get(f"/api/products/{slug}").json()["price_cents"] == 1800,
            "product can be read by slug",
        )
        expect_status(
            client.delete(f"/api/products/{created['id']}", headers=admin_headers),
            204,
            "admin deletes a product",
        )
        expect_status(
            client.get(f"/api/products/{created['id']}"), 404, "deleted product is gone"
        )

        print("Paid order, payment and notification")
        address = {
            "full_name": "Smoke Tester",
            "address_line": "1 Test Lane",
            "city": "Tehran",
            "postal_code": "1234567890",
            "country": "IR",
        }
        mat = products["prd_linen_mat"]
        notes = products["prd_field_notes"]
        items = [
            {"product_id": mat["id"], "quantity": 1},
            {"product_id": notes["id"], "quantity": 2},
        ]
        expected_subtotal = mat["price_cents"] + 2 * notes["price_cents"]
        expected_shipping = 0 if expected_subtotal >= 10000 else 599
        expected_total = expected_subtotal + expected_shipping

        paid_response = client.post(
            "/api/orders",
            headers={**customer_headers, "X-Request-ID": f"smoke-{run_id}-paid"},
            json={"items": items, "shipping": address, "payment_token": "tok_success"},
        )
        expect_status(paid_response, 201, "place a paid order")
        paid = paid_response.json()
        expect(paid["status"] == "PAID", "order status is PAID")
        expect(paid["subtotal_cents"] == expected_subtotal, "subtotal uses catalog prices")
        expect(paid["shipping_cents"] == expected_shipping, "shipping rule is applied")
        expect(paid["total_cents"] == expected_total, "order total is correct")
        expect(paid["payment"]["status"] == "succeeded", "payment succeeded")
        expect(
            isinstance(paid["payment"]["payment_id"], str)
            and paid["payment"]["payment_id"].startswith("pay_"),
            "order stores the payment id",
        )
        expect(
            [event["event_type"] for event in paid["events"]]
            == ["order.created", "payment.succeeded"],
            "order history has creation and payment events",
        )
        expect(
            client.get(f"/api/orders/{paid['id']}", headers=customer_headers).status_code == 200,
            "the customer can read the order",
        )
        own_orders = client.get("/api/orders", headers=customer_headers).json()
        expect(
            any(order["id"] == paid["id"] for order in own_orders["items"]),
            "the order appears in the customer's list",
        )
        payment_list = client.get(
            "/api/payments", params={"order_id": paid["id"]}, headers=customer_headers
        )
        expect_status(payment_list, 200, "list payments for the order")
        expect(payment_list.json()["total"] == 1, "exactly one payment was recorded")

        notification = poll_notification(
            client, customer_headers, paid["id"], event_type="order.paid"
        )
        expect(notification["status"] == "sent", "paid order notification is marked sent")
        expect(notification["subject"] != "", "notification has a subject")
        expect(
            "Smoke Test Notebook" not in notification["body_text"],
            "notification only contains the ordered items",
        )
        expect(
            mat["name"] in notification["body_text"] and notes["name"] in notification["body_text"],
            "notification body lists the ordered products",
        )
        print(f"  ..  order {paid['id']} -> notification {notification['id']}")

        print("Declined payment")
        declined_response = client.post(
            "/api/orders",
            headers=customer_headers,
            json={
                "items": [{"product_id": notes["id"], "quantity": 1}],
                "shipping": address,
                "payment_token": "tok_declined",
            },
        )
        expect_status(declined_response, 201, "place an order with a declined card")
        declined = declined_response.json()
        expect(declined["status"] == "PAYMENT_FAILED", "order status is PAYMENT_FAILED")
        expect(declined["payment"]["status"] == "failed", "payment is recorded as failed")
        expect(declined["payment"]["failure_code"] == "card_declined", "failure code is saved")
        expect(declined["payment"]["payment_id"] is not None, "failed payment is still recorded")
        expect(
            [event["event_type"] for event in declined["events"]]
            == ["order.created", "payment.failed"],
            "order history records the failed payment",
        )
        failed_notice = poll_notification(
            client, customer_headers, declined["id"], event_type="order.payment_failed"
        )
        expect(failed_notice["status"] == "sent", "failed-payment notification is sent")
        expect(
            "declined" in failed_notice["body_text"].lower(),
            "failed-payment email explains the decline",
        )
        print(f"  ..  order {declined['id']} -> notification {failed_notice['id']}")

        print("Idempotent timeout retry")
        timeout_response = client.post(
            "/api/orders",
            headers={**customer_headers, "X-Request-ID": f"smoke-{run_id}-timeout"},
            json={
                "items": [{"product_id": notes["id"], "quantity": 1}],
                "shipping": address,
                "payment_token": "tok_timeout",
            },
        )
        expect_status(timeout_response, 201, "place an order whose first payment response times out")
        slow = timeout_response.json()
        expect(slow["status"] == "PAID", "order succeeds after the client retries the same key")
        expect(slow["payment"]["status"] == "succeeded", "retried payment succeeded")
        slow_payments = client.get(
            "/api/payments", params={"order_id": slow["id"]}, headers=customer_headers
        ).json()
        expect(slow_payments["total"] == 1, "the timeout retry created only one payment")
        expect(
            slow_payments["items"][0]["id"] == slow["payment"]["payment_id"],
            "the order points at the single stored payment",
        )
        print(f"  ..  order {slow['id']} -> payment {slow['payment']['payment_id']}")

        print("Order administration")
        shipped = client.patch(
            f"/api/orders/{paid['id']}/status",
            headers=admin_headers,
            json={"status": "SHIPPED", "note": "Handed to the courier"},
        )
        expect_status(shipped, 200, "admin marks the paid order as shipped")
        expect(shipped.json()["events"][-1]["event_type"] == "order.shipped", "shipping event recorded")
        delivered = client.patch(
            f"/api/orders/{paid['id']}/status", headers=admin_headers, json={"status": "DELIVERED"}
        )
        expect_status(delivered, 200, "admin marks the order as delivered")
        expect(delivered.json()["status"] == "DELIVERED", "order is delivered")
        invalid = client.patch(
            f"/api/orders/{paid['id']}/status", headers=admin_headers, json={"status": "SHIPPED"}
        )
        expect_status(invalid, 409, "invalid status transition is rejected")
        expect_status(
            client.patch(
                f"/api/orders/{paid['id']}/status",
                headers=customer_headers,
                json={"status": "SHIPPED"},
            ),
            403,
            "customers cannot change order status",
        )

    print("\nSmoke test passed: auth, catalog CRUD/search, orders, payments, retry idempotency, notifications and order tracking.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default=os.getenv("KARVAN_BASE_URL", "http://localhost:8080"))
    parser.add_argument("--host", default=os.getenv("KARVAN_HOST", "karvan.local"))
    parser.add_argument("--admin-email", default=ADMIN_EMAIL)
    parser.add_argument("--admin-password", default=ADMIN_PASSWORD)
    parser.add_argument("--timeout", type=float, default=25.0)
    args = parser.parse_args()
    try:
        run(args)
    except SmokeFailure as exc:
        print(f"\nSmoke test failed: {exc}", file=sys.stderr)
        return 1
    except httpx.HTTPError as exc:
        print(f"\nSmoke test could not reach the service: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

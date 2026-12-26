import os
import time
import uuid

import httpx
import pytest

BASE_URL = os.getenv("KARVAN_BASE_URL", "http://localhost:8080")
HOST = os.getenv("KARVAN_HOST", "karvan.local")
ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "admin@karvan.store")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "KarvanAdmin!2026")


@pytest.fixture(scope="session")
def api():
    with httpx.Client(
        base_url=BASE_URL,
        headers={"Host": HOST, "Accept": "application/json"},
        timeout=httpx.Timeout(30.0),
        trust_env=False,
    ) as client:
        deadline = time.monotonic() + 60
        while True:
            try:
                if client.get("/health").status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            if time.monotonic() > deadline:
                raise RuntimeError(f"Karvan is not reachable at {BASE_URL}")
            time.sleep(1)
        yield client


@pytest.fixture(scope="session")
def admin_headers(api):
    response = api.post(
        "/api/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture()
def customer(api):
    suffix = uuid.uuid4().hex[:10]
    email = f"buyer-{suffix}@example.com"
    password = "Integration!Pass9"
    response = api.post(
        "/api/auth/register",
        json={"email": email, "password": password, "full_name": "Nima Shopper"},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    return {
        "email": email,
        "password": password,
        "id": body["user"]["id"],
        "tokens": body,
        "headers": {"Authorization": f"Bearer {body['access_token']}"},
    }


@pytest.fixture(scope="session")
def catalog(api):
    response = api.get("/api/products", params={"limit": 100})
    assert response.status_code == 200, response.text
    return {item["id"]: item for item in response.json()["items"]}


def address(full_name="Nima Shopper"):
    return {
        "full_name": full_name,
        "address_line": "14 Sarv Avenue",
        "city": "Tehran",
        "postal_code": "1234567890",
        "country": "IR",
    }

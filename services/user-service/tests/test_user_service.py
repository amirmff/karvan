import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from user_service.config import Settings
from user_service.main import create_app
from user_service.models import User

SECRET = "unit-test-secret-0123456789abcdef0123456789abcdef"
ADMIN_EMAIL = "admin@karvan.store"
ADMIN_PASSWORD = "KarvanAdmin!2026"


@pytest.fixture()
def app(tmp_path):
    settings = Settings(
        database_url=f"sqlite+pysqlite:///{tmp_path.as_posix()}/users.db",
        jwt_secret=SECRET,
        admin_email=ADMIN_EMAIL,
        admin_password=ADMIN_PASSWORD,
    )
    return create_app(settings)


@pytest.fixture()
def client(app):
    with TestClient(app) as test_client:
        yield test_client


def register(client, email="buyer@example.com", password="correct-horse-9", name="Maya Buyer"):
    return client.post(
        "/auth/register",
        json={"email": email, "password": password, "full_name": name},
    )


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_health_and_readiness(client):
    assert client.get("/health").json() == {
        "status": "ok",
        "service": "user-service",
        "version": "1.0.0",
    }
    assert client.get("/ready").status_code == 200


def test_register_returns_tokens_and_hashes_password(client, app):
    response = register(client)
    assert response.status_code == 201
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["user"]["email"] == "buyer@example.com"
    assert body["user"]["role"] == "customer"
    assert "password" not in str(body)

    with app.state.session_factory() as session:
        user = session.scalar(select(User).where(User.email == "buyer@example.com"))
        assert user is not None
        assert user.password_hash.startswith("$argon2id$")
        assert "correct-horse-9" not in user.password_hash


def test_register_normalises_email_and_rejects_duplicates(client):
    first = register(client, email="  Buyer@Example.COM ")
    assert first.status_code == 201
    assert first.json()["user"]["email"] == "buyer@example.com"

    duplicate = register(client, email="buyer@example.com")
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"] == "An account with this email already exists"


def test_register_validates_input(client):
    assert register(client, email="not-an-email").status_code == 422
    assert register(client, password="short").status_code == 422
    assert register(client, name="   ").status_code == 422
    extra = client.post(
        "/auth/register",
        json={
            "email": "x@example.com",
            "password": "a-long-password",
            "full_name": "X",
            "role": "admin",
        },
    )
    assert extra.status_code == 422


def test_login_and_bad_credentials(client):
    register(client)
    good = client.post(
        "/auth/login", json={"email": "buyer@example.com", "password": "correct-horse-9"}
    )
    assert good.status_code == 200
    assert good.json()["access_token"]

    bad = client.post("/auth/login", json={"email": "buyer@example.com", "password": "nope-nope"})
    assert bad.status_code == 401
    assert bad.json()["detail"] == "Incorrect email or password"

    unknown = client.post(
        "/auth/login", json={"email": "ghost@example.com", "password": "correct-horse-9"}
    )
    assert unknown.status_code == 401


def test_refresh_rotates_tokens_and_rejects_wrong_token_type(client):
    registered = register(client).json()
    refreshed = client.post("/auth/refresh", json={"refresh_token": registered["refresh_token"]})
    assert refreshed.status_code == 200
    assert refreshed.json()["access_token"] != registered["access_token"]

    wrong_use = client.post("/auth/refresh", json={"refresh_token": registered["access_token"]})
    assert wrong_use.status_code == 401

    refresh_as_access = client.get("/users/me", headers=bearer(registered["refresh_token"]))
    assert refresh_as_access.status_code == 401


def test_profile_read_update_and_field_restrictions(client):
    tokens = register(client).json()
    headers = bearer(tokens["access_token"])

    assert client.get("/users/me").status_code == 401
    profile = client.get("/users/me", headers=headers)
    assert profile.status_code == 200
    assert profile.json()["email"] == "buyer@example.com"

    updated = client.patch(
        "/users/me",
        headers=headers,
        json={
            "full_name": "Maya S. Buyer",
            "city": "Tehran",
            "country": "IR",
            "postal_code": "   ",
        },
    )
    assert updated.status_code == 200
    assert updated.json()["full_name"] == "Maya S. Buyer"
    assert updated.json()["postal_code"] is None

    empty = client.patch("/users/me", headers=headers, json={})
    assert empty.status_code == 422
    forbidden_field = client.patch("/users/me", headers=headers, json={"role": "admin"})
    assert forbidden_field.status_code == 422
    null_name = client.patch("/users/me", headers=headers, json={"full_name": None})
    assert null_name.status_code == 422
    assert client.get("/users/me", headers=headers).json()["role"] == "customer"


def test_password_change(client):
    tokens = register(client).json()
    headers = bearer(tokens["access_token"])

    wrong = client.post(
        "/users/me/password",
        headers=headers,
        json={"current_password": "wrong-password", "new_password": "another-good-pass-7"},
    )
    assert wrong.status_code == 400

    changed = client.post(
        "/users/me/password",
        headers=headers,
        json={"current_password": "correct-horse-9", "new_password": "another-good-pass-7"},
    )
    assert changed.status_code == 204
    assert client.post(
        "/auth/login", json={"email": "buyer@example.com", "password": "correct-horse-9"}
    ).status_code == 401
    assert client.post(
        "/auth/login", json={"email": "buyer@example.com", "password": "another-good-pass-7"}
    ).status_code == 200


def test_admin_is_seeded_and_user_listing_is_protected(client):
    customer = register(client).json()
    assert client.get("/users", headers=bearer(customer["access_token"])).status_code == 403
    assert client.get("/users").status_code == 401

    admin = client.post(
        "/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD}
    )
    assert admin.status_code == 200
    admin_token = admin.json()["access_token"]
    assert admin.json()["user"]["role"] == "admin"

    listing = client.get("/users?limit=10", headers=bearer(admin_token))
    assert listing.status_code == 200
    emails = {user["email"] for user in listing.json()["items"]}
    assert emails == {ADMIN_EMAIL, "buyer@example.com"}
    assert listing.json()["total"] == 2

    single = client.get(f"/users/{customer['user']['id']}", headers=bearer(admin_token))
    assert single.status_code == 200
    assert client.get("/users/usr_missing", headers=bearer(admin_token)).status_code == 404


def test_metrics_endpoint_exposes_http_metrics(client):
    register(client)
    client.get("/health")
    text = client.get("/metrics").text
    assert "karvan_http_requests_total" in text
    assert 'route="/auth/register"' in text
    assert 'service="user-service"' in text

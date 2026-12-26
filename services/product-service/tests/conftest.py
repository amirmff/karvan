import mongomock
import pytest
from fastapi.testclient import TestClient

from karvan_common.auth import make_token
from product_service.config import Settings
from product_service.main import create_app

TEST_SECRET = "karvan-product-service-test-secret-0123456789abcdef"
TEST_ISSUER = "karvan-user-service"


@pytest.fixture
def settings() -> Settings:
    return Settings(
        mongo_url="mongodb://mongomock",
        mongo_db="karvan_products_test",
        jwt_secret=TEST_SECRET,
        jwt_issuer=TEST_ISSUER,
        seed_catalog=True,
        log_level="WARNING",
        mongo_timeout_ms=500,
        startup_retry_seconds=0,
    )


@pytest.fixture
def mongo_client():
    return mongomock.MongoClient(tz_aware=True)


@pytest.fixture
def app(settings, mongo_client):
    return create_app(settings, mongo_client=mongo_client)


@pytest.fixture
def client(app):
    with TestClient(app) as test_client:
        yield test_client


def _make_headers(
    role: str = "admin",
    *,
    secret: str = TEST_SECRET,
    issuer: str = TEST_ISSUER,
    token_type: str = "access",
    ttl_seconds: int = 600,
) -> dict[str, str]:
    token = make_token(
        f"usr_{role}",
        f"{role}@karvan.test",
        role,
        secret=secret,
        issuer=issuer,
        token_type=token_type,
        ttl_seconds=ttl_seconds,
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def make_headers():
    return _make_headers


@pytest.fixture
def admin_headers() -> dict[str, str]:
    return _make_headers("admin")


@pytest.fixture
def customer_headers() -> dict[str, str]:
    return _make_headers("customer")


@pytest.fixture
def empty_app(settings):
    unseeded = settings.model_copy(update={"seed_catalog": False})
    return create_app(unseeded, mongo_client=mongomock.MongoClient(tz_aware=True))


@pytest.fixture
def empty_client(empty_app):
    with TestClient(empty_app) as test_client:
        yield test_client

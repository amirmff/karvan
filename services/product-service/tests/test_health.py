import mongomock
import pymongo.errors
from fastapi.testclient import TestClient

from product_service.main import create_app


class _UnavailableCollection:
    def _fail(self, *args, **kwargs):
        raise pymongo.errors.ServerSelectionTimeoutError("connection refused")

    create_index = _fail
    find_one = _fail
    find = _fail
    aggregate = _fail
    count_documents = _fail


class _UnavailableDatabase:
    def command(self, name):
        raise pymongo.errors.ServerSelectionTimeoutError("connection refused")

    def __getitem__(self, name):
        return _UnavailableCollection()


class _UnavailableClient:
    def __getitem__(self, name):
        return _UnavailableDatabase()


class _Gated:
    def __init__(self, client, inner):
        self._client = client
        self._inner = inner

    def _check(self):
        if not self._client.available:
            raise pymongo.errors.ServerSelectionTimeoutError("connection refused")

    def __getattr__(self, name):
        self._check()
        return getattr(self._inner, name)


class _GatedCollection(_Gated):
    pass


class _GatedDatabase(_Gated):
    def __getitem__(self, name):
        return _GatedCollection(self._client, self._inner[name])


class _RecoveringClient:
    def __init__(self, inner):
        self._inner = inner
        self.available = False

    def __getitem__(self, name):
        return _GatedDatabase(self, self._inner[name])


def test_health_returns_service_identity(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "product-service",
        "version": "1.0.0",
    }


def test_ready_reports_ready_when_mongo_responds(client):
    response = client.get("/ready")
    assert response.status_code == 200
    assert response.json()["status"] == "ready"


def test_ready_returns_503_when_mongo_ping_fails(client, app, monkeypatch):
    monkeypatch.setattr(app.state.repository, "ping", lambda: False)
    response = client.get("/ready")
    assert response.status_code == 503
    assert response.json()["status"] == "not_ready"


def test_metrics_exposes_http_and_catalog_metrics(client):
    response = client.get("/metrics")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    assert "karvan_http_requests_total" in response.text
    assert "karvan_service_info" in response.text
    assert "karvan_catalog_products 16.0" in response.text


def test_mongo_errors_become_503_json(client, app, admin_headers, monkeypatch):
    def fail(*args, **kwargs):
        raise pymongo.errors.ServerSelectionTimeoutError("no server available")

    monkeypatch.setattr(app.state.repository, "list_products", fail)
    listed = client.get("/products")
    assert listed.status_code == 503
    assert listed.json() == {"detail": "Product catalog is temporarily unavailable"}

    monkeypatch.setattr(app.state.repository, "category_counts", fail)
    categories = client.get("/categories")
    assert categories.status_code == 503
    assert categories.json() == {"detail": "Product catalog is temporarily unavailable"}

    monkeypatch.setattr(app.state.repository, "create_product", fail)
    created = client.post(
        "/products",
        json={
            "sku": "KAR-TEST-01",
            "name": "Test Desk Tray",
            "category": "Desk",
            "price_cents": 1200,
            "stock": 5,
        },
        headers=admin_headers,
    )
    assert created.status_code == 503
    assert created.json() == {"detail": "Product catalog is temporarily unavailable"}


def test_startup_survives_unavailable_mongo_and_degrades_cleanly(settings):
    failing_settings = settings.model_copy(
        update={"startup_retry_seconds": 0, "mongo_timeout_ms": 100}
    )
    app = create_app(failing_settings, mongo_client=_UnavailableClient())

    with TestClient(app) as client:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"
        assert client.get("/ready").status_code == 503
        products = client.get("/products")
        assert products.status_code == 503
        assert products.json() == {"detail": "Product catalog is temporarily unavailable"}
        categories = client.get("/categories")
        assert categories.status_code == 503


def test_routes_bootstrap_without_running_lifespan(settings):
    lazy_settings = settings.model_copy(update={"mongo_db": "karvan_products_lazy"})
    app = create_app(lazy_settings, mongo_client=mongomock.MongoClient(tz_aware=True))
    client = TestClient(app)
    try:
        assert client.get("/health").status_code == 200
        listed = client.get("/products")
        assert listed.status_code == 200
        assert listed.json()["total"] == 16
        assert client.get("/ready").status_code == 200
    finally:
        client.close()


def test_catalog_bootstraps_after_mongo_recovers(settings, mongo_client):
    flaky_client = _RecoveringClient(mongo_client)
    app = create_app(settings, mongo_client=flaky_client)

    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/ready").status_code == 503
        assert client.get("/products").status_code == 503

        flaky_client.available = True

        # Any route retries the bootstrap once MongoDB is reachable again.
        listed = client.get("/products", params={"limit": 100})
        assert listed.status_code == 200
        assert listed.json()["total"] == 16
        assert client.get("/ready").status_code == 200

        indexes = mongo_client[settings.mongo_db]["products"].index_information()
        assert indexes["uniq_sku"]["unique"] is True
        assert indexes["uniq_slug"]["unique"] is True

import logging
import time

from fastapi import FastAPI, Request
from pymongo import MongoClient
from pymongo.errors import PyMongoError

from .config import Settings
from .metrics import CATALOG_SIZE
from .repository import ProductRepository
from .seed import SEED_PRODUCTS

log = logging.getLogger("product_service")


def initialize_catalog(
    repository: ProductRepository,
    *,
    seed_catalog: bool,
    retry_seconds: float,
) -> bool:
    deadline = time.monotonic() + max(retry_seconds, 0.0)
    attempt = 0
    while True:
        attempt += 1
        try:
            if repository.ping():
                repository.ensure_indexes()
                if seed_catalog:
                    inserted = repository.seed_if_empty(SEED_PRODUCTS)
                    if inserted:
                        log.info("Seeded product catalog with %d products", inserted)
                CATALOG_SIZE.set(repository.count())
                log.info("Product catalog is ready")
                return True
            problem = "ping failed"
        except PyMongoError as exc:
            problem = str(exc) or type(exc).__name__
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            log.warning(
                "MongoDB unavailable after %d attempt(s); continuing without catalog bootstrap: %s",
                attempt,
                problem,
            )
            return False
        delay = min(0.5 * (2 ** (attempt - 1)), 3.0, remaining)
        log.info("MongoDB not ready (attempt %d): %s; retrying in %.1fs", attempt, problem, delay)
        time.sleep(delay)


def _create_repository(app: FastAPI) -> ProductRepository:
    settings: Settings = app.state.settings
    if app.state.mongo_client is None:
        app.state.mongo_client = MongoClient(
            settings.mongo_url,
            serverSelectionTimeoutMS=settings.mongo_timeout_ms,
            tz_aware=True,
        )
        app.state.owns_client = True
    repository = ProductRepository(app.state.mongo_client[settings.mongo_db])
    app.state.repository = repository
    app.state.catalog_initialized = initialize_catalog(
        repository,
        seed_catalog=settings.seed_catalog,
        retry_seconds=settings.startup_retry_seconds,
    )
    return repository


def ensure_runtime(app: FastAPI) -> ProductRepository:
    with app.state.init_lock:
        if app.state.repository is None:
            return _create_repository(app)
        return app.state.repository


def get_repository(request: Request) -> ProductRepository:
    # Normally lifespan has already built the repository. The lazy branch keeps
    # TestClient and other callers that skip lifespan working with the same setup.
    app = request.app
    repository = app.state.repository
    if repository is None:
        return ensure_runtime(app)
    if not app.state.catalog_initialized:
        # A previous bootstrap attempt failed (for example MongoDB was still
        # starting). Retry once here so any request can bring the catalog back.
        retry_catalog_bootstrap(app, repository)
    return repository


def retry_catalog_bootstrap(app: FastAPI, repository: ProductRepository) -> bool:
    with app.state.init_lock:
        if app.state.catalog_initialized:
            return True
        app.state.catalog_initialized = initialize_catalog(
            repository,
            seed_catalog=app.state.settings.seed_catalog,
            retry_seconds=0.0,
        )
        return app.state.catalog_initialized

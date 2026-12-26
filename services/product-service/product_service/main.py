import logging
import threading
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, Request
from pymongo.errors import PyMongoError
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

from karvan_common.auth import build_auth_dependencies
from karvan_common.logging_setup import setup_logging
from karvan_common.observability import install_observability

from .api import create_router
from .config import Settings
from .repository import ProductRepository
from .runtime import ensure_runtime, get_repository

SERVICE_NAME = "product-service"
SERVICE_VERSION = "1.0.0"

log = logging.getLogger("product_service")

_NOT_READY = {
    "status": "not_ready",
    "detail": "Product catalog is temporarily unavailable",
}


@asynccontextmanager
async def lifespan(app: FastAPI):
    await run_in_threadpool(ensure_runtime, app)
    try:
        yield
    finally:
        state = app.state
        if state.owns_client and state.mongo_client is not None:
            state.mongo_client.close()
            state.mongo_client = None
            state.owns_client = False
        state.repository = None
        state.catalog_initialized = False


def create_app(settings: Settings | None = None, mongo_client: Any | None = None) -> FastAPI:
    settings = settings or Settings()
    setup_logging(SERVICE_NAME)
    logging.getLogger().setLevel(settings.log_level.upper())

    app = FastAPI(
        title="Karvan Product Service",
        version=SERVICE_VERSION,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.mongo_client = mongo_client
    app.state.owns_client = False
    app.state.repository = None
    app.state.catalog_initialized = False
    app.state.init_lock = threading.Lock()

    _, require_admin = build_auth_dependencies(
        secret=settings.jwt_secret,
        issuer=settings.jwt_issuer,
    )
    app.include_router(create_router(require_admin))

    @app.exception_handler(PyMongoError)
    async def _mongo_unavailable(request: Request, exc: PyMongoError) -> JSONResponse:
        log.error("MongoDB error on %s %s: %s", request.method, request.url.path, exc)
        return JSONResponse(
            status_code=503,
            content={"detail": "Product catalog is temporarily unavailable"},
        )

    @app.get("/health", tags=["health"])
    def health() -> dict[str, str]:
        return {"status": "ok", "service": SERVICE_NAME, "version": SERVICE_VERSION}

    @app.get("/ready", response_model=None, tags=["health"])
    def ready(request: Request, repository: ProductRepository = Depends(get_repository)):
        # The dependency has already retried catalog bootstrap when needed.
        if not request.app.state.catalog_initialized or not repository.ping():
            return JSONResponse(status_code=503, content=_NOT_READY)
        return {"status": "ready", "service": SERVICE_NAME}

    install_observability(app, SERVICE_NAME, SERVICE_VERSION)
    return app


app = create_app()

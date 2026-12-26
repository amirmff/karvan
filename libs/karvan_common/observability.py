import logging
import time
import uuid
from contextvars import ContextVar

from fastapi import FastAPI, Request
from fastapi.responses import Response as FastAPIResponse
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, Info, generate_latest
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

log = logging.getLogger("karvan.http")

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")

REQUESTS = Counter(
    "karvan_http_requests_total",
    "HTTP requests handled by a Karvan service",
    ["service", "method", "route", "status"],
)
LATENCY = Histogram(
    "karvan_http_request_duration_seconds",
    "HTTP request duration in seconds",
    ["service", "method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.2, 0.35, 0.5, 0.75, 1.0, 1.5, 2.5, 5.0),
)
SERVICE_INFO = Info("karvan_service", "Karvan service build information")

QUIET_PATHS = {"/metrics", "/health", "/ready"}


def get_request_id() -> str:
    return request_id_var.get()


class ObservabilityMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, service: str):
        super().__init__(app)
        self.service = service

    async def dispatch(self, request: Request, call_next):
        supplied = request.headers.get("x-request-id", "").strip()
        request_id = supplied[:64] if supplied else uuid.uuid4().hex[:16]
        request.state.request_id = request_id
        token = request_id_var.set(request_id)
        started = time.perf_counter()
        status_code = 500
        try:
            response: Response = await call_next(request)
            status_code = response.status_code
            response.headers["X-Request-ID"] = request_id
            return response
        finally:
            elapsed = time.perf_counter() - started
            route = request.scope.get("route")
            route_path = getattr(route, "path", None) or "unmatched"
            skip = request.url.path in QUIET_PATHS
            if not skip:
                REQUESTS.labels(self.service, request.method, route_path, str(status_code)).inc()
                LATENCY.labels(self.service, request.method, route_path).observe(elapsed)
                level = logging.WARNING if status_code >= 500 else logging.INFO
                log.log(
                    level,
                    "request method=%s path=%s status=%d duration_ms=%.1f request_id=%s",
                    request.method,
                    request.url.path,
                    status_code,
                    elapsed * 1000,
                    request_id,
                )
            request_id_var.reset(token)


def install_observability(app: FastAPI, service: str, version: str) -> None:
    SERVICE_INFO.info({"service": service, "version": version})
    app.add_middleware(ObservabilityMiddleware, service=service)

    def metrics() -> FastAPIResponse:
        return FastAPIResponse(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)

    app.add_api_route("/metrics", metrics, methods=["GET"], include_in_schema=False)

from __future__ import annotations

import logging
import time
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse
from sqlalchemy import Engine, func, select, text
from sqlalchemy.orm import Session, sessionmaker

from karvan_common.auth import Principal, build_auth_dependencies
from karvan_common.logging_setup import setup_logging
from karvan_common.observability import install_observability
from notification_service.config import Settings
from notification_service.consumer import NotificationConsumer
from notification_service.db import Base, database_is_up, make_engine, make_session_factory
from notification_service.email_sender import SmtpEmailSender
from notification_service.metrics import CONSUMER_UP
from notification_service.models import Notification
from notification_service.schemas import NotificationListOut, NotificationOut
from notification_service.service import NotificationService

log = logging.getLogger("notification_service")

SERVICE_NAME = "notification-service"
SERVICE_VERSION = "1.0.0"


def create_app(
    settings: Settings | None = None,
    *,
    engine: Engine | None = None,
    session_factory: sessionmaker | None = None,
    processor: NotificationService | None = None,
    consumer: NotificationConsumer | None = None,
) -> FastAPI:
    settings = settings or Settings()
    setup_logging(SERVICE_NAME)
    logging.getLogger().setLevel(settings.log_level.upper())
    # pika prints a traceback for every refused reconnect; the consumer logs its own warning.
    logging.getLogger("pika").setLevel(logging.CRITICAL)

    created_engine = engine is None and session_factory is None
    if session_factory is None:
        db_engine = engine or make_engine(settings.database_url)
        session_factory = make_session_factory(db_engine)
    else:
        db_engine = engine
        if db_engine is None:
            candidate = getattr(session_factory, "kw", {}).get("bind")
            db_engine = candidate if isinstance(candidate, Engine) else None

    if processor is None:
        sender = SmtpEmailSender(
            host=settings.smtp_host,
            port=settings.smtp_port,
            username=settings.smtp_username,
            password=settings.smtp_password,
            starttls=settings.smtp_starttls,
            from_address=settings.smtp_from,
            timeout=settings.smtp_timeout_seconds,
        )
        processor = NotificationService(
            session_factory,
            sender,
            from_address=settings.smtp_from,
            max_attempts=settings.smtp_max_attempts,
            retry_base_seconds=settings.smtp_retry_base_seconds,
        )

    if consumer is None and settings.rabbitmq_enabled:
        consumer = NotificationConsumer(
            processor,
            rabbitmq_url=settings.rabbitmq_url,
            reconnect_seconds=settings.rabbitmq_reconnect_seconds,
            requeue_delay_seconds=settings.rabbitmq_requeue_delay_seconds,
        )
    if not settings.rabbitmq_enabled:
        # No broker is expected in this mode, so the consumer gauge should not stay red.
        CONSUMER_UP.set(1)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if db_engine is not None:
            last_error: Exception | None = None
            for attempt in range(15):
                try:
                    Base.metadata.create_all(db_engine)
                    last_error = None
                    break
                except Exception as exc:
                    last_error = exc
                    log.warning("database not ready (attempt %d): %s", attempt + 1, exc)
                    time.sleep(1.0)
            if last_error is not None:
                raise last_error
        if settings.rabbitmq_enabled and consumer is not None:
            consumer.start()
        try:
            yield
        finally:
            if consumer is not None:
                consumer.stop()
            if created_engine:
                db_engine.dispose()

    app = FastAPI(
        title="Karvan Notification Service",
        description="Order confirmation and payment failure emails for Karvan.",
        version=SERVICE_VERSION,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.engine = db_engine
    app.state.session_factory = session_factory
    app.state.processor = processor
    app.state.consumer = consumer
    install_observability(app, SERVICE_NAME, SERVICE_VERSION)

    get_current_user, _require_admin = build_auth_dependencies(
        secret=settings.jwt_secret,
        issuer=settings.jwt_issuer,
    )

    def get_session():
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    @app.get("/health", tags=["operations"])
    def health():
        return {"status": "ok", "service": SERVICE_NAME, "version": SERVICE_VERSION}

    def session_database_is_up() -> bool:
        try:
            with session_factory() as session:
                session.execute(text("SELECT 1"))
            return True
        except Exception:
            return False

    @app.get("/ready", tags=["operations"])
    def ready():
        db_ok = database_is_up(db_engine) if db_engine is not None else session_database_is_up()
        rabbit_enabled = settings.rabbitmq_enabled
        consumer_connected = bool(consumer is not None and consumer.is_connected)
        if rabbit_enabled:
            rabbit_state = "connected" if consumer_connected else "disconnected"
        else:
            rabbit_state = "disabled"
        if not db_ok or (rabbit_enabled and not consumer_connected):
            return JSONResponse(
                status_code=503,
                content={
                    "status": "not_ready",
                    "service": SERVICE_NAME,
                    "database": "ok" if db_ok else "unavailable",
                    "rabbitmq": rabbit_state,
                },
            )
        return {
            "status": "ready",
            "service": SERVICE_NAME,
            "database": "ok",
            "rabbitmq": rabbit_state,
        }

    @app.get("/notifications", response_model=NotificationListOut, tags=["notifications"])
    def list_notifications(
        user: Principal = Depends(get_current_user),
        order_id: str | None = Query(default=None),
        status: Literal["pending", "sent", "failed"] | None = Query(default=None),
        page: int = Query(default=1, ge=1),
        limit: int = Query(default=20, ge=1, le=100),
        session: Session = Depends(get_session),
    ):
        conditions = []
        if user.role != "admin":
            conditions.append(Notification.user_id == user.id)
        if order_id is not None:
            conditions.append(Notification.order_id == order_id)
        if status is not None:
            conditions.append(Notification.status == status)

        total = (
            session.scalar(select(func.count()).select_from(Notification).where(*conditions)) or 0
        )
        rows = session.scalars(
            select(Notification)
            .where(*conditions)
            .order_by(Notification.created_at.desc(), Notification.id.desc())
            .offset((page - 1) * limit)
            .limit(limit)
        ).all()
        pages = (total + limit - 1) // limit if total else 0
        return NotificationListOut(
            items=[NotificationOut.model_validate(row) for row in rows],
            page=page,
            limit=limit,
            total=total,
            pages=pages,
        )

    @app.get(
        "/notifications/{notification_id}",
        response_model=NotificationOut,
        tags=["notifications"],
    )
    def get_notification(
        notification_id: str,
        user: Principal = Depends(get_current_user),
        session: Session = Depends(get_session),
    ):
        row = session.get(Notification, notification_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Notification not found")
        if user.role != "admin" and row.user_id != user.id:
            raise HTTPException(
                status_code=403, detail="You do not have access to this notification"
            )
        return NotificationOut.model_validate(row)

    return app


app = create_app()

from __future__ import annotations

import logging
import time
from collections.abc import Iterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response, status
from sqlalchemy import Engine, func, literal_column, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from karvan_common.auth import Principal, build_auth_dependencies
from karvan_common.ids import new_id
from karvan_common.logging_setup import setup_logging
from karvan_common.observability import install_observability
from karvan_common.timeutil import utcnow
from payment_service.config import Settings
from payment_service.db import Base, database_is_up, make_engine, make_session_factory
from payment_service.metrics import (
    karvan_payment_amount_cents_total,
    karvan_payments_processed_total,
)
from payment_service.models import Payment
from payment_service.schemas import (
    PaymentCreate,
    PaymentListOut,
    PaymentOut,
    PaymentStatus,
)

SERVICE_NAME = "payment-service"
SERVICE_VERSION = "1.0.0"

log = logging.getLogger("payment_service")


@dataclass(frozen=True)
class _Outcome:
    status: str
    failure_code: str | None = None
    failure_message: str | None = None


_OUTCOMES: dict[str, _Outcome] = {
    "tok_success": _Outcome(status="succeeded"),
    "tok_declined": _Outcome(
        status="failed",
        failure_code="card_declined",
        failure_message="The card was declined.",
    ),
    "tok_insufficient_funds": _Outcome(
        status="failed",
        failure_code="insufficient_funds",
        failure_message="The card has insufficient funds.",
    ),
    "tok_timeout": _Outcome(status="succeeded"),
}


def get_db(request: Request) -> Iterator[Session]:
    session = request.app.state.session_factory()
    try:
        yield session
    finally:
        session.close()


# Alias for tests that override the per-request session dependency.
get_session = get_db


def _find_by_key(session: Session, idempotency_key: str) -> Payment | None:
    return session.scalar(select(Payment).where(Payment.idempotency_key == idempotency_key))


def _same_request(payment: Payment, payload: PaymentCreate, user: Principal) -> bool:
    return (
        payment.order_id == payload.order_id
        and payment.amount_cents == payload.amount_cents
        and payment.currency == payload.currency
        and payment.user_id == user.id
    )


def _replay(payment: Payment, payload: PaymentCreate, user: Principal) -> PaymentOut:
    if not _same_request(payment, payload, user):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Idempotency-Key was already used for a different payment request",
        )
    return PaymentOut.model_validate(payment)


def _build_payment(
    payload: PaymentCreate,
    user: Principal,
    idempotency_key: str,
    now: datetime,
) -> Payment:
    outcome = _OUTCOMES[payload.payment_token]
    return Payment(
        id=new_id("pay"),
        idempotency_key=idempotency_key,
        order_id=payload.order_id,
        user_id=user.id,
        amount_cents=payload.amount_cents,
        currency=payload.currency,
        status=outcome.status,
        failure_code=outcome.failure_code,
        failure_message=outcome.failure_message,
        provider_reference=new_id("sim") if outcome.status == "succeeded" else None,
        created_at=now,
        updated_at=now,
    )


def _record_processed(payment: Payment) -> None:
    karvan_payments_processed_total.labels(
        status=payment.status,
        failure_code=payment.failure_code or "none",
    ).inc()
    karvan_payment_amount_cents_total.labels(status=payment.status).inc(payment.amount_cents)


def create_app(settings: Settings | None = None, engine: Engine | None = None) -> FastAPI:
    settings = settings or Settings()
    setup_logging(SERVICE_NAME)
    db_engine = engine or make_engine(settings.database_url)
    session_factory: sessionmaker = make_session_factory(db_engine)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        last_error: Exception | None = None
        for attempt in range(1, 16):
            try:
                Base.metadata.create_all(db_engine)
                last_error = None
                break
            except Exception as exc:
                last_error = exc
                log.warning("database not ready (attempt %d): %s", attempt, exc)
                if attempt < 15:
                    time.sleep(1.0)
        if last_error is not None:
            raise last_error
        yield
        db_engine.dispose()

    app = FastAPI(
        title="Karvan Payment Service",
        description="Simulated payment processing and payment history for Karvan orders.",
        version=SERVICE_VERSION,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.engine = db_engine
    app.state.session_factory = session_factory

    install_observability(app, SERVICE_NAME, SERVICE_VERSION)
    get_current_user, _require_admin = build_auth_dependencies(
        secret=settings.jwt_secret,
        issuer=settings.jwt_issuer,
    )

    @app.get("/health", tags=["operations"])
    def health():
        return {"status": "ok", "service": SERVICE_NAME, "version": SERVICE_VERSION}

    @app.get("/ready", tags=["operations"])
    def ready():
        if not database_is_up(db_engine):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Payment database is unavailable",
            )
        return {"status": "ready", "service": SERVICE_NAME}

    @app.post(
        "/payments",
        response_model=PaymentOut,
        status_code=status.HTTP_201_CREATED,
        tags=["payments"],
        responses={
            200: {
                "model": PaymentOut,
                "description": "The existing payment for a replayed Idempotency-Key",
            },
            409: {"description": "The Idempotency-Key belongs to a different payment request"},
            503: {"description": "The simulated payment processor is temporarily unavailable"},
        },
    )
    def create_payment(
        payload: PaymentCreate,
        response: Response,
        idempotency_key: Annotated[
            str,
            Header(alias="Idempotency-Key", min_length=1, max_length=128),
        ],
        user: Principal = Depends(get_current_user),
        session: Session = Depends(get_session),
    ):
        if not idempotency_key.strip():
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Idempotency-Key must not be blank",
            )

        existing = _find_by_key(session, idempotency_key)
        if existing is not None:
            response.status_code = status.HTTP_200_OK
            return _replay(existing, payload, user)

        if payload.payment_token == "tok_error":
            log.warning("payment processor unavailable order_id=%s", payload.order_id)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Payment processor is temporarily unavailable",
                headers={"Retry-After": "1"},
            )

        now = utcnow()
        payment = _build_payment(payload, user, idempotency_key, now)
        session.add(payment)
        try:
            session.commit()
        except IntegrityError:
            # A concurrent request with the same key won the insert race. Re-read the
            # stored payment and apply the same replay-or-conflict rules as a normal lookup.
            session.rollback()
            existing = _find_by_key(session, idempotency_key)
            if existing is None:
                raise
            response.status_code = status.HTTP_200_OK
            return _replay(existing, payload, user)

        _record_processed(payment)
        log.info(
            "payment stored id=%s order_id=%s status=%s",
            payment.id,
            payment.order_id,
            payment.status,
        )
        if payment.status == "failed":
            log.warning(
                "payment declined id=%s order_id=%s failure_code=%s",
                payment.id,
                payment.order_id,
                payment.failure_code,
            )

        if payload.payment_token == "tok_timeout":
            # The gateway has charged the card and the payment is already committed; only
            # the response is late, so a retry with the same key can still find the payment.
            time.sleep(settings.payment_timeout_delay_seconds)

        return PaymentOut.model_validate(payment)

    @app.get("/payments", response_model=PaymentListOut, tags=["payments"])
    def list_payments(
        user: Principal = Depends(get_current_user),
        session: Session = Depends(get_session),
        order_id: str | None = Query(default=None),
        status: PaymentStatus | None = Query(default=None),
        page: int = Query(default=1, ge=1),
        limit: int = Query(default=20, ge=1, le=100),
    ):
        filters = []
        if user.role != "admin":
            filters.append(Payment.user_id == user.id)
        if order_id is not None:
            filters.append(Payment.order_id == order_id)
        if status is not None:
            filters.append(Payment.status == status)

        total = session.scalar(select(func.count()).select_from(Payment).where(*filters)) or 0
        ordering = [Payment.created_at.desc()]
        if session.get_bind().dialect.name == "sqlite":
            # SQLite timestamps can land in the same clock tick; rowid preserves which
            # of the tied payments was inserted last.
            ordering.append(literal_column("payments.rowid").desc())
        else:
            ordering.append(Payment.id.desc())
        payments = session.scalars(
            select(Payment)
            .where(*filters)
            .order_by(*ordering)
            .offset((page - 1) * limit)
            .limit(limit)
        ).all()
        pages = (total + limit - 1) // limit if total else 0
        return PaymentListOut(
            items=[PaymentOut.model_validate(payment) for payment in payments],
            page=page,
            limit=limit,
            total=total,
            pages=pages,
        )

    @app.get(
        "/payments/{payment_id}",
        response_model=PaymentOut,
        tags=["payments"],
        responses={
            403: {"description": "The payment belongs to another customer"},
            404: {"description": "Payment not found"},
        },
    )
    def get_payment(
        payment_id: str,
        user: Principal = Depends(get_current_user),
        session: Session = Depends(get_session),
    ):
        payment = session.get(Payment, payment_id)
        if payment is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payment not found")
        if payment.user_id != user.id and user.role != "admin":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have access to this payment",
            )
        return PaymentOut.model_validate(payment)

    return app


app = create_app()

from __future__ import annotations

import logging
import time
from contextlib import asynccontextmanager
from fastapi import Depends, FastAPI, HTTPException, Query, Request, status
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session, selectinload, sessionmaker

from karvan_common.auth import Principal, build_auth_dependencies
from karvan_common.ids import new_id
from karvan_common.logging_setup import setup_logging
from karvan_common.observability import get_request_id, install_observability
from karvan_common.resilience import CircuitBreaker, RetryPolicy
from karvan_common.timeutil import utcnow
from order_service.config import Settings
from order_service.db import Base, database_is_up, make_engine, make_session_factory
from order_service.metrics import (
    ORDER_PAYMENT_FAILURES,
    ORDERS_CREATED,
    set_circuit_state,
)
from order_service.models import Order, OrderEvent, OrderItem
from order_service.outbox import OutboxPublisher, build_outbox_event
from order_service.schemas import (
    OrderCreate,
    OrderEventOut,
    OrderItemOut,
    OrderListResponse,
    OrderOut,
    OrderStatus,
    OrderStatusUpdate,
    PaymentInfo,
    ShippingAddress,
)
from order_service.upstream import (
    CatalogUnavailable,
    PaymentGatewayClient,
    PaymentOutcome,
    ProductCatalogClient,
    ProductNotFound,
)

log = logging.getLogger("order_service")

ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "PAYMENT_FAILED": {"CANCELLED"},
    "PAID": {"SHIPPED"},
    "SHIPPED": {"DELIVERED"},
}
STATUS_EVENTS = {
    "SHIPPED": ("order.shipped", "Order marked as shipped"),
    "DELIVERED": ("order.delivered", "Order marked as delivered"),
    "CANCELLED": ("order.cancelled", "Order cancelled"),
}
def _load_order(session: Session, order_id: str) -> Order | None:
    return session.scalar(
        select(Order)
        .options(selectinload(Order.items), selectinload(Order.events))
        .where(Order.id == order_id)
    )


def _to_order_out(order: Order) -> OrderOut:
    return OrderOut(
        id=order.id,
        user_id=order.user_id,
        customer_email=order.user_email,
        status=order.status,
        subtotal_cents=order.subtotal_cents,
        shipping_cents=order.shipping_cents,
        total_cents=order.total_cents,
        currency=order.currency,
        items=[
            OrderItemOut(
                product_id=item.product_id,
                sku=item.sku,
                name=item.name,
                unit_price_cents=item.unit_price_cents,
                quantity=item.quantity,
                line_total_cents=item.line_total_cents,
            )
            for item in order.items
        ],
        shipping=ShippingAddress(
            full_name=order.shipping_name,
            address_line=order.shipping_address_line,
            city=order.shipping_city,
            postal_code=order.shipping_postal_code,
            country=order.shipping_country,
        ),
        payment=PaymentInfo(
            payment_id=order.payment_id,
            status=order.payment_status,
            failure_code=order.failure_code,
            failure_message=order.failure_message,
        ),
        events=[
            OrderEventOut(
                event_type=event.event_type,
                note=event.note,
                created_at=event.created_at,
            )
            for event in order.events
        ],
        created_at=order.created_at,
        updated_at=order.updated_at,
    )


def create_app(
    settings: Settings | None = None,
    engine: Engine | None = None,
    catalog_client=None,
    payment_gateway=None,
    outbox_publisher=None,
) -> FastAPI:
    settings = settings or Settings()
    setup_logging("order-service")
    db_engine = engine or make_engine(settings.database_url)
    session_factory: sessionmaker = make_session_factory(db_engine)

    if catalog_client is None:
        catalog_breaker = CircuitBreaker(
            "product",
            failure_threshold=settings.circuit_failure_threshold,
            recovery_timeout=settings.circuit_recovery_seconds,
            on_state_change=lambda state: set_circuit_state("product", state),
        )
        catalog_client = ProductCatalogClient(
            settings.product_service_url,
            timeout=settings.upstream_timeout_seconds,
            retry_policy=RetryPolicy(
                attempts=settings.product_max_attempts,
                base_delay=settings.payment_backoff_base_seconds,
                max_delay=1.0,
            ),
            breaker=catalog_breaker,
        )
    if payment_gateway is None:
        payment_breaker = CircuitBreaker(
            "payment",
            failure_threshold=settings.circuit_failure_threshold,
            recovery_timeout=settings.circuit_recovery_seconds,
            on_state_change=lambda state: set_circuit_state("payment", state),
        )
        payment_gateway = PaymentGatewayClient(
            settings.payment_service_url,
            timeout=settings.upstream_timeout_seconds,
            retry_policy=RetryPolicy(
                attempts=settings.payment_max_attempts,
                base_delay=settings.payment_backoff_base_seconds,
                max_delay=2.0,
                retry_statuses=(502, 503, 504),
            ),
            breaker=payment_breaker,
        )

    publisher = outbox_publisher
    if publisher is None and settings.outbox_publisher_enabled:
        publisher = OutboxPublisher(
            session_factory,
            settings.rabbitmq_url,
            poll_interval=settings.outbox_poll_interval_seconds,
        )

    set_circuit_state("product", "closed")
    set_circuit_state("payment", "closed")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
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
        if settings.outbox_publisher_enabled and publisher is not None:
            publisher.start()
        try:
            yield
        finally:
            if publisher is not None:
                publisher.stop()
            for client in (catalog_client, payment_gateway):
                close = getattr(client, "close", None)
                if callable(close):
                    close()
            db_engine.dispose()

    app = FastAPI(
        title="Karvan Order Service",
        description="Checkout, order tracking and payment orchestration for Karvan.",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.session_factory = session_factory
    app.state.catalog_client = catalog_client
    app.state.payment_gateway = payment_gateway
    app.state.outbox_publisher = publisher
    install_observability(app, "order-service", "1.0.0")

    get_current_user, require_admin = build_auth_dependencies(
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
        return {"status": "ok", "service": "order-service", "version": "1.0.0"}

    @app.get("/ready", tags=["operations"])
    def ready():
        if not database_is_up(db_engine):
            raise HTTPException(status_code=503, detail="Order database is unavailable")
        return {"status": "ready", "service": "order-service"}

    @app.post(
        "/orders",
        response_model=OrderOut,
        status_code=status.HTTP_201_CREATED,
        tags=["orders"],
    )
    def create_order(
        payload: OrderCreate,
        request: Request,
        user: Principal = Depends(get_current_user),
        session: Session = Depends(get_session),
    ):
        request_id = get_request_id()
        lines: list[tuple] = []
        for line in payload.items:
            try:
                product = catalog_client.fetch_product(line.product_id, request_id=request_id)
            except ProductNotFound as exc:
                raise HTTPException(
                    status_code=422,
                    detail=f"Product {line.product_id} was not found",
                ) from exc
            except CatalogUnavailable as exc:
                raise HTTPException(
                    status_code=503,
                    detail="The product catalog is temporarily unavailable. Please try again shortly.",
                ) from exc

            name = str(product.get("name") or line.product_id)
            stock = int(product.get("stock") or 0)
            if line.quantity > stock:
                if stock <= 0:
                    detail = f"{name} is out of stock"
                else:
                    detail = f"Only {stock} of {name} left in stock"
                raise HTTPException(status_code=409, detail=detail)
            currency = str(product.get("currency") or "USD")
            if currency != "USD":
                raise HTTPException(status_code=422, detail="Orders are only supported in USD")
            lines.append((line, product))

        subtotal = sum(int(product["price_cents"]) * line.quantity for line, product in lines)
        shipping = (
            0
            if subtotal >= settings.free_shipping_threshold_cents
            else settings.shipping_flat_cents
        )
        total = subtotal + shipping
        address = payload.shipping
        now = utcnow()
        order = Order(
            id=new_id("ord"),
            user_id=user.id,
            user_email=user.email,
            customer_name=address.full_name,
            status="PAYMENT_PENDING",
            subtotal_cents=subtotal,
            shipping_cents=shipping,
            total_cents=total,
            currency="USD",
            shipping_name=address.full_name,
            shipping_address_line=address.address_line,
            shipping_city=address.city,
            shipping_postal_code=address.postal_code,
            shipping_country=address.country,
            created_at=now,
            updated_at=now,
        )
        for line, product in lines:
            unit_price = int(product["price_cents"])
            order.items.append(
                OrderItem(
                    product_id=str(product.get("id") or line.product_id),
                    sku=str(product.get("sku") or ""),
                    name=str(product.get("name") or line.product_id),
                    unit_price_cents=unit_price,
                    quantity=line.quantity,
                    line_total_cents=unit_price * line.quantity,
                )
            )
        order.events.append(OrderEvent(event_type="order.created", note="Order placed"))
        session.add(order)
        session.commit()

        authorization = request.headers.get("authorization", "")
        try:
            outcome = payment_gateway.charge(
                order_id=order.id,
                amount_cents=order.total_cents,
                currency=order.currency,
                payment_token=payload.payment_token,
                authorization=authorization,
                request_id=request_id,
            )
        except Exception:
            log.exception("unexpected error while charging order %s", order.id)
            outcome = PaymentOutcome.unavailable()

        order.updated_at = utcnow()
        if outcome.status == "succeeded":
            order.status = "PAID"
            order.payment_id = outcome.payment_id
            order.payment_status = "succeeded"
            order.failure_code = None
            order.failure_message = None
            order.events.append(
                OrderEvent(
                    event_type="payment.succeeded",
                    note="Payment received",
                    created_at=utcnow(),
                )
            )
            event_type = "order.paid"
        else:
            order.status = "PAYMENT_FAILED"
            order.payment_id = outcome.payment_id
            order.payment_status = "failed" if outcome.status == "failed" else "unavailable"
            order.failure_code = outcome.failure_code or "payment_failed"
            order.failure_message = outcome.failure_message or "The payment was not completed."
            order.events.append(
                OrderEvent(
                    event_type="payment.failed",
                    note=order.failure_message,
                    created_at=utcnow(),
                )
            )
            event_type = "order.payment_failed"
        session.add(build_outbox_event(order, event_type))
        session.commit()

        ORDERS_CREATED.labels(order.status.lower()).inc()
        if order.status == "PAYMENT_FAILED":
            ORDER_PAYMENT_FAILURES.labels(order.failure_code or "unknown").inc()
        log.info(
            "order %s created user=%s status=%s total_cents=%d",
            order.id,
            user.id,
            order.status,
            order.total_cents,
        )
        loaded = _load_order(session, order.id)
        return _to_order_out(loaded)

    @app.get("/orders", response_model=OrderListResponse, tags=["orders"])
    def list_orders(
        all: bool = Query(default=False, description="Admins only: include every customer's orders"),
        status_filter: OrderStatus | None = Query(default=None, alias="status"),
        page: int = Query(default=1, ge=1),
        limit: int = Query(default=20, ge=1, le=100),
        user: Principal = Depends(get_current_user),
        session: Session = Depends(get_session),
    ):
        if all and user.role != "admin":
            raise HTTPException(status_code=403, detail="Administrator access is required")
        filters = []
        if not all:
            filters.append(Order.user_id == user.id)
        if status_filter is not None:
            filters.append(Order.status == status_filter)

        total = int(
            session.scalar(select(func.count()).select_from(Order).where(*filters)) or 0
        )
        orders = list(
            session.scalars(
                select(Order)
                .options(selectinload(Order.items), selectinload(Order.events))
                .where(*filters)
                .order_by(Order.created_at.desc(), Order.id.desc())
                .offset((page - 1) * limit)
                .limit(limit)
            ).all()
        )
        pages = (total + limit - 1) // limit if total else 0
        return OrderListResponse(
            items=[_to_order_out(order) for order in orders],
            page=page,
            limit=limit,
            total=total,
            pages=pages,
        )

    @app.get("/orders/{order_id}", response_model=OrderOut, tags=["orders"])
    def get_order(
        order_id: str,
        user: Principal = Depends(get_current_user),
        session: Session = Depends(get_session),
    ):
        order = _load_order(session, order_id)
        if order is None or (order.user_id != user.id and user.role != "admin"):
            raise HTTPException(status_code=404, detail="Order not found")
        return _to_order_out(order)

    @app.patch(
        "/orders/{order_id}/status",
        response_model=OrderOut,
        tags=["orders"],
        dependencies=[Depends(require_admin)],
    )
    def update_order_status(
        order_id: str,
        payload: OrderStatusUpdate,
        session: Session = Depends(get_session),
    ):
        order = _load_order(session, order_id)
        if order is None:
            raise HTTPException(status_code=404, detail="Order not found")
        allowed = ALLOWED_TRANSITIONS.get(order.status, set())
        if payload.status not in allowed:
            raise HTTPException(
                status_code=409,
                detail=f"Cannot change an order from {order.status} to {payload.status}",
            )
        from_status = order.status
        order.status = payload.status
        order.updated_at = utcnow()
        event_type, default_note = STATUS_EVENTS[payload.status]
        order.events.append(
            OrderEvent(
                event_type=event_type,
                note=payload.note or default_note,
                created_at=utcnow(),
            )
        )
        session.commit()
        log.info("order %s status changed %s -> %s", order.id, from_status, payload.status)
        loaded = _load_order(session, order.id)
        return _to_order_out(loaded)

    return app


app = create_app()

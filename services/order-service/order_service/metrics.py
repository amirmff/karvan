from prometheus_client import Counter, Gauge

ORDERS_CREATED = Counter(
    "karvan_orders_created_total",
    "Orders that reached a payment decision",
    ["status"],
)
ORDER_PAYMENT_FAILURES = Counter(
    "karvan_order_payment_failures_total",
    "Failed order payments by failure code",
    ["failure_code"],
)
CIRCUIT_STATE = Gauge(
    "karvan_circuit_breaker_state",
    "Circuit breaker state: 0 closed, 1 half-open, 2 open",
    ["target"],
)
OUTBOX_PENDING = Gauge(
    "karvan_outbox_events_pending",
    "Order events waiting to be published to RabbitMQ",
)
OUTBOX_PUBLISHED = Counter(
    "karvan_outbox_events_published_total",
    "Order events published to RabbitMQ",
)
OUTBOX_PUBLISH_FAILURES = Counter(
    "karvan_outbox_publish_failures_total",
    "Failed attempts to publish an order event",
)

STATE_VALUES = {"closed": 0, "half_open": 1, "open": 2}


def set_circuit_state(target: str, state: str) -> None:
    CIRCUIT_STATE.labels(target).set(STATE_VALUES.get(state, 0))

from typing import Any

EVENTS_EXCHANGE = "karvan.events"
EVENTS_EXCHANGE_TYPE = "topic"
DEAD_LETTER_EXCHANGE = "karvan.dlx"
DEAD_LETTER_EXCHANGE_TYPE = "direct"
DEAD_LETTER_ROUTING_KEY = "notifications.dead"

NOTIFICATIONS_QUEUE = "notification-service"
DEAD_LETTER_QUEUE = "notification-service.dead"
CONSUMED_EVENT_TYPES = ("order.paid", "order.payment_failed")

PREFETCH_COUNT = 10


def declare_topology(channel: Any) -> None:
    channel.exchange_declare(
        exchange=EVENTS_EXCHANGE,
        exchange_type=EVENTS_EXCHANGE_TYPE,
        durable=True,
    )
    channel.exchange_declare(
        exchange=DEAD_LETTER_EXCHANGE,
        exchange_type=DEAD_LETTER_EXCHANGE_TYPE,
        durable=True,
    )
    channel.queue_declare(
        queue=NOTIFICATIONS_QUEUE,
        durable=True,
        arguments={
            "x-dead-letter-exchange": DEAD_LETTER_EXCHANGE,
            "x-dead-letter-routing-key": DEAD_LETTER_ROUTING_KEY,
        },
    )
    channel.queue_declare(queue=DEAD_LETTER_QUEUE, durable=True)
    for routing_key in CONSUMED_EVENT_TYPES:
        channel.queue_bind(
            queue=NOTIFICATIONS_QUEUE,
            exchange=EVENTS_EXCHANGE,
            routing_key=routing_key,
        )
    channel.queue_bind(
        queue=DEAD_LETTER_QUEUE,
        exchange=DEAD_LETTER_EXCHANGE,
        routing_key=DEAD_LETTER_ROUTING_KEY,
    )

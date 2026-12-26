from prometheus_client import Counter, Gauge, Histogram

NOTIFICATIONS_TOTAL = Counter(
    "karvan_notifications_total",
    "Notification events processed",
    ["event_type", "status"],
)

CONSUMER_UP = Gauge(
    "karvan_notification_consumer_up",
    "1 when the RabbitMQ consumer is connected, else 0",
)

PROCESSING_SECONDS = Histogram(
    "karvan_notification_processing_seconds",
    "Time spent handling one notification",
    ["event_type"],
)

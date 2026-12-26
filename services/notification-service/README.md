# Karvan notification service

Sends order confirmation and payment failure emails for Karvan, and exposes the stored
notifications to their owners. Email is the only channel: it is the channel the store needs
for order receipts and payment recovery, and the assignment does not provision an SMS
provider.

## Runtime

- FastAPI on port `8005`; PostgreSQL database `karvan_notifications`, tables created with
  SQLAlchemy `create_all` at startup.
- RabbitMQ consumer thread (`pika`, `BlockingConnection`) with manual ack and prefetch 10.
  It retries the connection every `RABBITMQ_RECONNECT_SECONDS` (default 2s) and re-declares
  the topology on every reconnect, so the process stays up when the broker is not ready.
- SMTP delivery to Mailpit (`mailpit:1025` in compose): 3 attempts with 0.3s and 0.9s waits.

### Environment

| Variable | Default |
| --- | --- |
| `DATABASE_URL` | `postgresql+psycopg://karvan:karvan@localhost:5432/karvan_notifications` |
| `JWT_SECRET` | `karvan-local-dev-jwt-secret-change-me-0123456789abcdef` |
| `JWT_ISSUER` | `karvan-user-service` |
| `RABBITMQ_URL` | `amqp://karvan:karvan@localhost:5672/%2F` |
| `RABBITMQ_ENABLED` | `true` |
| `SMTP_HOST` | `localhost` |
| `SMTP_PORT` | `1025` |
| `SMTP_USERNAME`, `SMTP_PASSWORD` | unset |
| `SMTP_FROM` | `Karvan <orders@karvan.local>` |
| `SMTP_STARTTLS` | `false` |
| `LOG_LEVEL` | `INFO` |

Tuning knobs with defaults: `RABBITMQ_RECONNECT_SECONDS=2.0`,
`RABBITMQ_REQUEUE_DELAY_SECONDS=1.0`, `SMTP_TIMEOUT_SECONDS=10.0`, `SMTP_MAX_ATTEMPTS=3`,
`SMTP_RETRY_BASE_SECONDS=0.3`.

## HTTP API

All endpoints except `/health`, `/ready` and `/metrics` require a Bearer access token issued
by the user service. Non-admin callers only see notifications whose `user_id` matches the
token `sub`.

| Method | Path | Notes |
| --- | --- | --- |
| `GET` | `/health` | Always `200`, `{"status":"ok","service":"notification-service","version":"1.0.0"}` |
| `GET` | `/ready` | `503` when the database is unreachable, or when `RABBITMQ_ENABLED=true` and the consumer is not connected |
| `GET` | `/metrics` | Prometheus text exposition |
| `GET` | `/notifications` | `order_id`, `status` (`pending\|sent\|failed`), `page` (>=1), `limit` (1..100, default 20); newest first |
| `GET` | `/notifications/{id}` | Owner or admin; `403` for another user, `404` when missing |

List response: `{"items": [...], "page": 1, "limit": 20, "total": N, "pages": M}`. A
notification carries `id, event_id, event_type, order_id, user_id, recipient_email,
recipient_name, subject, body_text, status, error, provider_message_id, created_at,
updated_at, sent_at`. `body_text` is the canonical body in the API; the HTML alternative is
rendered for the email and is not stored.

## Events

`order-service` publishes the outbox envelope to the durable topic exchange `karvan.events`
with routing key equal to `event_type`. Consumed types: `order.paid` and
`order.payment_failed`.

Topology declared by the consumer:

- exchange `karvan.events` (durable, topic)
- exchange `karvan.dlx` (durable, direct)
- queue `notification-service` (durable), arguments `x-dead-letter-exchange=karvan.dlx`,
  `x-dead-letter-routing-key=notifications.dead`, bound to `karvan.events` with
  `order.paid` and `order.payment_failed`
- queue `notification-service.dead` (durable), bound to `karvan.dlx` with
  `notifications.dead`

### Processing guarantees

1. The event is validated and rendered first. Invalid envelopes are nacked without requeue
   (dead-lettered) and never stored.
2. The idempotency claim inserts a `pending` row with the unique `event_id` **before** any
   SMTP traffic. An existing row for `event_id` - regardless of its status - is ack'd and
   skipped; a concurrent insert race is resolved by the unique constraint and treated the
   same way. This makes delivery at-most-once per event.
3. Each SMTP attempt updates `attempts`/`error`. On success the row becomes `sent` with
   `sent_at` and `provider_message_id` (the message's `Message-ID`), then the message is
   ack'd. After the final failed attempt the row becomes `failed` with the last error and the
   consumer does `basic_nack(requeue=False)`, so RabbitMQ dead-letters it to
   `notification-service.dead`.
4. If the database is unavailable for the claim itself, the processor raises
   `NotificationStoreError`; the consumer pauses briefly and does `basic_nack(requeue=True)`.
   Unexpected per-message errors are dead-lettered rather than killing the consumer thread.

Email content is built from the event payload only; the service never calls the user
service. Subjects: `Your Karvan order {order_id} is confirmed` and `Payment for order
{order_id} did not go through`. Known failure codes map to plain explanations
(`card_declined`, `insufficient_funds`, `payment_service_unavailable`), otherwise the event's
`failure_message` or a generic sentence is used. All event-supplied strings are passed
through `html.escape` for the HTML part, and all dynamic single-line values are flattened so
they cannot inject headers or new lines.

## Metrics

- `karvan_notifications_total{event_type,status}` - counter for `sent`, `failed`, `duplicate`
- `karvan_notification_consumer_up` - `1` while the RabbitMQ consumer is connected. When
  `RABBITMQ_ENABLED=false` the app sets it to `1` so local/unit runs do not show a false red
  panel.
- `karvan_notification_processing_seconds{event_type}` - histogram around delivery of a new
  (non-duplicate) event

## Tests

From the Karvan repo root:

```bash
python -m pytest services/notification-service/tests -q
```

The suite uses in-memory SQLite, an injected fake email sender, fake pika connection and
`TestClient`; no Postgres, RabbitMQ or SMTP server is required.

## Docker

Build with the repository root as context:

```bash
docker build -f services/notification-service/Dockerfile -t karvan-notification-service .
```

The image runs as uid `10001` and starts
`uvicorn notification_service.main:app --host 0.0.0.0 --port 8005`.

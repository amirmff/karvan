# payment-service

Simulated payment processing for Karvan orders. FastAPI, SQLAlchemy 2 and PostgreSQL; listens on port 8004. Money is expressed as integer cents and only USD is supported.

## Endpoints

| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| GET | `/health` | none | Liveness probe; does not touch the database. |
| GET | `/ready` | none | `SELECT 1` against the database; 503 when it is unavailable. |
| GET | `/metrics` | none | Prometheus metrics, including HTTP and business counters. |
| POST | `/payments` | Bearer | Process a simulated payment. Requires `Idempotency-Key` (1-128 characters). |
| GET | `/payments` | Bearer | List payments, newest first. Admins see every customer's payments. |
| GET | `/payments/{payment_id}` | Bearer | Read one payment. Only its owner or an administrator may read it. |

`POST /payments` accepts:

```json
{
  "order_id": "ord_0123456789abcdef",
  "amount_cents": 2500,
  "currency": "USD",
  "payment_token": "tok_success"
}
```

The token selects the simulated outcome; it is never stored or returned.

| Token | Result |
| --- | --- |
| `tok_success` | 201, payment `succeeded` with a `sim_...` provider reference. |
| `tok_declined` | 201, payment `failed` with `failure_code` `card_declined`. |
| `tok_insufficient_funds` | 201, payment `failed` with `failure_code` `insufficient_funds`. |
| `tok_timeout` | 201, payment `succeeded`; it is committed before the response is delayed by `PAYMENT_TIMEOUT_DELAY_SECONDS`. |
| `tok_error` | 503 with `Retry-After: 1`; nothing is stored for a new key. |

Idempotency is keyed on `Idempotency-Key` and enforced by a unique database index. Replaying a key with the same `order_id`, `amount_cents`, `currency` and authenticated user returns HTTP 200 with the stored payment, without processing or counting it again. Reusing a key for a different request returns HTTP 409. The `payment_token` is not part of the match.

`GET /payments` accepts `order_id`, `status` (`succeeded` or `failed`), `page` (default 1) and `limit` (1-100, default 20), and returns:

```json
{"items": [], "page": 1, "limit": 20, "total": 0, "pages": 0}
```

## Business metrics

- `karvan_payments_processed_total{status, failure_code}` increments once for each newly stored payment. `failure_code` is `none` for successful payments.
- `karvan_payment_amount_cents_total{status}` adds the amount of each newly stored payment.

Neither counter moves for replays or for `tok_error`.

## Configuration

| Variable | Default |
| --- | --- |
| `DATABASE_URL` | `postgresql+psycopg://karvan:karvan@localhost:5432/karvan_payments` |
| `JWT_SECRET` | `karvan-local-dev-jwt-secret-change-me-0123456789abcdef` |
| `JWT_ISSUER` | `karvan-user-service` |
| `PAYMENT_TIMEOUT_DELAY_SECONDS` | `4.0` |
| `LOG_LEVEL` | `INFO` |

Access tokens are verified with the shared HS256 settings (`aud` = `karvan-api`, issuer = `JWT_ISSUER`).

## Development

Run the tests from the repository root:

```bash
python -m pytest services/payment-service/tests -q
```

The tests use in-memory SQLite, `TestClient` and signed tokens; no network or live database is needed.

Build the image from the repository root:

```bash
docker build -f services/payment-service/Dockerfile -t karvan/payment-service:1.0.0 .
```

The container runs as UID 10001 and creates the `payments` table on startup with `create_all`, retrying for up to about 15 seconds while the database becomes ready.

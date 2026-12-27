<div class="doc-head">
  <div class="eyebrow">System design · version 1.0.0</div>
  <h1>Five services,<br>clear boundaries</h1>
  <p class="lede">Architecture, data ownership, interfaces and failure behaviour for the Karvan storefront. This document covers the design deliverables for Part 1 and the reasoning behind Parts 3–5.</p>
  <div class="doc-meta">
    <div>Prepared by<b>Amir Mohammad Fayyaz</b></div>
    <div>Course<b>Large-Scale Software Systems</b></div>
    <div>Companion documents<b>Final Report · API Documentation</b></div>
  </div>
</div>

## 1. Scope and how the design meets the brief

Karvan is an e-commerce application for desk, home and stationery goods. The assignment asks for five services with their own databases, synchronous and asynchronous communication, fault tolerance, containers, Kubernetes, CI/CD, monitoring, tests and a load test. The table maps each requirement to its implementation; the rest of this document explains the choices.

| Brief | Where it is addressed |
| --- | --- |
| Architecture diagram and service definitions | Sections 2 and 3; Figure 1 |
| Separate database per service | Section 4; Figure 2 |
| REST APIs with OpenAPI contracts | Section 3; `docs/openapi/*.json`; API Documentation PDF |
| JWT accounts and secure profiles | User Service; section 6 |
| Product CRUD and search | Product Service; sections 3 and 4 |
| Orders, payments and error simulation | Order and Payment Services; sections 3 and 5 |
| Message queue and notifications | Outbox producer, RabbitMQ, Notification Service; sections 4 and 5 |
| Retries and circuit breakers | Order Service clients; section 5 |
| Docker, Compose and Kubernetes | Section 7; `Dockerfile`s, `docker-compose.yml`, `infra/k8s/` |
| Ingress or API gateway | NGINX gateway plus ingress-nginx; section 7 |
| CI/CD | `.github/workflows/ci.yml`; section 7 |
| Monitoring and alerts | Section 7; `infra/monitoring/` |
| Unit, integration and load tests | Final report, section 6; `tests/`, `loadtest/` |

## 2. Architecture and boundaries {.chapter}

<figure class="figure">
  <img src="../diagrams/export/architecture.png" alt="Karvan system architecture">
  <figcaption class="caption"><b>Figure 1.</b> The five services, their databases, the gateway and the two communication paths. Solid arrows are synchronous HTTP calls; dashed arrows are RabbitMQ messages or SMTP.</figcaption>
</figure>

The design has four layers: an edge, the services, per-service state, and the asynchronous path to email. Clients reach the NGINX gateway through the Kubernetes ingress (or directly on port 8080 in Compose). The gateway maps `/api/auth` and `/api/users` to User, `/api/products` and `/api/categories` to Product, `/api/orders` to Order, `/api/payments` to Payment and `/api/notifications` to Notification. It adds no business logic and terminates no TLS in the local stack.

**Why five services.** Each service changes for a distinct reason. Account rules (password hashing, tokens) do not move with price calculations, product data is edited by a different role than order records, and payment is the most likely dependency to fail. Isolating it gives the circuit breaker a clear failure domain. Notification is separate because email is slow, external and must not hold up checkout.

| Service | Owns | Store | Talks to |
| --- | --- | --- | --- |
| User | Accounts, profiles, credentials, tokens | PostgreSQL `karvan_users` | Nobody; other services verify its JWTs |
| Product | Catalogue, categories, stock | MongoDB `karvan_products` | Nobody |
| Order | Orders, line snapshots, status history, outbox | PostgreSQL `karvan_orders` | Product, Payment (REST); RabbitMQ (publish) |
| Payment | Payments and idempotency keys | PostgreSQL `karvan_payments` | Nobody |
| Notification | Notification records, delivery state | PostgreSQL `karvan_notifications` | RabbitMQ (consume); SMTP |

**No shared tables.** A service cannot join another service's data. Order calls Product for current names, SKUs and prices and stores a snapshot of each line. Payment is told the amount and order id but does not read the order. Notification builds emails from the event payload and never calls User to look up an address. Application-level ids (`usr_…`, `prd_…`, `ord_…`, `pay_…`, `evt_…`) are the only cross-service references.

**A note on sync and async.** Checkout needs an immediate payment decision, so Order → Product and Order → Payment are synchronous REST. Email is not needed to answer the checkout request, so Order → Notification is asynchronous through RabbitMQ. This keeps the user-facing critical path short while giving delivery its own retry and dead-letter behaviour.

## 3. Service definitions and interfaces {.chapter}

All business routes are available through the gateway with an `/api` prefix. The complete request and response models are in the API Documentation PDF; this section fixes the responsibilities and the non-obvious rules. Every service also exposes `GET /health`, `GET /ready` and `GET /metrics`.

### 3.1 User Service

`POST /api/auth/register` creates a customer account, hashes the password with Argon2id and returns an access token, a refresh token and the profile. `POST /api/auth/login` verifies the password; unknown email and wrong password share one 401 message and timing is padded with a dummy hash. `POST /api/auth/refresh` exchanges a refresh token for a new pair; access tokens are rejected by this route. `GET` and `PATCH /api/users/me` read and edit profile fields. `POST /api/users/me/password` checks the current password before replacing the hash.

Admins can list accounts and read one account. Passwords and hashes never leave the service. The seeded administrator is read from environment variables, so the local stack starts with a usable admin without a manual SQL step.

### 3.2 Product Service

Reads are public: `GET /api/products` supports `q`, `category`, `min_price`, `max_price`, `in_stock`, `sort` (`newest`, `price_asc`, `price_desc`, `name`), `page` and `limit`. `q` is a case-insensitive substring match across name, description, tags and category; it is escaped before becoming a MongoDB regular expression. `GET /api/products/{id_or_slug}` accepts either identifier, and `GET /api/categories` returns category names with product counts.

Writes require an admin token: `POST /api/products`, `PATCH /api/products/{id}` and `DELETE /api/products/{id}`. SKU and slug are unique indexes; conflicts return 409. An omitted slug is generated from the name and collisions get a numeric suffix; an explicit duplicate slug is a conflict. Search filters combine with logical AND, price values are integer cents, and `pages` is zero for an empty result. The 16 seeded products cover seven categories and are inserted only when the collection is empty.

### 3.3 Order Service

`POST /api/orders` accepts one to twenty distinct lines (`product_id`, `quantity` 1–20), a shipping address and a payment token. It fetches each product, rejects a missing product with 422 and insufficient stock with 409, then computes:

```
subtotal = Σ product.price_cents × quantity
shipping = 0 if subtotal ≥ 10000 else 599
total    = subtotal + shipping
```

The order id is generated before the payment call and reused as the idempotency key. `GET /api/orders` lists the caller's orders; an admin may pass `all=true` and/or filter by `status`. `GET /api/orders/{id}` returns item snapshots, the payment summary and an ordered list of status events to its owner or an admin. `PATCH /api/orders/{id}/status` is admin-only and allows only `PAYMENT_FAILED → CANCELLED`, `PAID → SHIPPED` and `SHIPPED → DELIVERED`.

An order response always includes `payment`: `{payment_id, status, failure_code, failure_message}`. `status` is `succeeded`, `failed` or `unavailable`; the order's own status is `PAID` or `PAYMENT_FAILED`. A client must inspect the body, not only the HTTP status.

### 3.4 Payment Service

`POST /api/payments` requires a bearer token and an `Idempotency-Key` header. The body carries `order_id`, `amount_cents`, `currency` (`USD`) and `payment_token`. The service owns the mapping from test token to outcome, owns the unique idempotency constraint and never stores the raw token. The response is a payment resource: `id`, `idempotency_key`, `order_id`, `user_id`, `amount_cents`, `currency`, `status`, `failure_code`, `failure_message`, `provider_reference` and timestamps.

The first request with a key returns 201. Replaying it with the same order, amount, currency and user returns 200 and the stored row. Reusing the key with different details returns 409 before the processor is consulted. A concurrent duplicate insert loses the unique constraint race, is rolled back and follows the same replay-or-conflict path. `tok_error` is handled before any insert, so no row exists for an outage.

`GET /api/payments` and `GET /api/payments/{id}` let a customer see own payments; an admin sees all. These endpoints make the idempotency result in section 5.3 observable without querying the database.

### 3.5 Notification Service

The service is primarily a consumer; its HTTP surface is for inspection. `GET /api/notifications` lists the caller's notification records (admins see all) with optional `order_id` and `status` filters. `GET /api/notifications/{id}` returns one. Records include the rendered subject and text, the recipient, `event_type`, `status` (`pending`, `sent`, `failed`), `provider_message_id`, attempts and timestamps.

Email has a plain-text and an HTML part. Event-supplied names and addresses are escaped before entering HTML. Subjects are `Your Karvan order {id} is confirmed` for `order.paid` and `Payment for order {id} did not go through` for `order.payment_failed`. An email is never sent twice for the same `event_id`.

## 4. Data design {.chapter}

<figure class="figure">
  <img src="../diagrams/export/data-model.png" alt="Karvan data model">
  <figcaption class="caption"><b>Figure 2.</b> Relational tables and the MongoDB collection. Each tinted panel is a separate database owned by one service; arrows are foreign keys inside a single database only.</figcaption>
</figure>

Each service creates its schema at startup through SQLAlchemy metadata or MongoDB indexes. This is enough for a reproducible assignment deployment; a production service would use versioned migrations (Alembic for PostgreSQL, a migration tool for MongoDB).

| Store | Engine | Owner | Main objects |
| --- | --- | --- | --- |
| `karvan_users` | PostgreSQL 16 | User | `users` |
| `karvan_products` | MongoDB 7 | Product | collection `products` |
| `karvan_orders` | PostgreSQL 16 | Order | `orders`, `order_items`, `order_events`, `outbox_events` |
| `karvan_payments` | PostgreSQL 16 | Payment | `payments` |
| `karvan_notifications` | PostgreSQL 16 | Notification | `notifications` |

### 4.1 PostgreSQL choices

**`users`.** `id` is the primary key; `email` is unique and stored lower-case. Indexes on `email` and the primary key cover login and profile reads. `password_hash` holds an Argon2id string; role is a short string constrained by application validation. Nullable profile columns are separate fields rather than a JSON blob so they can be updated and queried directly.

**`orders`.** The header row stores the owner, the customer email used for notifications, the shipping address, subtotal, shipping, total, currency, status, the payment result and failure details. `id` is the primary key and `user_id`, `status` are indexed for the order list. The list query orders by `created_at DESC, id DESC`. Status is a string from the fixed vocabulary; transitions are enforced in the service, not by a database trigger.

**`order_items`.** Each line references its order with `ON DELETE CASCADE`. `product_id` is a plain string, not a foreign key to another database. `sku`, `name`, `unit_price_cents`, `quantity` and `line_total_cents` are snapshots. Changing or deleting a product therefore cannot alter an existing order.

**`order_events`.** Append-only history with `order_id`, `event_type`, optional note and `created_at`. Examples are `order.created`, `payment.succeeded`, `payment.failed`, `order.shipped`, `order.delivered` and `order.cancelled`. The order detail response nests these events in insertion order.

**`outbox_events`.** `id` is the event id (`evt_…`) and is reused as the RabbitMQ `message_id`. It stores `event_type`, a JSON payload, timestamps, `attempts` and `last_error`. Pending rows are selected by `published_at IS NULL ORDER BY created_at`. There is deliberately no foreign key to `orders`: the event is an immutable fact that may outlive the row, and the payload already contains the order id. A partial index on pending rows would be a sensible addition at higher volume.

**`payments`.** `idempotency_key` has a unique index and is the concurrency guard. `order_id` and `user_id` are indexed for filtered and owner-scoped listing. Amount is an integer and currency is a three-letter code. A failed business payment still has a row; a simulated outage has none. A row is committed before any artificial timeout delay, which is what makes retry replay work.

**`notifications`.** `event_id` is unique and is the deduplication key. `order_id` and `user_id` are indexed for list filters. `status` moves from `pending` to `sent` or `failed`; `provider_message_id` is the RFC 5322 Message-ID returned for the sent message. Storing the subject and text makes the audit trail independent of Mailpit's in-memory retention.

### 4.2 MongoDB choice

`products` documents carry `_id` (the public `prd_…` id is mapped from it), `sku`, `name`, `slug`, `name_lower`, `category`, `category_lower`, `description`, `price_cents`, `currency`, `stock`, `tags`, `image_url` and timestamps. Unique indexes on `sku` and `slug` enforce the catalogue's natural keys. `category`, `category_lower`, `price_cents`, `created_at` and `name_lower` are indexed for filters and sorts. There is no text index: substring search uses an escaped regular expression, which a text index cannot serve. For a larger catalogue, Atlas Search would replace that query rather than adding an index to it.

### 4.3 Event payload

Both event types share one envelope. `event_id` matches the outbox row and `occurred_at` is UTC. The `data` object carries everything the email needs; Notification never calls back to Order to fill a gap.

```json
{
  "event_id": "evt_4c1e8a7d6b5f4a3c9e2d1f0a",
  "event_type": "order.paid",
  "occurred_at": "2026-12-26T06:42:10.000Z",
  "data": {
    "order_id": "ord_5a05106c1ff445f0b87243b0",
    "customer": {"id": "usr_91b2c3d4e5f6a7b8c9d0e1f2", "email": "maya@example.com", "name": "Maya Buyer"},
    "items": [{"product_id": "prd_linen_mat", "name": "Washed Linen Desk Mat", "quantity": 1,
               "unit_price_cents": 3900, "line_total_cents": 3900}],
    "subtotal_cents": 8700, "shipping_cents": 599, "total_cents": 9299, "currency": "USD",
    "shipping": {"full_name": "Maya Buyer", "address_line": "12 Niloofar Street",
                 "city": "Tehran", "postal_code": "1234567890", "country": "IR"},
    "failure_code": null, "failure_message": null
  }
}
```

`order.payment_failed` uses the same structure and fills `failure_code` with `card_declined`, `insufficient_funds`, `payment_service_unavailable` or a local failure code. The Notification Service maps known codes to plain explanations and falls back to the event's `failure_message`.

### 4.4 Consistency rules

The design uses local ACID transactions and explicit compensations rather than a distributed transaction:

1. Order reads products before creating the order; a missing or unavailable product leaves nothing behind.
2. The order header and `order.created` event commit before Payment is called.
3. The payment outcome, order status, status event and outbox row commit together. Notification can therefore never receive an event for a payment that was not recorded.
4. Notification's claim row commits before SMTP. If SMTP then fails permanently, the row is `failed` and the broker dead-letters the message.
5. Stock is checked but not reserved. This is a known gap, not an accident of the schema; section 8 of the final report proposes the reservation flow.

## 5. Checkout flow and failure behaviour {.chapter}

<figure class="figure">
  <img src="../diagrams/export/checkout-sequence.png" alt="Checkout sequence diagram">
  <figcaption class="caption"><b>Figure 3.</b> Placing an order, including which failures are retried and where the asynchronous notification path begins.</figcaption>
</figure>

### 5.1 Happy path

The client sends `POST /api/orders` with a bearer token. After JWT verification, Order validates the body, calls Product once per line and builds the snapshot. It commits the order as `PAYMENT_PENDING`, then calls `POST /payments` with `Idempotency-Key: ord_…` and the caller's bearer token. Payment verifies the token, stores a succeeded row and returns 201. Order updates the order to `PAID`, appends `payment.succeeded` and inserts an `order.paid` outbox row in one transaction, then returns 201. The outbox publisher sends the event; the Notification consumer stores a notification, sends the email and marks it `sent`.

### 5.2 Failure paths

| Situation | Payment call | Order record | Notification | HTTP to client |
| --- | --- | --- | --- | --- |
| Card declined / insufficient funds | Not retried; 201 with `status: failed` | `PAYMENT_FAILED`, payment id stored | `order.payment_failed` email | 201 |
| Payment timeout (`tok_timeout`) | First attempt times out; retry with same key gets 200 replay | `PAID`, one payment | `order.paid` email | 201 |
| Payment outage (`tok_error` or unreachable) | Up to three attempts; one breaker failure | `PAYMENT_FAILED`, `payment_id: null`, failure code `payment_service_unavailable` | `order.payment_failed` email | 201 |
| Circuit already open | No HTTP call; fails immediately | `PAYMENT_FAILED`, same failure code | `order.payment_failed` email | 201 |
| Product missing | No order created | None | None | 422 |
| Not enough stock | No order created | None | None | 409 |
| Catalog unavailable after retries / open breaker | No order created | None | None | 503 |
| RabbitMQ or queue unavailable | Checkout unaffected | Order still `PAID`; outbox row stays pending | Sent when the broker recovers | 201 |
| SMTP unavailable | Checkout unaffected | Notification row becomes `failed` after three attempts | Message moves to `karvan.dlx` dead-letter queue | 201 (order) |

### 5.3 Timeouts, retries and idempotency

The order feature flag values are environment-driven:

| Setting | Default | Effect |
| --- | --- | --- |
| `UPSTREAM_TIMEOUT_SECONDS` | 1.5 s | Per-attempt HTTP timeout for Product and Payment |
| `PAYMENT_MAX_ATTEMPTS` | 3 | Payment attempts per checkout call |
| `PAYMENT_BACKOFF_BASE_SECONDS` | 0.2 s | Base for full-jitter backoff (`random() × base × 2^attempt`, capped at 2 s) |
| `PRODUCT_MAX_ATTEMPTS` | 2 | Product lookup attempts |
| `CIRCUIT_FAILURE_THRESHOLD` | 3 | Failed calls that open a breaker |
| `CIRCUIT_RECOVERY_SECONDS` | 15 s | Time before one half-open probe is allowed |

Only timeout, transport errors and 502/503/504 are retryable. The retry helper returns the final response rather than hiding it, so the client can translate a 503 into a domain outcome. A call that ends in a 5xx or network error counts as one breaker failure; the breaker is checked once before the attempt sequence and records success after any non-5xx response. Payment declines are 201 responses and do not count as failures.

Idempotency is what makes a timeout retry safe. In the `tok_timeout` scenario the Payment Service has already committed the successful row when it starts its four-second sleep. Order gives up at 1.5 seconds, waits a jittered moment, sends the same `Idempotency-Key` and receives the stored payment with 200. The Payment Service also handles two identical requests racing on the unique key: the loser rolls back and replays. The integration test checks that `GET /api/payments?order_id=…` returns exactly one row.

### 5.4 Circuit breaker

`karvan_common.resilience.CircuitBreaker` implements three states: closed, open and half-open. In closed state it counts completed failures; reaching the threshold opens it and stamps the time. Open state rejects calls with no HTTP attempt. After the recovery window, the first call moves it to half-open and is the only probe allowed; other calls remain rejected. A probe success closes the circuit and resets counters; a probe failure reopens it with a fresh timestamp.

Product and Payment each have a breaker instance, exported as `karvan_circuit_breaker_state{target="product|payment"}` (0 closed, 1 half-open, 2 open). Unit tests drive the states with a fake clock and `httpx.MockTransport`. The integration test places three `tok_error` orders (three attempts each), verifies the fourth fails fast with no payment id, waits 16 seconds, then confirms a successful order closes the circuit. That test passes on both Compose and Kubernetes.

### 5.5 Outbox and consumer guarantees

The publisher runs as a daemon thread inside the Order Service, polls every second and selects up to 50 unpublished rows. It declares the durable topic exchange `karvan.events`, enables publisher confirms, and publishes with `mandatory=true`. If no queue is bound, the broker returns an unroutable error; the row is left pending, so events are not silently dropped before Notification is ready. On success it marks `published_at`, clears the error and increments `attempts`. Delivery is at-least-once.

Notification declares exchange `karvan.events`, durable queue `notification-service` with `x-dead-letter-exchange=karvan.dlx` and routing key `notifications.dead`, and binds `order.paid` and `order.payment_failed`. It uses manual acknowledgement and prefetch 10. The unique `event_id` column is the consumer-side idempotency guard: a duplicate delivery is acknowledged without sending another email. SMTP is attempted three times with short backoff; after the last failure the row is marked `failed` and the message is nacked with `requeue=false`. A DB error while claiming the row is different: it raises, the consumer pauses and requeues so transient database trouble does not dead-letter a valid event.

## 6. Security model {.chapter}

**Tokens.** User signs access and refresh tokens with HS256. Claims include `sub`, `email`, `role`, `type`, `iss=karvan-user-service`, `aud=karvan-api`, `iat`, `exp` and a unique `jti`. Every service verifies signature, audience, issuer, expiry and intended token type before trusting claims. A refresh token presented as a bearer token is rejected; an access token sent to `/auth/refresh` is rejected. `sub` is the owner key used for every ownership check.

**Passwords.** Argon2id with per-password salts is used through `argon2-cffi`; plaintext passwords are never stored or logged. Login uses one generic error for unknown account and wrong password and performs a dummy verification for unknown emails. Registration enforces 8–128 characters. Password change requires the current password. Tokens are not invalidated by a password change; that is a known limitation of the stateless design.

**Authorization.** Roles are `customer` and `admin`; admin is never accepted from a request body. Admin routes are enforced in the owning service: product writes, user listing and order status updates. Customers cannot read another user's order (404), notification (403) or payment (403), and list endpoints filter by `sub`. The gateway is not an authorization boundary.

**Input and data exposure.** Request models forbid unknown fields. Money and quantity have numeric bounds; strings have length limits; emails are validated. Order item details are snapshotted server-side from the catalogue, not accepted from the client. Product images accept URLs only. Email templates HTML-escape event content. Response models omit password hashes, raw payment tokens and internal database ids. Error messages avoid stack traces.

**Runtime.** Application images run as uid 10001 and the gateway as nginx's unprivileged uid 101. Kubernetes sets `runAsNonRoot`, `allowPrivilegeEscalation: false`, drops all capabilities and enables `RuntimeDefault` seccomp. Requests and limits bound resource use. No service uses hostPath. Each database account is scoped to its own instance and database.

**Gaps to close before production.** Demo credentials live in `.env.example` and the Kubernetes Secret for reproducibility. They must be replaced and managed outside Git. Ingress TLS is not configured locally, so bearer tokens travel in plaintext on this laptop only. There are no NetworkPolicies, no login rate limiting, no refresh-token denylist, and Grafana allows anonymous Viewer access. These are deliberate demo trade-offs listed in the report, not claims of production readiness.

## 7. Deployment, delivery and operations {.chapter}

### 7.1 Local Compose topology

`docker-compose.yml` defines 16 containers: four PostgreSQL databases (User, Order, Payment, Notification), MongoDB, RabbitMQ, Mailpit, five services, the gateway, Prometheus, Alertmanager and Grafana. Named volumes persist the stores and monitoring data. Health checks gate startup: a service waits for its database; Order waits for Product, Payment and RabbitMQ; Notification waits for its database, RabbitMQ and Mailpit; the gateway waits for all five services. The host publishes the gateway on 8080, the service ports 8001–8005 for Swagger and debugging, Grafana on 3000, Prometheus on 9090, Alertmanager on 9093, Mailpit on 8025, and RabbitMQ on 5672/15672. Database ports stay internal.

`docker compose up -d --build --wait` is the single start command. Dockerfiles use a repo-root build context, install pinned requirements, copy only the shared library and the service package, and run as non-root.

### 7.2 Kubernetes topology

`kubectl apply -k infra/k8s` renders the namespace, configuration, 6 StatefulSets, 6 application Deployments, 1 mailpit Deployment, monitoring Deployments, Services, Ingress and headless scrape targets. `scripts/k8s-deploy.sh` builds images, installs ingress-nginx `controller-v1.15.1` if absent and waits for rollouts.

| Workload | Kind | Replicas | Notes |
| --- | --- | --- | --- |
| `user-db`, `order-db`, `payment-db`, `notification-db` | StatefulSet | 1 each | `postgres:16-alpine`, 1 GiB claim, `pg_isready` probes |
| `product-db` | StatefulSet | 1 | `mongo:7`, 1 GiB claim, TCP startup/liveness and authenticated readiness |
| `rabbitmq` | StatefulSet | 1 | `rabbitmq:3.13-management-alpine`, 1 GiB claim, diagnostics probes |
| `user-service`, `product-service`, `payment-service` | Deployment | 2 each | Stateless; rolling update with `maxUnavailable: 0` |
| `order-service` | Deployment | 1 | Outbox publisher assumes a single publisher |
| `notification-service` | Deployment | 1 | Consumer thread; can be scaled when queues are partitioned |
| `gateway`, `mailpit` | Deployment | 1 each | Unprivileged nginx, ephemeral mail catcher |
| `prometheus`, `alertmanager`, `grafana` | Deployment | 1 each | Prometheus has a 1 GiB PVC; Grafana/Alertmanager are ephemeral |

- **Probes.** Python services use `/health` for startup and liveness and `/ready` for readiness; readiness includes the database and, for Notification, the RabbitMQ consumer. Gateway and Mailpit use HTTP health endpoints. PostgreSQL uses `pg_isready`; RabbitMQ uses `rabbitmq-diagnostics ping`; Mongo uses TCP for startup/liveness and an authenticated `mongosh` ping for readiness. The Mongo split was a real debugging outcome: an authenticated startup probe can block first-run user creation and a restart then skips initialisation.
- **Resources.** Every container declares requests and limits. Typical service limits are 250m CPU and 256 MiB; databases are 300m/384–512 MiB; RabbitMQ is 500m/512 MiB; monitoring fits within 500m/512 MiB each. This was sized for Docker Desktop's single node, not production capacity.
- **Configuration.** Non-secret shared values (`JWT_ISSUER`, `ADMIN_EMAIL`, `LOG_LEVEL`) are in `karvan-config`. Passwords and tokens are in `karvan-secrets`. Deployment URLs use `$(VAR)` expansion so changing the Secret updates the connection strings without duplicating them.
- **Ingress.** `karvan` ingress uses class `nginx`, host `karvan.local`, prefix `/` to `gateway:80`, a 30-second read timeout and a 1 MiB body limit. The local ingress controller's LoadBalancer may stay pending on Docker Desktop; port-forwarding the controller works identically for the smoke test and video.
- **Scaling.** User, Product and Payment are stateless and already run two replicas. Order's single publisher and Notification's single consumer are intentionally single-replica; the design section in section 8 of the report explains the changes needed to scale them.

### 7.3 Monitoring and alerting

<figure class="figure">
  <img src="../diagrams/export/observability.png" alt="Observability data flow">
  <figcaption class="caption"><b>Figure 4.</b> Metrics, dashboards and alert delivery. Order emails and alert emails share Mailpit as the local sink.</figcaption>
</figure>

Each service exposes Prometheus text at `/metrics` using `prometheus_client`. A shared middleware records `karvan_http_requests_total{service,method,route,status}` and `karvan_http_request_duration_seconds_bucket` and skips `/metrics`, `/health` and `/ready` so probes do not distort traffic. Services add business metrics:

| Exporter | Metrics used in the dashboard and alerts |
| --- | --- |
| All services | `up{job}`, `process_resident_memory_bytes`, `process_cpu_seconds_total`, HTTP request counters and latency buckets |
| Order | `karvan_orders_created_total{status}`, `karvan_order_payment_failures_total{failure_code}`, `karvan_circuit_breaker_state{target}`, `karvan_outbox_events_pending`, `karvan_outbox_events_published_total`, `karvan_outbox_publish_failures_total` |
| Payment | `karvan_payments_processed_total{status,failure_code}`, `karvan_payment_amount_cents_total{status}` |
| Notification | `karvan_notifications_total{event_type,status}`, `karvan_notification_consumer_up`, optional processing-time histogram |
| Product | `karvan_catalog_products` at bootstrap and after writes |

Compose scrapes the five service names on a 5-second interval. Kubernetes uses `prometheus-k8s.yml`, which finds ready pods through headless Services with `dns_sd_configs`; this produces 8 targets for the current replicas (User 2, Product 2, Order 1, Payment 2, Notification 1). Scraping a ClusterIP would sample whichever pod answered the connection, splitting counters and breaking payment totals; the headless change fixed that and is visible in the dashboard's per-instance runtime panels.

The Grafana dashboard `Karvan Platform Overview` (uid `karvan-overview`) has 22 data panels in five rows. The top row summarises service availability (count of jobs with a responding target), request rate, 5xx rate, p95 latency, paid orders, payment success rate, notifications sent and outbox backlog. The remaining rows break traffic, errors, latency, order and payment outcomes, outbox and notifications, circuit state, consumer status, and memory/CPU by instance. The dashboard is provisioned from `infra/monitoring/grafana/dashboards/karvan-overview.json`; no manual setup is required.

Ten alert rules are grouped by concern. `KarvanServiceDown` is critical and fires only when every target for a service is down; `KarvanReplicaDown` warns when one of several replicas is unhealthy while the service still answers. `KarvanHighErrorRate` and `KarvanHighLatencyP95` use 2-minute windows; `KarvanPaymentFailureRateHigh` requires a traffic floor so low-volume noise does not alert; `KarvanCircuitBreakerOpen` watches the Payment breaker; `KarvanOutboxBacklog` and `KarvanNotificationConsumerDown` cover the messaging path; memory and CPU rules cover the runtime. Alertmanager groups by alert name and service, sends through Mailpit's SMTP on port 1025 to `oncall@karvan.store`, and sends a resolved notification.

The alert path was exercised by the load test rather than only inspected: the outbox backlog crossed 20 and stayed there for over a minute, and Alertmanager delivered `[Karvan][RESOLVED] KarvanOutboxBacklog - order-service` to Mailpit at 06:43:36 UTC. The rule is intentionally a warning; the order checkout itself stayed healthy.

### 7.4 CI/CD

`.github/workflows/ci.yml` defines five jobs. All actions and tool versions were checked to exist before being written.

| Job | Trigger | What it does |
| --- | --- | --- |
| `test` | Pull request, push to main, manual | Python 3.12, installs pinned dev requirements, runs `pytest -m "not integration"` (310 unit tests) |
| `compose-integration` | Same | Copies `.env.example`, starts Compose with `--build --wait`, runs the 8 integration tests and the smoke script, uploads logs on failure, tears down volumes |
| `build-and-push` | Needs both above | Six-service build matrix; pushes `ghcr.io/<owner>/karvan-<service>:<sha>` and `:latest` on pushes and manual runs, never on pull requests; uses GHA cache and OCI labels |
| `k8s-smoke` | Needs tests | Creates a kind cluster with ingress-nginx, builds and loads local images, applies the kustomization, port-forwards the ingress, runs the smoke test and uploads diagnostics on failure |
| `deploy-remote` | Push to main | Optional CD with `environment: production`; skipped with a notice if `KUBE_CONFIG` is absent. Copies `infra/k8s`, retags the six images to the commit's GHCR tags, applies, waits for rollouts and sets up the GHCR pull secret |

Validation performed locally: `actionlint` with shellcheck on the workflow, `kubectl kustomize` and client dry-run on the 47 objects (plus kubeconform strict for the 30 app objects before monitoring was added), compose integration tests, and a live Kubernetes deploy with smoke. After the environment restart, a final check confirmed 19 Karvan pods plus ingress-nginx Running, 8/8 scrape targets up, and the integration and smoke tests passing again. The repository is public at `github.com/amirmff/karvan`; GitHub Actions run 52030332406 passed on commit `7c92b6d`: unit tests, Compose integration and smoke, six GHCR image builds and the kind Kubernetes smoke. The optional `deploy-remote` job skipped cleanly because `KUBE_CONFIG` is not configured.

## 8. Decisions and alternatives {.chapter}

| Decision | Chosen | Main reason | Cost / alternative |
| --- | --- | --- | --- |
| Database per service | PostgreSQL ×4, MongoDB ×1 | Matches data shape and ownership; isolates failures | More containers; cross-service joins replaced by API calls or snapshots |
| API style | REST + OpenAPI | Assignment allows REST or gRPC; HTTP is easy to inspect and demo | No generated typed client; gRPC would be more efficient internally |
| Checkout-to-payment | Synchronous REST with retries and breaker | The customer needs an immediate outcome | Caller waits while retries run; a saga would let checkout return earlier but adds compensation |
| Payment idempotency | Required key plus unique DB constraint | Retry and duplicate-submit safety with one small table | Requires callers to choose a stable key; Order uses its order id |
| Asynchronous delivery | Transactional outbox + RabbitMQ + idempotent consumer | No lost or duplicated email from a crash or retry | Extra table/thread; single-publisher throughput limited (seen under load) |
| Order/Product coupling | Snapshot names and prices in `order_items` | Historical orders stay stable; catalog can change freely | Order must call Product at checkout; no live price updates on old orders |
| Local secrets | Committed demo values, separate Secret object | One-command reproducibility for assessment | Not production-safe; replace with a manager and rotate |
| Edge | NGINX gateway + ingress-nginx | One routing table shared by Compose and Kubernetes; ingress requirement met | Two proxy hops; no rate limiting or auth offload in the gateway |
| Metrics | Prometheus pull + Grafana + Alertmanager | Required stack; one dashboard and alert file reused across Compose and K8s | Single Prometheus; no long-term storage or HA |

Not chosen: Kafka (RabbitMQ is lighter for one producer and one consumer), a service mesh such as Istio (the one critical call path is handled by a small explicit breaker), gRPC (REST is simpler for assessment and Swagger), CQRS/event sourcing (the read patterns do not justify it), and a full checkout saga (the synchronous flow plus outbox is easier to reason about for five services).

## Appendix A. Configuration reference

| Variable | Used by | Default in Compose / Kubernetes |
| --- | --- | --- |
| `DATABASE_URL` | User, Order, Payment, Notification | Per-service `postgresql+psycopg://karvan:<password>@<service>-db:5432/karvan_<domain>` |
| `MONGO_URL`, `MONGO_DB` | Product | `mongodb://karvan:<password>@product-db:27017/karvan_products?authSource=admin`, `karvan_products` |
| `JWT_SECRET`, `JWT_ISSUER` | All services | Shared demo secret; issuer `karvan-user-service` |
| `ADMIN_EMAIL`, `ADMIN_PASSWORD`, `SEED_ADMIN` | User | `admin@karvan.store`, demo password, `true` |
| `SEED_CATALOG` | Product | `true` (16 seed products when the collection is empty) |
| `PRODUCT_SERVICE_URL`, `PAYMENT_SERVICE_URL` | Order | `http://product-service:8002`, `http://payment-service:8004` |
| `UPSTREAM_TIMEOUT_SECONDS`, `PRODUCT_MAX_ATTEMPTS`, `PAYMENT_MAX_ATTEMPTS`, `PAYMENT_BACKOFF_BASE_SECONDS` | Order | `1.5`, `2`, `3`, `0.2` |
| `CIRCUIT_FAILURE_THRESHOLD`, `CIRCUIT_RECOVERY_SECONDS` | Order | `3`, `15.0` |
| `SHIPPING_FLAT_CENTS`, `FREE_SHIPPING_THRESHOLD_CENTS` | Order | `599`, `10000` |
| `PAYMENT_TIMEOUT_DELAY_SECONDS` | Payment | `4.0` |
| `RABBITMQ_URL`, `RABBITMQ_ENABLED` | Order, Notification | `amqp://karvan:<password>@rabbitmq:5672/%2F`, `true` |
| `OUTBOX_PUBLISHER_ENABLED`, `OUTBOX_POLL_INTERVAL_SECONDS` | Order | `true`, `1.0` |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_FROM`, `SMTP_STARTTLS` | Notification | `mailpit`, `1025`, `Karvan <orders@karvan.store>`, `false` |
| `GF_SECURITY_ADMIN_PASSWORD`, `GF_AUTH_ANONYMOUS_ENABLED` | Grafana | demo password, `true` (Viewer) |

The full env lists for every Deployment are in `infra/k8s/*-service.yaml` and `docker-compose.yml`; defaults and validation live in each service's `config.py`. All values are local demo settings.

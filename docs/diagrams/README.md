# Karvan diagrams

Editable, self-contained SVG sources for the four technical diagrams used in the Karvan report, plus 2× PNG exports rendered with Chrome for the A4 PDFs.

| Diagram | Editable source | 2× export | Size (SVG viewBox) | What it shows |
| --- | --- | --- | --- | --- |
| Architecture | [`architecture.svg`](architecture.svg) | [`export/architecture.png`](export/architecture.png) | 1600 × 960 | Clients → Kubernetes Ingress → NGINX API Gateway → five FastAPI services, each with its own database; Order's synchronous calls to Product and Payment; the outbox → RabbitMQ → Notification → Mailpit email flow; local JWT verification. |
| Observability | [`observability.svg`](observability.svg) | [`export/observability.png`](export/observability.png) | 1500 × 720 | Prometheus scraping the five `/metrics` endpoints every 5 s, Grafana on `karvan-prom`, the ten alert rules, Alertmanager → Mailpit alert email, and the order-email path into Mailpit. |
| Data model | [`data-model.svg`](data-model.svg) | [`export/data-model.png`](export/data-model.png) | 1600 × 1120 | The four PostgreSQL databases and the MongoDB `products` collection with every column, the products indexes, the `orders` → `order_items` / `order_events` foreign keys and the standalone `outbox_events` table. |
| Checkout sequence | [`checkout-sequence.svg`](checkout-sequence.svg) | [`export/checkout-sequence.png`](export/checkout-sequence.png) | 1500 × 1010 | Numbered happy-path sequence from `POST /api/orders` to the order email (gateway, validation, totals, pending insert, idempotent payment, one-transaction finalise, 201 response, outbox publish, notification, SMTP), with failure and open-circuit note boxes in the left margin. |

All four are plain, standalone SVG (no external fonts, images or scripts) in the warm-paper palette `#F8F5EF` with ink `#1F2A30`, teal `#1E6B66`, amber `#D89A3E` and terracotta `#BF5B3C`. Type is Segoe UI for labels, Georgia for titles and Consolas for ports, endpoints and database identifiers. The "Figure N" captions are intentionally left to the documents.

## Rebuilding

The generators live in [`src/`](src/):

```powershell
cd docs/diagrams/src
python generate.py                 # writes the four ..\*.svg files
python render.py --check           # re-exports export\*.png at 2x with Chrome, reports text overlaps
```

- `karvan_diagram.py` – shared palette, font measurement, cards, arrows, labels, page shell.
- `architecture.py`, `observability.py`, `data_model.py`, `checkout_sequence.py` – one builder per diagram.
- `generate.py` – rebuilds all SVGs.
- `render.py` – exports each SVG at 2× (`device_scale_factor=2`) using the installed Chrome (`C:\Program Files\Google\Chrome\Application\chrome.exe`) through Python Playwright; `--check` also prints text-bbox overlaps and out-of-bounds text. Set `KARVAN_CHROME` if Chrome lives elsewhere.

Edits are best made in the builder modules (coordinates are plain numbers), then `python generate.py` and `python render.py`.

## Export notes

- PNGs are 2×: architecture 3200 × 1920, observability 3000 × 1440, data model 3200 × 2240, checkout sequence 3000 × 2020.
- The warm-paper background and dot grid are part of each SVG, so the PNGs have no transparent background.
- Body labels are ~18–21 px on the 1500/1600 px viewBox (≈ 5.5–6 pt when placed 165 mm wide), so they stay readable in A4 print. Titles are 37–40 px Georgia.

## Facts taken from the implementation

Labels are checked against the repository, not the brief alone:

- Gateway routes: `/api/auth`, `/api/users`, `/api/products`, `/api/categories`, `/api/orders`, `/api/payments`, `/api/notifications` (NGINX `gateway/default.conf`); Kubernetes Ingress host `karvan.local`, `/` → `gateway:80`; Compose publishes gateway `8080`.
- Payment retry = 3 attempts, product lookup = 2 attempts (`product_max_attempts` defaults to 2 and is not overridden in Compose); both use a 1.5 s upstream timeout and a circuit breaker that opens after 3 failures with 15 s recovery. Retryable statuses are 502/503/504; declines are HTTP 201 with `status=failed` and are not retried.
- `order.paid` / `order.payment_failed` go through the topic exchange `karvan.events`, routing key = event type; Notification consumes queue `notification-service` (bound to both keys). Delivery failures retry 3 attempts, then `nack(requeue=False)` dead-letters via `karvan.dlx` / `notifications.dead` to queue `notification-service.dead`.
- Notification dedupe is the unique `event_id`; `tok_timeout` commits the payment and then sleeps 4 s before replying, so the 1.5 s timeout retries and replays the stored payment by `Idempotency-Key = order id`.
- `outbox_events` has no foreign key by design (the JSON payload embeds `order_id`); `order_items` and `order_events` use `order_id` FK with `ON DELETE CASCADE`.
- Products indexes (from `ProductRepository.ensure_indexes`): unique `sku`, unique `slug`, `category`, `category_lower`, `price_cents`, `created_at` (descending), `name_lower`; search is a case-insensitive `$regex` substring, not a text index.
- Prometheus scrape jobs are the five service names on their ports (`:8001`–`:8005`), `/metrics`, interval 5 s, scrape timeout 3 s, evaluation interval 5 s; the gateway exposes no `/metrics` and is not scraped.
- Alert rule names and `for` durations match `infra/monitoring/alerts.yml`; Alertmanager groups by `alertname` + `service`, mails `oncall@karvan.store` from `alerts@karvan.store` via `mailpit:1025`; Mailpit UI is `:8025`.
- Datasource uid `karvan-prom` (Prometheus, proxy, default, 5 s interval); dashboard `karvan-overview` ("Karvan Platform Overview"); anonymous org role is Viewer.

## Layout decisions

- The sequence diagram places **Order DB immediately right of Order Service** (the brief's participant list had it after Payment Service). With the DB adjacent, the short Order ↔ Order DB arrows no longer cross the Product and Payment lifelines, and the left-to-right order follows the request: Client, Gateway, Order Service, Order DB, Product Service, Payment Service, RabbitMQ, Notification Service, Mailpit.
- The checkout sequence numbers 13 arrows (requests, returns, and async hops) rather than the 9 logical steps in the brief; the returns are included so the idempotency replay and the 201 response are visible. Sync calls are solid teal, async hops dashed amber, returns thin dashed grey with open heads.
- The architecture diagram shows the product retry budget as 2 attempts and 502–504 as the retryable statuses, because those are the values the code actually uses.

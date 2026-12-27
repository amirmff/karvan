<div class="doc-head">
  <div class="eyebrow">Final report · December 2026</div>
  <h1>Karvan: a microservice<br>e-commerce platform</h1>
  <p class="lede">A five-service shop built with Python and FastAPI, deployed on Docker Compose and Kubernetes, and checked with unit tests, integration tests and a 30-user load test.</p>
  <div class="doc-meta">
    <div>Prepared by<b>Amir Mohammad Fayyaz</b></div>
    <div>Course<b>Large-Scale Software Systems</b></div>
    <div>Companion documents<b>System Design · API Documentation</b></div>
  </div>
</div>

## 1. Overview

Karvan is a small online shop for desk, home and stationery goods. A customer can register, search the catalogue, place an order, pay with a simulated card, track its status and receive an email. An administrator can manage products and move paid orders through shipping and delivery.

Five services — User, Product, Order, Payment and Notification — each own their API, database and container. An NGINX gateway provides one entry point, RabbitMQ carries order events to the Notification Service, and Prometheus, Grafana and Alertmanager cover monitoring. Contracts and diagrams are in the companion PDFs.

## 2. Architecture and data ownership

Services follow business capabilities rather than layers: account security changes for different reasons than pricing or email delivery. User owns accounts and tokens; Product owns the catalogue and stock; Order owns checkout, item snapshots, status history and the outbox; Payment owns payment attempts; Notification owns notification records and delivery.

Each PostgreSQL service has its own database instance. Product uses MongoDB because catalogues carry flexible tags and reads dominate. No service queries another's store. Order copies product names, SKUs and prices into `order_items`, so later catalogue edits do not rewrite history. PostgreSQL suits the outbox and notifications because they need transactions and unique constraints.

## 3. Implementation decisions

All services use Python 3.12, FastAPI and Pydantic v2, with SQLAlchemy 2 and psycopg 3 for PostgreSQL, pymongo and pika. Dependencies are pinned. User hashes passwords with Argon2id and issues HS256 access (30 minutes) and refresh (7 days) tokens. Other services verify tokens locally with the shared key, avoiding a login round-trip. Roles are `customer` and `admin`; ownership checks live in each service.

Money is integer cents in USD; timestamps are UTC. Checkout fetches each product, checks stock and existence, applies shipping (599 cents below 10,000; free at or above), and stores `PAYMENT_PENDING` before calling Payment with the order id as `Idempotency-Key`. The result becomes `PAID` or `PAYMENT_FAILED`, with a failure code and message, and an outbox row in the same transaction. Failure still returns 201 because the order exists; callers inspect `status` and `payment`. A catalogue outage returns 503 before the order is stored.

Payment's test tokens select success, decline, insufficient funds, a slow success or an outage. A decline is a stored failed payment; `tok_error` returns 503 and stores nothing. For `tok_timeout`, Payment commits the successful payment before sleeping. Order's 1.5-second timeout triggers a retry that presents the same key and receives the stored payment with 200. Reusing a key for different details returns 409.

Notification consumes `order.paid` and `order.payment_failed`, writes a record, then sends text and HTML email through SMTP to Mailpit. After three failed SMTP attempts the message is dead-lettered. SMS was omitted; email meets the requirement.

## 4. Communication and failure handling

Checkout is synchronous: Order calls Product and Payment with a 1.5-second timeout. Product reads retry twice and payments three times with full-jitter backoff, but only timeouts, transport errors and 502–504 responses. Declines are never retried.

Each upstream has a circuit breaker in Order. It opens after three failed calls, fails fast for 15 seconds, then permits one half-open probe; success closes it, failure reopens it. Its state is a Prometheus gauge. Three `tok_error` orders opened it in the integration test; the next checkout failed without calling Payment, and a paid order succeeded after recovery.

RabbitMQ delivery uses a transactional outbox. Storing the paid state and event together closes the gap where an order is paid but its event is lost. A publisher uses confirms and `mandatory` routing on the durable topic exchange `karvan.events`; if the queue binding is missing, the row stays pending. Notification deduplicates on `event_id`, acknowledges after success, and dead-letters exhausted messages. With idempotent payments, retries can be frequent without duplicate charges or emails.

## 5. Containers, Kubernetes and delivery

Each service has a Dockerfile and runs as uid 10001; the gateway uses unprivileged nginx. Compose defines 16 containers with health checks, dependency conditions and named volumes.

Kustomize deploys into namespace `karvan`. Every workload has requests and limits, probes and rolling updates. PostgreSQL, MongoDB and RabbitMQ are single-replica StatefulSets with 1 GiB claims. Application pods run non-root, drop capabilities and use `RuntimeDefault` seccomp. User, Product and Payment run two replicas; Order and Notification one; the gateway one. ingress-nginx on host `karvan.local` forwards to the gateway. Prometheus scrapes each pod via headless services, Grafana uses datasource `karvan-prom`, and Alertmanager emails Mailpit.

The GitHub Actions workflow has five jobs: unit tests; Compose integration and smoke; image builds and push to GHCR; kind-based Kubernetes smoke; and an optional `deploy-remote` gated by `KUBE_CONFIG`. It ran on GitHub at commit `7c92b6d`: every required job passed, and `deploy-remote` skipped cleanly because no kubeconfig is configured. The repository is public at `github.com/amirmff/karvan`.

## 6. Testing and results

**Unit tests.** 310 tests pass: Product 122, Notification 83, Payment 59, Order 24, User 10 and shared auth, retry and breaker code 12. They use FastAPI's TestClient with SQLite or mongomock and `httpx.MockTransport`, so they need no containers.

**Integration and smoke.** Eight integration tests pass through the gateway on both Compose and Kubernetes, plus the smoke script. They cover registration and refresh, catalogue search and CRUD, a paid order and its email, a declined card, timeout retry idempotency, ownership, status transitions and the live circuit-breaker sequence. The Kubernetes suite took 25.8 seconds including the 15-second recovery wait.

**Load test.** The final k6 run used 30 virtual users for two minutes: 20 seconds ramp-up, 90 seconds hold and 15 seconds down. Each user registers once, then mixes browsing, checkout and order history. Table 1 and Figure 1 give the client and service views.

| Measure | Result | Threshold |
| --- | --- | --- |
| Iterations / HTTP requests | 5,767 / 5,799 (46.3 req/s) | — |
| Overall HTTP p95 / p99 | 712 ms / 1.0 s | 800 ms / 2.0 s |
| Checkout p95 | 949 ms | 1.5 s |
| Successful checkouts | 1,626 of 1,627 (99.93%) | > 98% |
| Failed HTTP requests | 1 (0.01%) | < 2% |
| Checks passed | 11,002 of 11,004 (99.98%) | > 99% |

<figure class="figure">
  <img src="../screenshots/load-test.png" alt="Load test throughput and latency charts">
  <figcaption class="caption"><b>Figure 1.</b> Final k6 run, drawn from Prometheus samples. The upper panel counts requests handled by all five services, including internal Order–Product and Order–Payment calls, so it reads higher than the 46.3 req/s k6 sees at the client. Latency stays under the 800 ms p95 budget.</figcaption>
</figure>

One of 1,627 checkouts failed. It never reached the Order Service log and Prometheus recorded no 5xx, so it was a transport loss between k6 and the stack, not a rejected order. That is one missing response in 5,799 requests, not a zero-defect claim.

The run also exposed a real limit: the outbox backlog peaked near 208 and stayed above 20 long enough to trigger `KarvanOutboxBacklog`. It drained after load stopped, and Alertmanager delivered the resolved email at 06:43:36 UTC. Single-threaded, per-event publishing cannot keep up with about thirteen orders per second.

<figure class="figure">
  <img src="../screenshots/grafana-overview.png" alt="Grafana dashboard during the load test" style="width:150mm; display:block; margin:0 auto;">
  <figcaption class="caption"><b>Figure 2.</b> The Karvan Platform Overview in Grafana, paused inside the load window (10:12–10:13 local time). Five service jobs and eight pod targets are up; p95 is 576 ms; payment success is 100%. The red outbox stat is the backlog that triggered the alert.</figcaption>
</figure>

## 7. Problems along the way

Three problems changed the design.

MongoDB worked on Compose but failed on Kubernetes. The authenticated `mongosh` startup probe ran during first-run initialisation; restarts in that window left a data directory without a root user, after which initialisation was skipped. Startup and liveness are now TCP probes; only readiness authenticates.

Scraping `payment-service:8004` through a Service sampled one of two pods per scrape, so counters appeared to reset and totals disagreed. I added headless services and Kubernetes DNS discovery, one target per pod. Afterwards 4,769 paid orders matched 4,769 succeeded payments.

The first load run reported four failed checkouts. Order logged four 422s of identical size: my k6 helper could pick one product twice when two were requested, which Order correctly rejects. Choosing by index fixed it. The middle run was clean; the final run had the single transport loss above, which I kept rather than presenting only the cleanest run.

## 8. Limits and next steps

Stock is checked but not reserved or decremented, so simultaneous buyers can oversell. The next change would be an atomic reservation in Product, with compensation when payment fails. The outbox publisher should claim rows with `FOR UPDATE SKIP LOCKED`, batch publishes and scale separately; that addresses the backlog seen under load.

Refresh tokens are stateless and cannot be revoked, and login has no rate limit. Production needs rotation with reuse detection, a denylist and ingress rate limiting. Demo secrets are committed for reproducibility; they belong in a secret manager. TLS at the ingress, network policies and removing Grafana's anonymous viewer are also required before exposure.

Search is a regular expression across a few fields; it suited 16 products but needs Atlas Search or a text index at scale. Payments are simulated, email goes to Mailpit, refunds and cancellation after payment are absent, and there is no customer web UI. The load test was one local node; its numbers describe this laptop, not capacity planning.

## 9. Conclusion

Karvan meets the brief: five self-contained services, owned stores, documented APIs, synchronous checkout, asynchronous email, retries, a working circuit breaker, Docker, Kubernetes, a tested CI/CD pipeline, monitoring and a tested load run. The gaps it exposed matter as much as the green checks: initialisation probes, per-pod metrics and a throughput plan at the asynchronous boundary. Stock reservation and outbox batching would come first.

## References

[1] A. Taghinezhad, *Practical Assignment: Microservice Architecture Development*, course handout, 2026. https://ataghinezhad.github.io/courses/downloads/largescale/Practical%20Assignment.pdf  
[2] FastAPI documentation. https://fastapi.tiangolo.com/  
[3] RabbitMQ, *Reliability Guide*. https://www.rabbitmq.com/docs/reliability  
[4] Kubernetes documentation, *Liveness, Readiness and Startup Probes*. https://kubernetes.io/docs/tasks/configure-pod-container/configure-liveness-readiness-startup-probes/  
[5] Prometheus documentation, *Alerting Rules*. https://prometheus.io/docs/prometheus/latest/configuration/alerting_rules/  
[6] Grafana k6 documentation. https://grafana.com/docs/k6/latest/  
[7] B. Kaliski et al., *Argon2 Memory-Hard Function for Password Hashing*, RFC 9106, 2021. https://www.rfc-editor.org/rfc/rfc9106

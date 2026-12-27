# Karvan

[![CI](https://github.com/amirmff/karvan/actions/workflows/ci.yml/badge.svg)](https://github.com/amirmff/karvan/actions/workflows/ci.yml)

**Public repository:** [github.com/amirmff/karvan](https://github.com/amirmff/karvan)

A small e-commerce platform built as five cooperating microservices: accounts, catalog, orders, payments and notifications. It is designed to run entirely on a developer machine with Docker Compose, or on a local Kubernetes cluster, and it includes the tests, observability and load-test evidence needed to see how it behaves under stress.

Karvan was built for the Practical Assignment on microservice architecture. The written deliverables are in [`docs/pdf/`](docs/pdf/); their Markdown sources are [`docs/report.md`](docs/report.md) and [`docs/design.md`](docs/design.md).

## At a glance

| | |
| --- | --- |
| Services | 5 FastAPI applications, Python 3.12 |
| Data | PostgreSQL 16 × 4, MongoDB 7, RabbitMQ 3.13 |
| Edge | NGINX gateway, Kubernetes Ingress |
| API | 23 REST endpoints, OpenAPI at `/docs` on every service |
| Tests | 310 unit tests, 8 integration tests, smoke test, k6 load test |
| Operations | Docker Compose, Kubernetes (Kustomize), GitHub Actions, Prometheus, Grafana, Alertmanager, Mailpit |
| Walkthrough | 2 min 13 s narrated video, [docs/demo/Karvan_Demo.mp4](docs/demo/Karvan_Demo.mp4), plus a 44 s [live Kubernetes capture](docs/demo/Karvan_Kubernetes_Live.mp4) |

## Architecture

![Karvan architecture](docs/diagrams/export/architecture.png)

A client reaches the NGINX gateway, which routes by path prefix to the owning service. Each service keeps its own database and verifies the same short-lived JWT locally, so an authenticated request does not call User Service. Order Service is the checkout orchestrator: it validates the cart against Product Service, records the order, calls Payment Service with an idempotency key derived from the order ID, and finalises the order in one database transaction. A transactional outbox then publishes `order.paid` or `order.payment_failed` to RabbitMQ, where Notification Service consumes it and sends an email through Mailpit. Product and Payment calls are wrapped in retry budgets and circuit breakers.

The editable diagrams and their PNG exports are in [`docs/diagrams/`](docs/diagrams/); [System Design](docs/pdf/Karvan_System_Design.pdf) explains each flow and trade-off in detail.

## Services

| Service | Port | Store | Responsibility |
| --- | --- | --- | --- |
| `user-service` | 8001 | PostgreSQL `karvan_users` | Registration, login, refresh tokens, profiles, roles |
| `product-service` | 8002 | MongoDB `karvan_products` | Catalog, categories, search, admin CRUD |
| `order-service` | 8003 | PostgreSQL `karvan_orders` | Cart validation, order totals, checkout, outbox, tracking |
| `payment-service` | 8004 | PostgreSQL `karvan_payments` | Simulated payment tokens, idempotency, payment history |
| `notification-service` | 8005 | PostgreSQL `karvan_notifications` | RabbitMQ consumer, idempotent notifications, SMTP email |

Supporting components: `gateway/` (NGINX routes), `infra/k8s/` (manifests), `infra/monitoring/` (Prometheus, Alertmanager, Grafana provisioning), `libs/karvan_common/` (shared auth, retry, circuit-breaker and observability helpers), `tests/`, `loadtest/` and `scripts/`.

## Run with Docker Compose

Prerequisites: Docker Desktop with Compose v2 and Python 3.12 for the scripts. Ports 3000, 5672, 8001-8005, 8025, 8080, 9090, 9093, 1025 and 15672 are used. The databases are reachable only inside the Compose network.

```bash
cp .env.example .env
docker compose up -d --build --wait
```

The first build takes a few minutes. Once it is healthy:

| What | Where |
| --- | --- |
| API through the gateway | <http://localhost:8080> |
| Swagger UI (direct to each service) | `http://localhost:8001/docs` … `http://localhost:8005/docs` |
| Grafana | <http://localhost:3000> (anonymous Viewer; `admin` / `karvan_grafana` also works) |
| Prometheus / Alertmanager | <http://localhost:9090> / <http://localhost:9093> |
| Mailpit (captured order and alert emails) | <http://localhost:8025> |
| RabbitMQ management | <http://localhost:15672> (`karvan` / `karvan_local_pw`) |

The local demo administrator is `admin@karvan.store` with password `KarvanAdmin!2026`. The credentials in [`.env.example`](.env.example) are for a local demo only; change them before exposing the stack. A customer account can also be created through `POST /api/auth/register`.

Useful commands:

```bash
docker compose ps
docker compose logs -f order-service
docker compose down          # stop, keep volumes
docker compose down -v       # stop and delete local data
```

## Run on Kubernetes

Prerequisites: Docker Desktop with Kubernetes enabled (or any cluster with a default StorageClass and an ingress controller you do not mind sharing), plus `kubectl`, `docker` and `bash`. About 6 GB of free memory is recommended. Stop the Compose stack first: both paths publish the gateway on port 8080.

```bash
./scripts/k8s-deploy.sh
kubectl -n ingress-nginx port-forward svc/ingress-nginx-controller 8080:80
```

The Ingress matches `Host: karvan.local`. `./scripts/deploy-local.sh` runs the same deployment and starts the port-forward for you. With the forward running:

```bash
curl -H 'Host: karvan.local' http://localhost:8080/health
python scripts/smoke_test.py --base-url http://localhost:8080
```

Mailpit and monitoring are port-forwarded the same way (`kubectl -n karvan port-forward svc/mailpit 8025:8025`, `svc/grafana 3000:3000`, and so on). Remove the stack with `./scripts/k8s-teardown.sh`, or `./scripts/k8s-teardown.sh --all` to also remove ingress-nginx. The kustomization renders 47 objects in namespace `karvan`; details and caveats are in [`infra/k8s/README.md`](infra/k8s/README.md).

## Tests and verification

```bash
# 310 unit tests; no Docker or network needed
python -m pytest -m "not integration"

# 8 integration tests against a running Compose stack
python -m pytest tests/integration -m integration

# end-to-end smoke test through the gateway
python scripts/smoke_test.py --base-url http://localhost:8080

# load test (k6 required)
k6 run loadtest/checkout.js --summary-export=loadtest/results/summary.json
```

The integration suite covers the full checkout journey, payment idempotency, notification delivery and circuit-breaker recovery. The smoke test exercises registration, catalog administration, paid and declined orders, the timeout-retry path, notifications and status transitions. [`loadtest/README.md`](loadtest/README.md) documents the k6 scenario and its environment variables.

Recorded results from the final local run are kept with the evidence:

| Check | Result | Where |
| --- | --- | --- |
| Unit tests | 310 passed | `python -m pytest -m "not integration"` |
| Integration on Compose | 8 passed | [`docs/screenshots/integration-output.txt`](docs/screenshots/integration-output.txt) |
| Integration on Kubernetes | 8 passed in 25.76 s | [`docs/screenshots/k8s-integration.txt`](docs/screenshots/k8s-integration.txt) |
| Smoke, Compose and Kubernetes | passed | [`docs/screenshots/smoke-output.txt`](docs/screenshots/smoke-output.txt), [`docs/screenshots/k8s-smoke.txt`](docs/screenshots/k8s-smoke.txt) |
| k6 load test | 5,767 iterations, 5,799 requests, p95 712 ms, 99.93% paid checkouts | [`loadtest/results/summary.json`](loadtest/results/summary.json), [`docs/screenshots/load-test.png`](docs/screenshots/load-test.png) |
| Kubernetes live re-check, 27 Dec | 19 Karvan pods + ingress-nginx Running, 8/8 scrape targets up, 8 integration tests and smoke passed again | [`docs/screenshots/k8s-live-pods.txt`](docs/screenshots/k8s-live-pods.txt), [`docs/screenshots/prometheus-targets-live.txt`](docs/screenshots/prometheus-targets-live.txt), [`docs/screenshots/k8s-integration-rerun.txt`](docs/screenshots/k8s-integration-rerun.txt), [`docs/screenshots/k8s-smoke-rerun.txt`](docs/screenshots/k8s-smoke-rerun.txt) |
| GitHub Actions CI, 27 Dec | passed — [run 52030332406](https://github.com/amirmff/karvan/actions/runs/52030332406): all required jobs green; optional remote deploy skipped without `KUBE_CONFIG` | [`docs/screenshots/github-actions-run.txt`](docs/screenshots/github-actions-run.txt) |

The load run had one failed HTTP request out of 5,799. It never reached Order Service and no 5xx was recorded, so it is treated as a transport loss between k6 and the stack rather than a rejected order. The run also drove the outbox backlog above its alert threshold; the resulting firing and resolved emails are described in the report. The evidence is reported as recorded, not as a zero-defect claim.

## Continuous integration

The workflow in [`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs on every push and pull request:

1. **Unit tests** — installs the development requirements and runs the 310 unit tests.
2. **Compose integration** — builds the 16-container Compose stack, waits for health, runs the eight integration tests and the smoke test, then removes the stack and its volumes; logs are uploaded on failure.
3. **Build and push** — a six-way matrix builds the five services and the gateway for `linux/amd64` and pushes `ghcr.io/amirmff/karvan-<service>` tagged with the commit SHA and `latest` (builds run without pushing on pull requests).
4. **Kubernetes smoke (kind)** — creates a kind cluster, installs ingress-nginx, builds and loads the six images, deploys with `scripts/k8s-deploy.sh`, forwards the ingress and runs the smoke test against `Host: karvan.local`.
5. **Deploy to remote cluster (optional)** — gated by the `KUBE_CONFIG` secret; the job skips cleanly when the secret is absent.

Run [52030332406](https://github.com/amirmff/karvan/actions/runs/52030332406) for commit `7c92b6d` passed all required jobs: unit tests in 27 s, Compose integration and smoke in 1 m 52 s, kind Kubernetes smoke in 3 m 47 s and six GHCR image builds in 29–40 s each. The optional remote deploy job skipped because `KUBE_CONFIG` is not configured. The badge at the top reflects the latest run on `main`.

## Observability

Every service exposes Prometheus metrics at `/metrics`. Prometheus scrapes them every 5 seconds, Grafana shows five rows (at a glance, traffic and errors, orders and payments, messaging, and runtime) and Alertmanager emails firing and resolved alerts through Mailpit using the ten rules in [`infra/monitoring/alerts.yml`](infra/monitoring/alerts.yml).

On Compose the scrape targets are static. On Kubernetes Prometheus uses DNS discovery against five headless Services so that each replica of User, Product and Payment is scraped separately; this keeps counters complete. Grafana is provisioned from files, with anonymous Viewer access; the admin password is `GRAFANA_PASSWORD`.

![Karvan Grafana overview](docs/screenshots/grafana-overview.png)

See [`infra/monitoring/README.md`](infra/monitoring/README.md) for the alert table, dashboard layout and quick checks.

## Repository map

```
services/                 FastAPI services, each with its own Dockerfile and tests
  user-service/           accounts, JWT issuing, profiles
  product-service/        MongoDB catalog and search
  order-service/          checkout orchestration, outbox publisher
  payment-service/        simulated payments and idempotency
  notification-service/   RabbitMQ consumer and SMTP sender
gateway/                  NGINX config and image
libs/karvan_common/       shared settings, auth, retry and circuit-breaker helpers
infra/k8s/                Kustomize manifests, probes and single-node sizing
infra/monitoring/         Prometheus, Alertmanager and Grafana provisioning
loadtest/                 k6 scenario, results and Prometheus samples
tests/                    cross-service integration and resilience tests
scripts/                  smoke test, doc builders, deployment and teardown scripts
docs/                     report, design, API reference, diagrams, screenshots
.github/workflows/ci.yml  unit, Compose integration, image build and kind smoke
```

## Documentation

| Document | What it covers |
| --- | --- |
| [Final Report](docs/pdf/Karvan_Final_Report.pdf) | What was built, how it was tested, results, challenges and limits (8 pages, 1,809 words) |
| [System Design](docs/pdf/Karvan_System_Design.pdf) | Architecture, data model, checkout flow, service contracts, security, deployment, CI/CD and trade-offs |
| [API Documentation](docs/pdf/Karvan_API_Documentation.pdf) | Reference for all 23 endpoints, generated from the services' OpenAPI documents |
| [Project Walkthrough](docs/demo/Karvan_Demo.mp4) | 2 min 13 s narrated walkthrough of the architecture, tests, load run and monitoring evidence; rebuild notes in [`docs/demo/README.md`](docs/demo/README.md) |
| [Live Kubernetes Capture](docs/demo/Karvan_Kubernetes_Live.mp4) | 44 s live screen recording from the running cluster: pod table, ingress health, catalog response, Prometheus targets and Grafana during a live checkout burst |
| [`docs/design.md`](docs/design.md), [`docs/report.md`](docs/report.md) | Markdown sources for the two main documents |
| [`docs/diagrams/README.md`](docs/diagrams/README.md) | Diagram sources and export instructions |

OpenAPI snapshots used by the API reference are in `docs/openapi/`.

## Engineering notes

- **Idempotent checkout.** The client may retry `POST /api/orders` with the same `Idempotency-Key`. Order Service reuses the order and calls Payment Service with the order ID as its payment idempotency key, so a timeout followed by a retry yields one order and one payment.
- **Transactional outbox.** Order status and the pending outbox event commit together. The publisher runs in the Order Service process and retries delivery; Notification deduplicates on the event ID, so redelivery does not send a second email.
- **Resilience.** Product and Payment HTTP calls have bounded retries, a circuit breaker with a recovery window, and explicit handling for 502/503/504 versus business declines. The integration suite includes a breaker-recovery test.
- **Observability.** Counters are chosen for aggregate reasoning: paid orders match succeeded payments, notification sends are counted by type and status, and the outbox backlog exposes a real throughput limit under sustained load.
- **Security posture.** Passwords use Argon2id; tokens are HS256 with a shared issuer and audience; admin routes require the admin role; non-root container users, dropped capabilities and `RuntimeDefault` seccomp are set on Kubernetes; Compose databases are not published to the host. Demo secrets are deliberately simple and committed only to make a local first run possible.

## Known limits

- Order Service's outbox publisher is a single in-process loop without row locking, so `order-service` runs as one replica. With roughly 18 checkouts per second the backlog grows and `KarvanOutboxBacklog` fires; it drains when load stops. A production design would use a locking claim or a dedicated relay.
- The payment provider is simulated: the test token decides the outcome (`tok_success`, `tok_declined`, `tok_insufficient`, `tok_timeout`, `tok_error`). There is no real card data or external network call.
- The Ingress uses plain HTTP on `karvan.local`; TLS is left to a real deployment. Mailpit captures email locally and does not deliver externally.
- The repository is public at [github.com/amirmff/karvan](https://github.com/amirmff/karvan). The workflow ran on GitHub-hosted runners and passed for commit `7c92b6d`; its optional `deploy-remote` job is skipped unless `KUBE_CONFIG` is configured, and no hosted production cluster is part of this submission. The Kubernetes path was deployed and smoke-tested on Docker Desktop's single-node cluster and re-checked after the environment restart on 27 December.
- Load numbers were measured on one Windows workstation, not on production hardware.

## Author

Amir Mohammad Fayyaz  
Practical Assignment, microservice architecture — December 2026

# Karvan monitoring

Prometheus, Alertmanager, Grafana and Mailpit run next to the five Karvan services in
`docker-compose.yml`. The gateway is not scraped because it is a reverse proxy without
a `/metrics` endpoint.

| What | Where | Notes |
| --- | --- | --- |
| Grafana | <http://localhost:3000> | Anonymous Viewer access is enabled. Admin user is `admin`; the password comes from `GRAFANA_PASSWORD` (default `karvan_grafana` in `.env.example`). |
| Prometheus | <http://localhost:9090> | Scrapes `/metrics` on the five services every 5s and evaluates alert rules every 5s. |
| Alertmanager | <http://localhost:9093> | Receives firing and resolved alerts from Prometheus. |
| Mailpit | <http://localhost:8025> | Local inbox for alert emails; SMTP is on port 1025. |

In Docker Compose the scrape targets are static (one address per service). On Kubernetes the same jobs are in `prometheus-k8s.yml` and use DNS service discovery against the five headless `*-service-pods` Services in `infra/k8s/monitoring-targets.yaml`, so each Pod is scraped separately; that is eight targets in total across the five jobs because User, Product and Payment run two replicas. `scripts/render_monitoring_manifests.py` turns the Kubernetes scrape config and alert rules into the ConfigMaps in `infra/k8s/monitoring.yaml`.

## Dashboard

Open **Dashboards > Karvan > Karvan Platform Overview**, or go straight to
<http://localhost:3000/d/karvan-overview>. Dashboard uid: `karvan-overview`.

The dashboard refreshes every 10s and defaults to the last 15 minutes. It has five rows:

- **At a glance** - services up, request rate, 5xx error rate, P95 latency, paid orders,
  payment success rate, notifications sent and outbox pending.
- **Traffic and errors** - request rate, 5xx error rate and P95 latency per service.
- **Orders and payments** - orders by status, payment outcomes, payment failure rate and
  average order value.
- **Messaging** - outbox backlog and publish rate, notifications by event type and status,
  notification consumer state and the order-service circuit breakers.
- **Runtime** - resident memory and CPU usage per service instance.

The datasource is provisioned as **Prometheus** (uid `karvan-prom`) and the dashboard is
filesystem-provisioned from `grafana/dashboards/`. Grafana picks up file changes within
10 seconds; UI edits are disabled.

## Alerts

All rules live in `alerts.yml` and are evaluated by Prometheus every 5s. There are no
recording rules.

| Alert | Condition | For | Severity |
| --- | --- | --- | --- |
| `KarvanServiceDown` | every target for a service is down (`min by (job)(up) == 0`) | 30s | critical |
| `KarvanReplicaDown` | one replica of a multi-replica service is down while the service still answers | 30s | warning |
| `KarvanHighErrorRate` | 5xx share of a service's requests above 5% over 2m; denominator floored at 0.2 req/s | 2m | warning |
| `KarvanHighLatencyP95` | P95 request latency per service above 1s | 2m | warning |
| `KarvanPaymentFailureRateHigh` | failed order payments above 30% of payment decisions, with at least 0.05 orders/s of traffic | 2m | warning |
| `KarvanCircuitBreakerOpen` | order-service payment circuit breaker in state 2 (open) | 20s | warning |
| `KarvanOutboxBacklog` | more than 20 order outbox events waiting for RabbitMQ | 1m | warning |
| `KarvanNotificationConsumerDown` | notification consumer reports up == 0 | 1m | warning |
| `KarvanHighMemoryUsage` | process resident memory above 256 MiB per service instance | 5m | warning |
| `KarvanHighCpuUsage` | process CPU above 0.8 cores per service instance (5m rate) | 5m | warning |

Alertmanager groups by `alertname` and `service` (10s group wait, 30s group interval,
30m repeat). Firing and resolved alerts are emailed from `alerts@karvan.store` to
`oncall@karvan.store` through Mailpit at `mailpit:1025` with no authentication or TLS.
Mailpit does not deliver externally, so every alert email stays on the local machine - open
<http://localhost:8025> to read it.

## Quick checks

- Prometheus targets: <http://localhost:9090/targets> should show all five jobs `UP`.
- Active alerts: <http://localhost:9093/#/alerts> (or `curl http://localhost:9093/api/v2/alerts`).
- Trigger an email: `docker compose stop payment-service`; within about a minute
  `KarvanServiceDown` fires and the message shows up in Mailpit. Start the service again
  to receive the resolved notice.

## Files

- `prometheus.yml` - scrape jobs for the five services, rule file and Alertmanager target.
- `prometheus-k8s.yml` - the same jobs on Kubernetes, using per-Pod DNS service discovery.
- `alerts.yml` - alerting rules grouped by availability, payments, messaging and runtime.
- `alertmanager.yml` - Mailpit SMTP route and email receiver.
- `grafana/provisioning/datasources/prometheus.yml` - the `karvan-prom` datasource.
- `grafana/provisioning/dashboards/karvan.yml` - dashboard provider for the `Karvan` folder.
- `grafana/dashboards/karvan-overview.json` - the overview dashboard.
- `../../infra/k8s/monitoring.yaml` - generated Prometheus, Alertmanager and Grafana manifests for Kubernetes (rerun `scripts/render_monitoring_manifests.py` after editing files here).

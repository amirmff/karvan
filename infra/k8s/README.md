# Karvan on Kubernetes

Manifests for running Karvan on a local or remote Kubernetes cluster: the five FastAPI services, the nginx gateway, four PostgreSQL databases, MongoDB, RabbitMQ, Mailpit and the ingress. Docker Compose remains the quickest way to poke at the app; this directory is the deployment path and the target of the kind-based CI smoke test.

## What gets deployed

Everything is created in namespace `karvan`.

`kubectl kustomize infra/k8s` renders 47 objects: the namespace, shared Secret and ConfigMap, six StatefulSets (four PostgreSQL, MongoDB, RabbitMQ), ten Deployments (five services, gateway, Mailpit, Prometheus, Alertmanager, Grafana), 21 Services (including five headless scrape targets), one Ingress and one PersistentVolumeClaim for Grafana.

| Workload | Kind | Image | Ports | Replicas |
| --- | --- | --- | --- | --- |
| `user-service` | Deployment | `karvan/user-service:1.0.0` | 8001 | 2 |
| `product-service` | Deployment | `karvan/product-service:1.0.0` | 8002 | 2 |
| `order-service` | Deployment | `karvan/order-service:1.0.0` | 8003 | 1 |
| `payment-service` | Deployment | `karvan/payment-service:1.0.0` | 8004 | 2 |
| `notification-service` | Deployment | `karvan/notification-service:1.0.0` | 8005 | 1 |
| `gateway` | Deployment | `karvan/gateway:1.0.0` | 8080 (Service 80) | 1 |
| `user-db`, `order-db`, `payment-db`, `notification-db` | StatefulSet | `postgres:16-alpine` | 5432 | 1 each |
| `product-db` | StatefulSet | `mongo:7` | 27017 | 1 |
| `rabbitmq` | StatefulSet | `rabbitmq:3.13-management-alpine` | 5672, 15672 | 1 |
| `mailpit` | Deployment | `axllent/mailpit:v1.21.8` | 1025, 8025 | 1 |

- The Ingress is `karvan` in class `nginx`: host `karvan.local`, path `/` (Prefix) to `gateway:80`, with a 30s read timeout and a 1m request body limit.
- Every stateful workload gets a 1Gi `volumeClaimTemplate` from the cluster's default StorageClass (no `storageClassName` is set). Mailpit is deliberately ephemeral: it keeps up to 500 messages in memory and its SQLite file in the container.
- `order-service` stays at one replica: its outbox publisher claims rows in-process without row locking, so a second publisher could emit the same event twice. The other stateless services can be scaled.
- The monitoring add-on (Prometheus, Grafana, Alertmanager) is part of the same kustomization and runs in namespace `karvan` alongside these resources. No NetworkPolicy is applied, so Prometheus can scrape the `/metrics` endpoint every service already exposes. Each Pod is scraped through its own headless `*-service-pods` Service from `monitoring-targets.yaml`; `monitoring.yaml` is generated from the files in `infra/monitoring` and holds the ConfigMaps (including the Kubernetes scrape config `prometheus-k8s.yml`), workloads and Grafana PVC.
- Environment variables for every service live in its Deployment and match the application settings modules. Shared, non-secret values (`JWT_ISSUER`, `ADMIN_EMAIL`, `LOG_LEVEL`) come from the `karvan-config` ConfigMap; passwords and tokens come from `karvan-secrets`. URLs such as `DATABASE_URL` are assembled with Kubernetes `$(VAR)` expansion from earlier entries in the same `env` list rather than duplicating passwords.

## Prerequisites

- Docker Desktop with Kubernetes enabled (the default context is fine), or any cluster with a default StorageClass and a `kubectl` context that can create namespaces and cluster-scoped objects.
- `kubectl`, `docker` and `bash` on the PATH. `curl` is optional.
- About 6 GB of free memory for the cluster. The first run pulls images and can take a few minutes.
- Port 8080 free locally if you use the convenience script. Docker Compose publishes its gateway on the same port, so do not run both at once.

## Quick start

```bash
./scripts/k8s-deploy.sh
```

The script builds the six images (`karvan/<service>:1.0.0`), installs ingress-nginx if `ingress-nginx/ingress-nginx-controller` is not already there, applies `infra/k8s` with `kubectl apply -k`, and waits for every StatefulSet and Deployment. Use `SKIP_BUILD=1` to reuse existing images; `STATE_TIMEOUT`, `APP_TIMEOUT` and `INGRESS_TIMEOUT` override the rollout timeouts (defaults 600s, 300s and 300s).

Then forward the ingress controller and call the API with the Host header the Ingress matches:

```bash
kubectl -n ingress-nginx port-forward svc/ingress-nginx-controller 8080:80
curl -H 'Host: karvan.local' http://localhost:8080/health
curl -H 'Host: karvan.local' http://localhost:8080/api/products
```

`./scripts/deploy-local.sh` wraps the same deploy and starts that port-forward for you in the background (Ctrl-C stops only the port-forward). Set `KARVAN_INGRESS_PORT` to use a port other than 8080.

Log in with the local demo administrator:

```bash
curl -s -X POST -H 'Host: karvan.local' -H 'Content-Type: application/json' \
  -d '{"email":"admin@karvan.store","password":"KarvanAdmin!2026"}' \
  http://localhost:8080/api/auth/login
```

Run the end-to-end check against the ingress:

```bash
python scripts/smoke_test.py --base-url http://localhost:8080
```

The smoke script sends `Host: karvan.local` by default (`--host` overrides it) and exercises signup, catalog CRUD, orders, payments, retries, notifications and tracking.

## Useful endpoints

Every port-forward below is independent; run the ones you need in separate terminals.

| What | Command |
| --- | --- |
| Ingress (API, via gateway) | `kubectl -n ingress-nginx port-forward svc/ingress-nginx-controller 8080:80` |
| Mailpit web UI (captured order emails) | `kubectl -n karvan port-forward svc/mailpit 8025:8025` |
| RabbitMQ management UI (`karvan` / `karvan_local_pw`) | `kubectl -n karvan port-forward svc/rabbitmq 15672:15672` |
| Grafana / Prometheus / Alertmanager | `kubectl -n karvan port-forward svc/grafana 3000:3000` (also `svc/prometheus 9090:9090`, `svc/alertmanager 9093:9093`); sign in to Grafana with `admin` and the `GRAFANA_PASSWORD` value from `secret.yaml` (`karvan_grafana` in the demo), or use anonymous Viewer |
| Service docs | `kubectl -n karvan port-forward svc/user-service 8001:8001`, then open `/docs`; same pattern for the others |

The monitoring Services above come from the monitoring manifests appended to this kustomization; the Grafana administrator password is configured there (`GRAFANA_PASSWORD`).

If the ingress controller's `LoadBalancer` service has no external address on Docker Desktop or kind, that is expected: the controller Pod is running and the port-forward still works. On Docker Desktop you can also point `karvan.local` at `127.0.0.1` in your hosts file and use the LoadBalancer address directly once it is assigned.

## Configuration

- **Images.** `kustomization.yaml` pins the six local images with `newName`/`newTag`. Build them with `scripts/k8s-deploy.sh` or `docker build -t karvan/<service>:1.0.0 -f <dockerfile> .` from the repository root. Re-running the deploy script rebuilds the images and restarts the application Deployments so the new build is actually picked up; with `SKIP_BUILD=1` it only re-applies manifests and waits.
- **Demo credentials.** `secret.yaml` holds the local demo values from `.env.example`: database and RabbitMQ password `karvan_local_pw`, the JWT secret, and `ADMIN_PASSWORD=KarvanAdmin!2026`. They are committed so a fresh cluster works out of the box and are not production secrets. Replace all four values before exposing anything; because the Deployment URLs interpolate the passwords, changed passwords must be URL-safe, or put full URLs into the Secret instead.
- **Shared settings.** `configmap.yaml` holds `JWT_ISSUER=karvan-user-service` (user-service signs tokens with it; every other service verifies with the same value), `ADMIN_EMAIL=admin@karvan.store` and `LOG_LEVEL=INFO`.
- **Per-service settings.** Database names, service URLs, outbox, retry, circuit-breaker, shipping and SMTP settings are set as plain `env` entries in each Deployment. They are the values from the assignment contract; see the env list of `order-service.yaml` for the full set.
- **Scaling.** For example `kubectl -n karvan scale deployment/user-service --replicas=3`. Keep `order-service` at one replica until the outbox publisher uses row-level locking. If you change replicas in the manifests, update the `replicas` field in the corresponding Deployment file.

## Data and persistence

Each StatefulSet creates a PVC named `data-<workload>-0` (for example `data-user-db-0`), 1Gi, `ReadWriteOnce`, from the default StorageClass. If pods stay `Pending` with an unbound PVC, check that the cluster has a default StorageClass (`kubectl get storageclass`) and that its provisioner is healthy. Stateful data survives Pod and StatefulSet restarts; it does not survive deleting the namespace (see below). Mailpit has no PVC.

## Teardown

```bash
./scripts/k8s-teardown.sh          # removes the karvan namespace and everything in it
./scripts/k8s-teardown.sh --all    # also removes the ingress-nginx controller
```

The default run executes `kubectl delete -k infra/k8s`. The kustomization owns the `karvan` Namespace, so this removes the whole namespace, including the StatefulSet PVCs and the monitoring resources that live there. It does not touch other namespaces. `--all` also deletes the ingress-nginx namespace, its cluster-scoped RBAC, the `nginx` IngressClass and the admission webhook that `k8s-deploy.sh` installed; only use it on a cluster where that controller is not shared. Pass `--help` to either script for the full usage. `kubectl delete -k infra/k8s` on its own does the same as the default script run.

## CI/CD

`.github/workflows/ci.yml` runs on pull requests, pushes to `main` and manual dispatch:

| Job | What it does |
| --- | --- |
| `test` | Python 3.12, `pip install -r requirements-dev.txt`, `python -m pytest -m "not integration"`. No external services needed. |
| `compose-integration` | `docker compose up -d --build --wait --wait-timeout 900`, runs `tests/integration` with the `integration` marker, then `scripts/smoke_test.py --base-url http://localhost:8080`. Compose logs are uploaded as an artifact on failure; `docker compose down -v` always runs. |
| `build-and-push` | Matrix over the six images (`services/<service>/Dockerfile`, `gateway/Dockerfile`). Builds on every trigger; logs in to GHCR and pushes on pushes to `main` and on `workflow_dispatch`, not on pull requests. Tags: `ghcr.io/<owner>/karvan-<service>:<commit-sha>` and `:latest`. Permissions: `contents: read`, `packages: write`. |
| `k8s-smoke` | Creates a kind cluster, installs the same pinned ingress-nginx, builds and loads the six local images, runs `SKIP_BUILD=1 bash scripts/k8s-deploy.sh`, port-forwards the ingress on 8080 and runs the smoke test. On failure it uploads pod descriptions, events, logs and the port-forward log. |
| `deploy-remote` | Optional continuous deployment on pushes to `main`, gated by the `production` environment. Skipped with a notice when the `KUBE_CONFIG` secret is absent. |

### Optional remote deployment

`deploy-remote` runs only for `push` events on `main`. Add a repository secret `KUBE_CONFIG` containing a base64-encoded kubeconfig (raw YAML is also accepted) for the target cluster. The job copies `infra/k8s`, retags the six images with `kustomize edit set image` to the GHCR names for that commit, and applies the overlay. It prints the pods and waits for rollout with the same timeouts as the local script.

The target cluster is expected to be ready for the stack: a default StorageClass, ingress-nginx installed (with the `karvan.local` host pointing at it, and TLS added for a real deployment), and the monitoring prerequisites if you keep that add-on in the kustomization. The job creates a `ghcr-pull` docker-registry secret in namespace `karvan` from `GITHUB_TOKEN` and adds it to the namespace's `default` ServiceAccount, so the GHCR images can be pulled while the packages are private. If you make the packages public, the secret is harmless. `workflow_dispatch` builds and pushes images but does not deploy remotely; use the local script or `kubectl` for that.

The `compose-integration` job copies `.env.example` to `.env` before starting Compose. No workflow job needs optional secrets other than `KUBE_CONFIG`; GHCR authentication uses the automatic `GITHUB_TOKEN`.

## Files

```
infra/k8s/
  kustomization.yaml        namespace, shared labels, resources, image tags
  namespace.yaml            namespace karvan
  secret.yaml               karvan-secrets (local demo credentials)
  configmap.yaml            karvan-config (JWT_ISSUER, ADMIN_EMAIL, LOG_LEVEL)
  *-db.yaml, rabbitmq.yaml  StatefulSet + Service per data store, with probes and 1Gi PVCs
  monitoring-targets.yaml   five headless Services that expose every Pod IP to Prometheus DNS discovery
  monitoring.yaml           generated Prometheus, Alertmanager and Grafana configuration, workloads and PVC
  mailpit.yaml              ephemeral mail catcher (SMTP 1025, HTTP 8025)
  *-service.yaml, gateway.yaml  Deployment + Service per application, with probes, resources and security context
  ingress.yaml              nginx Ingress for karvan.local
```

Application Pods run as non-root (uid 10001, gateway uid 101), with `allowPrivilegeEscalation: false`, all Linux capabilities dropped and the `RuntimeDefault` seccomp profile. Database and broker pods use the upstream images' own users and entrypoints, so no non-root setting is forced on them. Read-only root filesystems are not enabled. TLS is intentionally omitted on the local Ingress; terminate TLS at the Ingress and redirect HTTP in a real environment.

## Scripts

| Script | Purpose |
| --- | --- |
| `scripts/k8s-deploy.sh` | Build, install ingress-nginx if missing, apply, wait. No port-forward. Supports `SKIP_BUILD=1`. |
| `scripts/deploy-local.sh` | `k8s-deploy.sh` plus a background ingress port-forward on 8080 and Ctrl-C cleanup. |
| `scripts/k8s-teardown.sh` | Delete the Karvan stack; `--all` also removes ingress-nginx. |

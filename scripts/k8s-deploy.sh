#!/usr/bin/env bash
# Build Karvan's images and deploy the stack in infra/k8s to the current context.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

NAMESPACE="karvan"
INGRESS_NAMESPACE="ingress-nginx"
INGRESS_VERSION="${INGRESS_NGINX_VERSION:-controller-v1.15.1}"
INGRESS_MANIFEST="${INGRESS_MANIFEST:-https://raw.githubusercontent.com/kubernetes/ingress-nginx/${INGRESS_VERSION}/deploy/static/provider/cloud/deploy.yaml}"
INGRESS_TIMEOUT="${INGRESS_TIMEOUT:-300s}"
STATE_TIMEOUT="${STATE_TIMEOUT:-600s}"
APP_TIMEOUT="${APP_TIMEOUT:-300s}"

APP_IMAGES=(user-service product-service order-service payment-service notification-service gateway)
APP_WORKLOADS=(user-service product-service order-service payment-service notification-service gateway)
MONITORING_WORKLOADS=(prometheus alertmanager grafana)
STATE_WORKLOADS=(user-db order-db payment-db notification-db product-db rabbitmq)

log() { printf '[karvan] %s\n' "$*"; }
die() { printf '[karvan] error: %s\n' "$*" >&2; exit 1; }

usage() {
  cat <<'EOF'
Usage: scripts/k8s-deploy.sh

Builds the six Karvan images, installs ingress-nginx when its controller is
missing, applies infra/k8s with kubectl, and waits for every workload to
become ready.

Environment:
  SKIP_BUILD=1                Reuse images that are already available to the cluster.
  INGRESS_NGINX_VERSION=...   ingress-nginx release tag (default controller-v1.15.1).
  INGRESS_MANIFEST=...        Override the ingress-nginx deploy manifest URL.
  INGRESS_TIMEOUT=300s        Rollout timeout for the ingress controller.
  STATE_TIMEOUT=600s          Rollout timeout for each database and RabbitMQ.
  APP_TIMEOUT=300s            Rollout timeout for each application Deployment.

After it finishes, forward the ingress from another terminal:
  kubectl -n ingress-nginx port-forward svc/ingress-nginx-controller 8080:80
  curl -H 'Host: karvan.local' http://localhost:8080/health

Or use scripts/deploy-local.sh to deploy and keep that port-forward running.
EOF
}

case "${1:-}" in
  -h|--help) usage; exit 0 ;;
  "") ;;
  *) die "unknown argument: $1 (try --help)" ;;
esac

command -v kubectl >/dev/null 2>&1 || die "kubectl is required"
kubectl cluster-info >/dev/null 2>&1 || die "cannot reach a Kubernetes cluster; check 'kubectl config current-context'"
log "Using Kubernetes context: $(kubectl config current-context 2>/dev/null || echo unknown)"

cd "${REPO_ROOT}"

built_images=0
if [[ "${SKIP_BUILD:-0}" == "1" ]]; then
  log "Skipping image build (SKIP_BUILD=1)"
else
  command -v docker >/dev/null 2>&1 || die "docker is required to build images; set SKIP_BUILD=1 to reuse existing ones"
  for service in "${APP_IMAGES[@]}"; do
    if [[ "${service}" == "gateway" ]]; then
      dockerfile="gateway/Dockerfile"
    else
      dockerfile="services/${service}/Dockerfile"
    fi
    log "Building karvan/${service}:1.0.0 from ${dockerfile}"
    docker build -t "karvan/${service}:1.0.0" -f "${dockerfile}" .
  done
  built_images=1
fi

if kubectl -n "${INGRESS_NAMESPACE}" get deployment ingress-nginx-controller >/dev/null 2>&1; then
  log "ingress-nginx controller found in namespace ${INGRESS_NAMESPACE}; reusing it"
else
  log "Installing ingress-nginx ${INGRESS_VERSION}"
  kubectl apply -f "${INGRESS_MANIFEST}"
fi
log "Waiting for the ingress-nginx controller rollout"
kubectl -n "${INGRESS_NAMESPACE}" rollout status deployment/ingress-nginx-controller --timeout="${INGRESS_TIMEOUT}"

log "Applying Karvan manifests from infra/k8s"
kubectl apply -k "${REPO_ROOT}/infra/k8s"

for workload in "${STATE_WORKLOADS[@]}"; do
  log "Waiting for statefulset/${workload}"
  kubectl -n "${NAMESPACE}" rollout status "statefulset/${workload}" --timeout="${STATE_TIMEOUT}"
done

if [[ "${built_images}" == "1" ]]; then
  log "Restarting application Deployments so they pick up the freshly built images"
  for workload in "${APP_WORKLOADS[@]}"; do
    kubectl -n "${NAMESPACE}" rollout restart "deployment/${workload}" >/dev/null
  done
fi

for workload in "${APP_WORKLOADS[@]}"; do
  log "Waiting for deployment/${workload}"
  kubectl -n "${NAMESPACE}" rollout status "deployment/${workload}" --timeout="${APP_TIMEOUT}"
done

for workload in "${MONITORING_WORKLOADS[@]}"; do
  log "Waiting for deployment/${workload}"
  kubectl -n "${NAMESPACE}" rollout status "deployment/${workload}" --timeout="${APP_TIMEOUT}"
done

echo
log "Pods in namespace ${NAMESPACE}:"
kubectl -n "${NAMESPACE}" get pods -o wide
echo
log "Ingress:"
kubectl -n "${NAMESPACE}" get ingress
log "Ingress controller service:"
kubectl -n "${INGRESS_NAMESPACE}" get service ingress-nginx-controller

cat <<EOF

Karvan is deployed. Start the ingress port-forward from another terminal:

  kubectl -n ${INGRESS_NAMESPACE} port-forward svc/ingress-nginx-controller 8080:80

Then send the Host header that the Ingress matches:

  curl -H 'Host: karvan.local' http://localhost:8080/health
  curl -H 'Host: karvan.local' http://localhost:8080/api/products

Demo administrator: admin@karvan.store (password in infra/k8s/secret.yaml)

Other UIs (each needs its own port-forward):
EOF
if kubectl -n "${NAMESPACE}" get service grafana >/dev/null 2>&1; then
  printf '  Grafana:   kubectl -n %s port-forward svc/grafana 3000:3000\n' "${NAMESPACE}"
  printf '  Prometheus: kubectl -n %s port-forward svc/prometheus 9090:9090\n' "${NAMESPACE}"
  printf '  Alertmanager: kubectl -n %s port-forward svc/alertmanager 9093:9093\n' "${NAMESPACE}"
fi
cat <<EOF
  Mailpit:   kubectl -n ${NAMESPACE} port-forward svc/mailpit 8025:8025
  RabbitMQ:  kubectl -n ${NAMESPACE} port-forward svc/rabbitmq 15672:15672

Tear down with ./scripts/k8s-teardown.sh (add --all to remove ingress-nginx too).
EOF

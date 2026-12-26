#!/usr/bin/env bash
# Remove the Karvan stack from the current Kubernetes context.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

NAMESPACE="karvan"
INGRESS_NAMESPACE="ingress-nginx"
INGRESS_VERSION="${INGRESS_NGINX_VERSION:-controller-v1.15.1}"
INGRESS_MANIFEST="${INGRESS_MANIFEST:-https://raw.githubusercontent.com/kubernetes/ingress-nginx/${INGRESS_VERSION}/deploy/static/provider/cloud/deploy.yaml}"
REMOVE_INGRESS=0

log() { printf '[karvan] %s\n' "$*"; }
die() { printf '[karvan] error: %s\n' "$*" >&2; exit 1; }

usage() {
  cat <<'EOF'
Usage: scripts/k8s-teardown.sh [--all]

Removes the resources rendered by infra/k8s from the current kubectl context.
The kustomization owns the karvan Namespace, so this deletes the whole
namespace: application pods, databases, PersistentVolumeClaims and anything
else that was put into namespace karvan (including monitoring if it lives
there). No other namespace is touched by default.

Options:
  --all       Also remove the ingress-nginx controller installed by
              scripts/k8s-deploy.sh: its namespace, RBAC, IngressClass
              "nginx" and the admission webhook. Only use this on a cluster
              where that controller is not shared with other applications.
  -h, --help  Show this message.

Environment:
  INGRESS_NGINX_VERSION  Release tag used to locate the ingress-nginx
                         manifest for --all (default controller-v1.15.1).
EOF
}

case "${1:-}" in
  -h|--help) usage; exit 0 ;;
  --all) REMOVE_INGRESS=1 ;;
  "") ;;
  *) die "unknown argument: $1 (try --help)" ;;
esac
if [[ $# -gt 1 ]]; then
  die "too many arguments (try --help)"
fi

command -v kubectl >/dev/null 2>&1 || die "kubectl is required"
kubectl cluster-info >/dev/null 2>&1 || die "cannot reach a Kubernetes cluster; check 'kubectl config current-context'"
log "Using Kubernetes context: $(kubectl config current-context 2>/dev/null || echo unknown)"

log "Deleting the resources from infra/k8s (namespace ${NAMESPACE} and everything in it, including PVCs)"
kubectl delete -k "${REPO_ROOT}/infra/k8s" --ignore-not-found=true --wait=true

if [[ "${REMOVE_INGRESS}" == "1" ]]; then
  log "Removing ingress-nginx ${INGRESS_VERSION}: namespace ${INGRESS_NAMESPACE}, RBAC, IngressClass and admission webhook"
  if ! kubectl delete -f "${INGRESS_MANIFEST}" --ignore-not-found=true --wait=true; then
    log "Manifest-based cleanup failed (offline?); deleting the namespace and known cluster-scoped objects directly"
    kubectl delete namespace "${INGRESS_NAMESPACE}" --ignore-not-found=true --wait=true
    kubectl delete ingressclass nginx --ignore-not-found=true
    kubectl delete validatingwebhookconfiguration ingress-nginx-admission --ignore-not-found=true
    kubectl delete clusterrole ingress-nginx ingress-nginx-admission --ignore-not-found=true
    kubectl delete clusterrolebinding ingress-nginx ingress-nginx-admission --ignore-not-found=true
  fi
fi

if [[ "${REMOVE_INGRESS}" == "1" ]]; then
  log "Done. Karvan and ingress-nginx were removed from this context."
else
  log "Done. Karvan was removed; ingress-nginx is still installed (pass --all to remove it too)."
fi

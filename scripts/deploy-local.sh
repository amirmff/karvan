#!/usr/bin/env bash
# Local demo wrapper: deploy with k8s-deploy.sh and keep the ingress port-forward on :8080.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PORT="${KARVAN_INGRESS_PORT:-8080}"
PF_LOG="${TMPDIR:-/tmp}/karvan-ingress-${PORT}.log"
PF_PID=""

log() { printf '[karvan] %s\n' "$*"; }
die() { printf '[karvan] error: %s\n' "$*" >&2; exit 1; }

usage() {
  cat <<'EOF'
Usage: scripts/deploy-local.sh [--help]

Builds the images, installs ingress-nginx if needed, deploys infra/k8s and
then runs this in the background:

  kubectl -n ingress-nginx port-forward svc/ingress-nginx-controller 8080:80

Keep this terminal open: Ctrl-C stops the port-forward, the deployment stays
in the cluster. API calls must send the Host header that the Ingress matches:

  curl -H 'Host: karvan.local' http://localhost:8080/health

Docker Compose publishes its gateway on the same port 8080, so stop the
Compose stack first (docker compose down). Set KARVAN_INGRESS_PORT to use a
different local port. Environment variables accepted by scripts/k8s-deploy.sh
(SKIP_BUILD, INGRESS_TIMEOUT, STATE_TIMEOUT, APP_TIMEOUT) are passed through.
EOF
}

case "${1:-}" in
  -h|--help) usage; exit 0 ;;
  "") ;;
  *) die "unknown argument: $1 (try --help)" ;;
esac

command -v kubectl >/dev/null 2>&1 || die "kubectl is required"
bash "${SCRIPT_DIR}/k8s-deploy.sh"

cleanup() {
  if [[ -n "${PF_PID}" ]] && kill -0 "${PF_PID}" 2>/dev/null; then
    log "Stopping ingress port-forward (pid ${PF_PID})"
    kill "${PF_PID}" 2>/dev/null || true
    wait "${PF_PID}" 2>/dev/null || true
  fi
}
trap cleanup EXIT
trap 'exit 130' INT TERM

# An HTTP listener already on this port is usually the Docker Compose gateway.
if command -v curl >/dev/null 2>&1 && curl -s -o /dev/null --max-time 2 "http://127.0.0.1:${PORT}/"; then
  die "something is already serving HTTP on 127.0.0.1:${PORT} (the Docker Compose gateway also uses 8080). Stop it with 'docker compose down' or choose another port with KARVAN_INGRESS_PORT."
fi

log "Starting ingress port-forward on 127.0.0.1:${PORT} -> svc/ingress-nginx-controller:80"
: > "${PF_LOG}"
kubectl -n ingress-nginx port-forward svc/ingress-nginx-controller "${PORT}:80" >"${PF_LOG}" 2>&1 &
PF_PID=$!
sleep 2
if ! kill -0 "${PF_PID}" 2>/dev/null; then
  cat "${PF_LOG}" >&2 || true
  PF_PID=""
  die "the port-forward exited; port ${PORT} may already be in use (Docker Compose publishes 8080 as well)."
fi

ready=0
if command -v curl >/dev/null 2>&1; then
  for ((attempt = 1; attempt <= 30; attempt++)); do
    if curl -fsS -H 'Host: karvan.local' --max-time 2 "http://127.0.0.1:${PORT}/health" >/dev/null 2>&1; then
      ready=1
      break
    fi
    if ! kill -0 "${PF_PID}" 2>/dev/null; then
      cat "${PF_LOG}" >&2 || true
      PF_PID=""
      die "the port-forward stopped unexpectedly; see ${PF_LOG}"
    fi
    sleep 1
  done
fi
if [[ "${ready}" == "1" ]]; then
  log "Ingress is answering on http://127.0.0.1:${PORT} (Host: karvan.local)"
elif command -v curl >/dev/null 2>&1; then
  log "Warning: the ingress did not answer within 30s; the port-forward is still running. Check 'kubectl -n karvan get ingress' and 'kubectl -n ingress-nginx get pods'."
fi

cat <<EOF

Karvan is available at http://127.0.0.1:${PORT} (send Host: karvan.local)

  curl -H 'Host: karvan.local' http://127.0.0.1:${PORT}/health
  curl -H 'Host: karvan.local' http://127.0.0.1:${PORT}/api/products

Demo administrator: admin@karvan.store (password in infra/k8s/secret.yaml)
Mailpit web UI:     kubectl -n karvan port-forward svc/mailpit 8025:8025
Port-forward log:   ${PF_LOG}
EOF
if kubectl -n karvan get service grafana >/dev/null 2>&1; then
  printf 'Grafana:            kubectl -n karvan port-forward svc/grafana 3000:3000\n'
fi
cat <<EOF

The ingress port-forward is running in the background (PID ${PF_PID}). Keep this
terminal open; Ctrl-C stops the port-forward but leaves the deployment in place.
Tear everything down later with ./scripts/k8s-teardown.sh.
Do not start Docker Compose at the same time: its gateway also binds port 8080.
EOF

wait "${PF_PID}"

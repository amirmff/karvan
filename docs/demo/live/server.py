#!/usr/bin/env python3
"""Local helper server for the live Kubernetes capture (docs/demo/live).

Serves the capture pages and a `/api/live` endpoint that runs the checks at request
time against the running cluster and the expected port-forwards:

    kubectl -n ingress-nginx port-forward svc/ingress-nginx-controller 8080:80
    kubectl -n karvan port-forward svc/prometheus 9090:9090
    kubectl -n karvan port-forward svc/grafana 3000:3000

Usage: python docs/demo/live/server.py [--port 8081]
Open http://127.0.0.1:8081/terminal.html or capture it with scripts/record_k8s_live.py.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import urllib.request
from datetime import datetime, timezone
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
INGRESS = os.environ.get("KARVAN_INGRESS", "http://127.0.0.1:8080")
PROMETHEUS = os.environ.get("KARVAN_PROMETHEUS", "http://127.0.0.1:9090")
HOST = os.environ.get("KARVAN_HOST", "karvan.local")


def _kubectl(*args: str) -> str:
    result = subprocess.run(
        ["kubectl", *args], capture_output=True, text=True, timeout=25, check=True
    )
    return result.stdout


def _age(created: str | None) -> str:
    if not created:
        return "?"
    then = datetime.fromisoformat(created.replace("Z", "+00:00"))
    minutes = max(0, int((datetime.now(timezone.utc) - then).total_seconds() // 60))
    if minutes < 60:
        return f"{minutes}m"
    hours = minutes // 60
    if hours < 48:
        return f"{hours}h"
    return f"{hours // 24}d"


def _pods(namespace: str) -> list[dict]:
    data = json.loads(_kubectl("get", "pods", "-n", namespace, "-o", "json"))
    rows = []
    for item in data.get("items", []):
        spec = item.get("spec", {})
        status = item.get("status", {})
        states = status.get("containerStatuses", []) or []
        total = len(spec.get("containers", [])) or len(states)
        ready = sum(1 for state in states if state.get("ready"))
        rows.append(
            {
                "name": item["metadata"]["name"],
                "ready": f"{ready}/{total}",
                "status": status.get("phase", "Unknown"),
                "restarts": sum(int(state.get("restartCount", 0)) for state in states),
                "age": _age(item["metadata"].get("creationTimestamp")),
            }
        )
    rows.sort(key=lambda row: row["name"])
    return rows


def _http_json(url: str, host_header: str | None = None) -> tuple[int, dict | list]:
    headers = {"Accept": "application/json"}
    if host_header:
        headers["Host"] = host_header
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=12) as response:
        return response.status, json.loads(response.read().decode("utf-8"))


def live_snapshot() -> dict:
    snapshot: dict = {
        "captured_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "captured_local": datetime.now().astimezone().isoformat(timespec="seconds"),
        "host": HOST,
        "errors": [],
    }
    try:
        snapshot["pods"] = _pods("karvan")
        snapshot["ingress_pods"] = _pods("ingress-nginx")
    except Exception as exc:  # noqa: BLE001 - shown in the capture page
        snapshot["pods"] = []
        snapshot["ingress_pods"] = []
        snapshot["errors"].append(f"kubectl: {exc}")
    try:
        status, health = _http_json(f"{INGRESS}/health", HOST)
        snapshot["health"] = {"http": status, "body": health}
    except Exception as exc:  # noqa: BLE001
        snapshot["health"] = {"http": None, "error": str(exc)}
        snapshot["errors"].append(f"gateway health: {exc}")
    try:
        status, payload = _http_json(f"{INGRESS}/api/products?limit=3", HOST)
        items = payload.get("items", []) if isinstance(payload, dict) else []
        snapshot["products"] = {
            "http": status,
            "total": payload.get("total") if isinstance(payload, dict) else None,
            "pages": payload.get("pages") if isinstance(payload, dict) else None,
            "items": [
                {
                    "name": item.get("name"),
                    "price": f"${item.get('price_cents', 0) / 100:.0f}",
                }
                for item in items
            ],
        }
    except Exception as exc:  # noqa: BLE001
        snapshot["products"] = {"error": str(exc)}
        snapshot["errors"].append(f"products: {exc}")
    try:
        status, payload = _http_json(f"{PROMETHEUS}/api/v1/targets")
        active = payload.get("data", {}).get("activeTargets", []) if isinstance(payload, dict) else []
        snapshot["targets"] = {
            "http": status,
            "active": len(active),
            "up": sum(1 for target in active if target.get("health") == "up"),
            "jobs": len({target.get("labels", {}).get("job") for target in active}),
        }
    except Exception as exc:  # noqa: BLE001
        snapshot["targets"] = {"error": str(exc)}
        snapshot["errors"].append(f"prometheus targets: {exc}")
    return snapshot


class Handler(SimpleHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - http.server API
        if self.path.split("?")[0] == "/api/live":
            payload = json.dumps(live_snapshot(), ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        super().do_GET()

    def log_message(self, fmt, *args):  # quiet unless something is wrong
        if "404" in str(args):
            super().log_message(fmt, *args)


def main() -> None:
    parser = argparse.ArgumentParser(description="Live capture helper server")
    parser.add_argument("--port", type=int, default=8081)
    args = parser.parse_args()
    handler = partial(Handler, directory=str(HERE))
    server = ThreadingHTTPServer(("127.0.0.1", args.port), handler)
    print(f"live capture server: http://127.0.0.1:{args.port}/terminal.html")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()

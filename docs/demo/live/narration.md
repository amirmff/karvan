# Live Kubernetes capture — narration

A short supplementary screen recording from the running cluster, recorded on 27 December
2026. Five sections; the clips in `narration/` are mixed in section order.

1. **Title** — This is a live capture of Karvan, running on Docker Desktop Kubernetes,
   recorded on 27 December 2026.
2. **Terminal** — The Karvan namespace has 19 pods, all Running, plus the ingress controller.
   Through the ingress, the gateway answers healthy, and the catalog returns products from
   MongoDB.
3. **Targets** — Prometheus sees all eight service targets up, one for each replica.
4. **Grafana** — Grafana reads the same Prometheus. All five services are up, and a short live
   checkout run is moving the request and order panels.
5. **Closing** — That's the stack on Kubernetes: pods Running, the API answering, targets
   up, and telemetry live.

The section lengths (seconds) are 9.0, 12.8, 6.0, 9.4 and 7.0, for a total of 44.2 s.

# Load test

`checkout.js` is a k6 scenario for the gateway. Each virtual user registers once,
then mixes catalog browsing (62%), checkout (28%) and order history (10%) for
the duration of the test. Orders use the `tok_success` test token.

Run it against Docker Compose:

```bash
k6 run loadtest/checkout.js --summary-export=loadtest/results/summary.json
```

Against the Kubernetes stack, forward the ingress controller to the same port first:

```bash
kubectl -n ingress-nginx port-forward svc/ingress-nginx-controller 8080:80
k6 run loadtest/checkout.js --summary-export=loadtest/results/summary.json
```

Configuration through environment variables:

| Variable | Default | Purpose |
| --- | --- | --- |
| `KARVAN_BASE_URL` | `http://localhost:8080` | Gateway or ingress address |
| `KARVAN_HOST` | `karvan.local` | Host header used by the ingress rule |
| `VUS` | `30` | Peak virtual users |
| `RAMP_UP` / `HOLD` / `RAMP_DOWN` | `20s` / `90s` / `15s` | Load profile |

The thresholds in `checkout.js` cover check success, failed requests, browser and
checkout latency, and successful payments. If the service cannot meet them on this
machine the test fails on purpose; the recorded run and its numbers are in
`loadtest/results/`.

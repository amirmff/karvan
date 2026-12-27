# Karvan walkthrough — narration

The 2 min 13 s walkthrough is split into eight scenes. Each scene's voice clip is in
`narration/`; `timeline.json` records the scene durations and the offset of each clip.
Total duration is 133.0 s at 24 fps.

1. **Title**
   Karvan is a five-service e-commerce platform: accounts, catalog, orders, payments and
   notifications. This walkthrough shows how it fits together, and what the tests showed.

2. **Architecture**
   All traffic enters through one NGINX gateway. Each service owns its data: four PostgreSQL
   databases and a MongoDB catalog. Order orchestrates checkout, Notification consumes
   RabbitMQ events, and an outbox makes delivery reliable.

3. **Checkout**
   At checkout, Order validates the cart with Product, records a pending order, and calls
   Payment with an idempotency key derived from the order ID. One transaction then commits
   the paid order and its outbox event. If payment times out, a retry gets the same payment
   back: one order, one payment, one email.

4. **Verification**
   The unit suite has 310 tests and needs no containers. Eight integration tests run on
   Compose, and the same eight on Kubernetes, including a circuit-breaker recovery. A smoke
   test walks the main journey through the gateway on both.

5. **Load test**
   The load test ran 30 virtual shoppers for just over two minutes. It completed 5,767
   iterations and 5,799 HTTP requests. 99.93 percent of checkouts were paid; overall p95 was
   712 milliseconds, inside the 800 millisecond budget. One request failed, at transport
   level, with no 5xx recorded.

6. **Observability**
   Grafana showed all five services up, with Prometheus scraping all eight targets. The load
   also exposed a real limit: the outbox backlog crossed its threshold, the alert fired, and
   resolved as it drained. Both emails landed in Mailpit.

7. **Runtimes**
   The same contracts run on two runtimes. Compose starts sixteen containers for local
   development. Kubernetes adds probes, rolling updates and replicas, from a Kustomize build
   of 47 objects. On GitHub Actions, unit tests, Compose integration, six image builds and
   the kind smoke all passed.

8. **Deliverables**
   That's Karvan: five services, one checkout, tested end to end. The final report, system
   design, API reference and evidence are included with the submission.

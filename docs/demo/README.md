# Karvan walkthrough videos

Two videos accompany the written deliverables:

- [`Karvan_Demo.mp4`](Karvan_Demo.mp4) — a 2 min 13 s narrated walkthrough (1280 × 720, 24 fps,
  H.264/AAC, under 7 MiB).
- [`Karvan_Kubernetes_Live.mp4`](Karvan_Kubernetes_Live.mp4) — a 44 s live screen recording
  from the running Kubernetes cluster (1280 × 720, 30 fps, H.264/AAC, 3.4 MiB).

## Main walkthrough

The main walkthrough is an edited presentation built from the same captured evidence as
the report, not a screen recording of a live session. Every number comes from the runs
preserved in [`../screenshots/`](../screenshots/) and
[`../../loadtest/results/`](../../loadtest/results/): the unit and integration outputs,
the k6 summary and chart, the Prometheus samples behind the chart, the Grafana dashboard
captured during the load window, the Alertmanager resolution email, and the live
Kubernetes state captured after the environment restart.

### Scenes

| # | Scene | Length | What it shows |
| --- | --- | --- | --- |
| 1 | Title | 0:11 | The five services and the project framing |
| 2 | Architecture | 0:16 | Gateway, five services, owned stores, synchronous checkout and the outbox event path |
| 3 | Checkout | 0:19 | Five steps of checkout, the idempotency key, `tok_timeout` retry and the recorded smoke-test lines |
| 4 | Verification | 0:16 | 310 unit tests, 8 Compose integration tests, 8 Kubernetes integration tests and smoke on both |
| 5 | Load test | 0:26 | The k6 throughput and latency chart, headline numbers, and the one transport-level failure |
| 6 | Observability | 0:15 | The Grafana window, 5/5 services, 8/8 scrape targets, 10 alert rules and the outbox alert lifecycle |
| 7 | Runtimes | 0:19 | Compose vs Kubernetes, the live pod re-check, and the GitHub Actions run on GitHub-hosted runners |
| 8 | Deliverables | 0:10 | The report, design document, API reference and evidence, with author and instructor |

### Files

- `walkthrough.html` — the seekable 1280 × 720 scene deck. `window.__configure(durations)`
  and `window.__seek(seconds)` draw any instant deterministically; open it directly in a
  browser for a static preview.
- `timeline.json` — scene durations, fps, lead-in and the narration clip for each scene.
- `narration.md` — the spoken script.
- `narration/s1.mp3` … `s8.mp3` — the voice clips mixed under the video in scene order.
- `Karvan_Demo.mp4` — the finished video; `Karvan_Demo_poster.png` is its title frame.

### Rebuilding

From the repository root:

```bash
python scripts/build_demo_video.py                # frames, narration mix, H.264 encode
python scripts/build_demo_video.py --stills out   # one QA PNG per scene
```

The builder needs `playwright` (in `requirements-dev.txt`), Chrome and `ffmpeg`/`ffprobe`
on `PATH`. The rendered frames go to a temporary directory unless `--frames-dir DIR` is
passed. Chrome is found at its default Windows path; set `KARVAN_CHROME` elsewhere.
The build takes a little over a minute on the workstation used for the assignment.

## Live Kubernetes capture

The supplementary clip is a real screen recording of the cluster after the environment
restart on 27 December 2026. It reads live data at capture time: it is not assembled from
the earlier load-run evidence.

It shows, in 44 seconds:

1. a title card;
2. a live terminal check — `kubectl get pods -n karvan` and the ingress-nginx pod,
   `curl` through the ingress for `/health` and `/api/products?limit=3`, and the
   Prometheus targets API;
3. the real Prometheus `/targets` page, eight targets up, scrolled through the five jobs;
4. the real Grafana dashboard with a short k6 burst (8 VUs) running, so the request, order
   and outbox panels move live;
5. a closing card with the values read at capture time: 20 pods Running, 8/8 targets up,
   16 products in MongoDB.

### Files

- `live/server.py` — helper server on `:8081` that runs `kubectl` and the HTTP checks for
  `/api/live` and serves the capture pages.
- `live/terminal.html` — the live terminal page shown in the clip.
- `live/card.html` — the title and closing cards; the closing numbers come from `/api/live`.
- `live/narration.md` and `live/narration/live1.mp3` … `live5.mp3` — the spoken script and clips.
- `live/last-snapshot.json` — the live snapshot captured for the recording.
- `Karvan_Kubernetes_Live.mp4` — the finished clip.

### Rebuilding

Start the stack on Docker Desktop Kubernetes, then forward the three services:

```bash
kubectl -n ingress-nginx port-forward svc/ingress-nginx-controller 8080:80
kubectl -n karvan port-forward svc/prometheus 9090:9090
kubectl -n karvan port-forward svc/grafana 3000:3000
```

Then run, from the repository root:

```bash
python scripts/record_k8s_live.py
```

The script starts the helper on `:8081` if it is not already running, records with Chrome,
starts a short k6 burst for the Grafana segment, mixes the narration clips and writes
`Karvan_Kubernetes_Live.mp4`. It needs Chrome, Playwright's ffmpeg (run
`python -m playwright install ffmpeg` once), `ffmpeg`/`ffprobe`, `k6` and `kubectl`. Set
`KARVAN_CHROME` or `KARVAN_K6` if those tools live elsewhere.

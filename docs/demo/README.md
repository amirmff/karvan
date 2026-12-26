# Karvan walkthrough video

[`Karvan_Demo.mp4`](Karvan_Demo.mp4) is a 2 min 13 s narrated walkthrough of the project:
1280 × 720, 24 fps, H.264 video with AAC audio, under 7 MiB.

It is an edited presentation built from the same captured evidence as the report, not a
screen recording of a live session. Every number comes from the runs preserved in
[`../screenshots/`](../screenshots/) and [`../../loadtest/results/`](../../loadtest/results/):
the unit and integration outputs, the k6 summary and chart, the Prometheus samples behind
the chart, the Grafana dashboard captured during the load window, and the Alertmanager
resolution email. The live Kubernetes state shown on the runtimes slide was captured with
`kubectl get pods` after the environment restart on 27 December 2026.

## Scenes

| # | Scene | Length | What it shows |
| --- | --- | --- | --- |
| 1 | Title | 0:11 | The five services and the project framing |
| 2 | Architecture | 0:16 | Gateway, five services, owned stores, synchronous checkout and the outbox event path |
| 3 | Checkout | 0:19 | Five steps of checkout, the idempotency key, `tok_timeout` retry and the recorded smoke-test lines |
| 4 | Verification | 0:16 | 310 unit tests, 8 Compose integration tests, 8 Kubernetes integration tests and smoke on both |
| 5 | Load test | 0:26 | The k6 throughput and latency chart, headline numbers, and the one transport-level failure |
| 6 | Observability | 0:15 | The Grafana window, 5/5 services, 8/8 scrape targets, 10 alert rules and the outbox alert lifecycle |
| 7 | Runtimes | 0:19 | Compose vs Kubernetes, the live pod re-check, and the GitHub Actions workflow (with its limits) |
| 8 | Deliverables | 0:10 | The report, design document, API reference and evidence, with author and instructor |

## Files

- `walkthrough.html` — the seekable 1280 × 720 scene deck. `window.__configure(durations)`
  and `window.__seek(seconds)` draw any instant deterministically; open it directly in a
  browser for a static preview.
- `timeline.json` — scene durations, fps, lead-in and the narration clip for each scene.
- `narration.md` — the spoken script.
- `narration/s1.mp3` … `s8.mp3` — the voice clips mixed under the video in scene order.
- `Karvan_Demo.mp4` — the finished video.

## Rebuilding

From the repository root:

```bash
python scripts/build_demo_video.py                # frames, narration mix, H.264 encode
python scripts/build_demo_video.py --stills out   # one QA PNG per scene
```

The builder needs `playwright` (in `requirements-dev.txt`), Chrome and `ffmpeg`/`ffprobe`
on `PATH`. The rendered frames go to a temporary directory unless `--frames-dir DIR` is
passed. Chrome is found at its default Windows path; set `KARVAN_CHROME` elsewhere.
The build takes a little over a minute on the workstation used for the assignment.

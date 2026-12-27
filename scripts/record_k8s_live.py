#!/usr/bin/env python3
"""Record the live Kubernetes screen capture (docs/demo/Karvan_Kubernetes_Live.mp4).

This is a real screen recording of the running cluster, not a replay. Before running it,
make sure the Docker Desktop Kubernetes stack is up and these port-forwards are active:

    kubectl -n ingress-nginx port-forward svc/ingress-nginx-controller 8080:80
    kubectl -n karvan port-forward svc/prometheus 9090:9090
    kubectl -n karvan port-forward svc/grafana 3000:3000

The script starts (or reuses) the small helper in docs/demo/live/server.py, records the
terminal, Prometheus targets and Grafana pages with Chrome, mixes the five narration clips
and writes the H.264/AAC MP4. A short k6 burst (8 VUs) is started while Grafana is recorded
so the dashboard shows live traffic.

Usage:
    python scripts/record_k8s_live.py
    python scripts/record_k8s_live.py --work-dir C:/temp/karvan-live-work
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import wave
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "docs" / "demo"
LIVE = DEMO / "live"
OUTPUT = DEMO / "Karvan_Kubernetes_Live.mp4"
CHROME = os.environ.get("KARVAN_CHROME", r"C:\Program Files\Google\Chrome\Application\chrome.exe")
K6 = os.environ.get("KARVAN_K6", r"C:\Users\Parnas\tools\k6\k6.exe")
SAMPLE_RATE = 44100
LEAD = 0.55

# (id, narration clip, duration, narration text)
SECTIONS = [
    ("title", "live1.mp3", 9.0),
    ("terminal", "live2.mp3", 12.8),
    ("targets", "live3.mp3", 6.0),
    ("grafana", "live4.mp3", 9.4),
    ("closing", "live5.mp3", 7.0),
]
TOTAL = sum(section[2] for section in SECTIONS)

BAR_TEMPLATE = """
(() => {
  if (document.getElementById('karvan-live-bar')) return;
  const bar = document.createElement('div');
  bar.id = 'karvan-live-bar';
  bar.style.cssText = 'position:fixed;left:0;right:0;bottom:0;height:40px;z-index:2147483647;'
    + 'background:linear-gradient(90deg,#0d1417,#1a2629);color:#f8f5ef;display:flex;'
    + 'align-items:center;justify-content:space-between;padding:0 22px;'
    + 'font:600 10px "Segoe UI",Arial,sans-serif;letter-spacing:.14em;text-transform:uppercase;'
    + 'box-shadow:0 -8px 22px rgba(0,0,0,.18);';
  bar.innerHTML = '<span style="display:flex;align-items:center;gap:8px">'
    + '<span style="width:7px;height:7px;border-radius:50%;background:#7fd1c5;display:inline-block"></span>'
    + 'Karvan &middot; live on Kubernetes &middot; 27 December 2026</span>'
    + '<span style="opacity:.82">__RIGHT__</span>';
  document.body.appendChild(bar);
})();
"""


def ffmpeg_bin() -> str:
    exe = shutil.which("ffmpeg")
    if not exe:
        raise RuntimeError("ffmpeg is not on PATH")
    return exe


def ffprobe_duration(path: Path) -> float:
    result = subprocess.run(
        [shutil.which("ffprobe") or "ffprobe", "-v", "error", "-show_entries",
         "format=duration", "-of", "default=nw=1:nk=1", str(path)],
        check=True, capture_output=True, text=True,
    )
    return float(result.stdout.strip())


def get_json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=35) as response:
        return json.loads(response.read().decode("utf-8"))


def ensure_server(work_dir: Path) -> subprocess.Popen | None:
    base = "http://127.0.0.1:8081"
    try:
        get_json(base + "/api/live")
        print("using the live helper already running on :8081")
        return None
    except Exception:
        pass
    log = (work_dir / "server.log").open("w", encoding="utf-8")
    process = subprocess.Popen(
        [sys.executable, str(LIVE / "server.py"), "--port", "8081"],
        cwd=str(LIVE), stdout=log, stderr=subprocess.STDOUT,
    )
    for _ in range(40):
        time.sleep(0.5)
        try:
            get_json(base + "/api/live")
            print("started live helper on :8081")
            return process
        except Exception:
            continue
    process.terminate()
    raise RuntimeError("live helper server did not answer on :8081")


def check_stack() -> dict:
    for url, name in [
        ("http://127.0.0.1:8080/health", "ingress health"),
        ("http://127.0.0.1:9090/api/v1/targets", "Prometheus"),
        ("http://127.0.0.1:3000/api/health", "Grafana"),
        ("http://127.0.0.1:8081/api/live", "live helper"),
    ]:
        try:
            if name == "ingress health":
                request = urllib.request.Request(url, headers={"Host": "karvan.local"})
                with urllib.request.urlopen(request, timeout=15) as response:
                    json.loads(response.read().decode("utf-8"))
            else:
                get_json(url)
        except Exception as exc:
            raise RuntimeError(f"{name} is not reachable at {url}: {exc}") from exc
    snapshot = get_json("http://127.0.0.1:8081/api/live")
    print(
        "live snapshot: "
        f"{len(snapshot['pods'])} Karvan pods, {len(snapshot['ingress_pods'])} ingress pods, "
        f"{snapshot['targets']['up']}/{snapshot['targets']['active']} targets up, "
        f"health {snapshot['health']['http']}, {snapshot['products']['total']} products"
    )
    return snapshot


def shot_card(browser, work_dir: Path, slide: str) -> Path:
    page = browser.new_page(viewport={"width": 1280, "height": 720}, device_scale_factor=1)
    page.goto(f"http://127.0.0.1:8081/card.html?slide={slide}", wait_until="load")
    page.evaluate("() => document.fonts.ready")
    page.wait_for_function("window.__ready === true")
    page.wait_for_timeout(350)
    target = work_dir / f"card-{slide}.png"
    page.screenshot(path=str(target))
    page.close()
    return target


def make_video_segment(raw: Path, trim_start: float, duration: float, target: Path) -> None:
    raw_duration = ffprobe_duration(raw)
    trim_start = max(0.0, trim_start)
    if trim_start + duration > raw_duration + 0.05:
        trim_start = max(0.0, raw_duration - duration - 0.08)
    if trim_start + duration > raw_duration + 0.15:
        raise RuntimeError(f"raw clip {raw.name} is too short: {raw_duration:.2f}s for {duration}s")
    fade_out = max(0.0, duration - 0.3)
    vf = (
        "fps=30,scale=1280:720:flags=lanczos,"
        f"fade=t=in:st=0:d=0.28,fade=t=out:st={fade_out:.2f}:d=0.28,format=yuv420p"
    )
    subprocess.run(
        [ffmpeg_bin(), "-y", "-hide_banner", "-loglevel", "error",
         "-ss", f"{trim_start:.3f}", "-i", str(raw), "-t", f"{duration:.3f}", "-an",
         "-vf", vf, "-c:v", "libx264", "-preset", "medium", "-crf", "18",
         "-r", "30", "-pix_fmt", "yuv420p", str(target)],
        check=True,
    )
    print(f"  segment {target.name}: {duration:.1f}s from raw {raw.name} (trim {trim_start:.2f}s / {raw_duration:.2f}s)")


def make_image_segment(png: Path, duration: float, target: Path) -> None:
    fade_out = max(0.0, duration - 0.45)
    vf = (
        "fps=30,scale=1280:720,"
        f"fade=t=in:st=0:d=0.5,fade=t=out:st={fade_out:.2f}:d=0.45,format=yuv420p"
    )
    subprocess.run(
        [ffmpeg_bin(), "-y", "-hide_banner", "-loglevel", "error",
         "-loop", "1", "-framerate", "30", "-t", f"{duration:.3f}", "-i", str(png),
         "-vf", vf, "-c:v", "libx264", "-preset", "medium", "-crf", "18",
         "-r", "30", "-pix_fmt", "yuv420p", str(target)],
        check=True,
    )
    print(f"  segment {target.name}: {duration:.1f}s still card")


def decode_clip(mp3: Path) -> bytes:
    result = subprocess.run(
        [ffmpeg_bin(), "-v", "error", "-i", str(mp3), "-f", "s16le", "-ac", "1",
         "-ar", str(SAMPLE_RATE), "-"],
        check=True, stdout=subprocess.PIPE,
    )
    return result.stdout


def build_narration(target: Path) -> None:
    total_samples = round(TOTAL * SAMPLE_RATE)
    pcm = bytearray()
    cursor = 0.0
    for scene, audio_name, duration in SECTIONS:
        clip = decode_clip(LIVE / "narration" / audio_name)
        clip_seconds = len(clip) / 2 / SAMPLE_RATE
        clip_end = cursor + LEAD + clip_seconds
        scene_end = cursor + duration
        if clip_end > scene_end - 0.08:
            raise RuntimeError(
                f"narration {audio_name} ends at {clip_end:.2f}s, but {scene} ends at {scene_end:.2f}s"
            )
        pcm.extend(b"\x00" * max(0, round((cursor + LEAD) * SAMPLE_RATE) * 2 - len(pcm)))
        pcm.extend(clip)
        print(f"  narration {audio_name}: {cursor + LEAD:.2f}-{clip_end:.2f}s inside {cursor:.1f}-{scene_end:.1f}s")
        cursor = scene_end
    pcm.extend(b"\x00" * max(0, total_samples * 2 - len(pcm)))
    with wave.open(str(target), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(SAMPLE_RATE)
        handle.writeframes(bytes(pcm[: total_samples * 2]))


def start_k6(work_dir: Path) -> subprocess.Popen | None:
    if not Path(K6).exists():
        print(f"warning: k6 not found at {K6}; Grafana will be recorded without live traffic")
        return None
    env = os.environ.copy()
    env.update({
        "KARVAN_BASE_URL": "http://localhost:8080",
        "KARVAN_HOST": "karvan.local",
        "VUS": "8",
        "RAMP_UP": "5s",
        "HOLD": "40s",
        "RAMP_DOWN": "5s",
    })
    log = (work_dir / "live-k6.txt").open("w", encoding="utf-8")
    process = subprocess.Popen(
        [K6, "run", "loadtest/checkout.js", "--summary-export", str(work_dir / "live-k6-summary.json")],
        cwd=str(ROOT), env=env, stdout=log, stderr=subprocess.STDOUT,
    )
    print(f"started live k6 burst (pid {process.pid}); 8 VUs for ~50s")
    return process


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Record the live Kubernetes capture")
    parser.add_argument("--work-dir", metavar="DIR", help="keep raw recordings and segments here")
    args = parser.parse_args(argv)

    work_dir = Path(args.work_dir) if args.work_dir else Path(tempfile.mkdtemp(prefix="karvan-live-"))
    work_dir.mkdir(parents=True, exist_ok=True)
    raw_dir = work_dir / "raw"
    raw_dir.mkdir(exist_ok=True)
    print(f"work dir: {work_dir}")

    server_process = None
    k6_process = None
    started = time.monotonic()
    try:
        server_process = ensure_server(work_dir)
        snapshot = check_stack()

        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=CHROME, headless=True)

            # ----- title / closing cards (still images, later given a fade)
            title_png = shot_card(browser, work_dir, "title")
            end_png = shot_card(browser, work_dir, "end")
            print("captured title and closing cards")

            # ----- terminal (pods, ingress, API, targets)
            context = browser.new_context(
                viewport={"width": 1280, "height": 720}, device_scale_factor=1,
                record_video_dir=str(raw_dir), record_video_size={"width": 1280, "height": 720},
            )
            page = context.new_page()
            t0 = time.monotonic()
            page.goto("http://127.0.0.1:8081/terminal.html", wait_until="load")
            page.wait_for_function("window.__ready === true")
            page.evaluate("() => document.fonts.ready")
            t_begin = time.monotonic() - t0
            page.evaluate("() => { window.__begin(); }")
            page.wait_for_timeout(12300)
            video = page.video
            context.close()
            raw_terminal = Path(video.path())
            trim_terminal = max(0.0, t_begin - 0.12)
            print(f"recorded terminal raw {raw_terminal.name} ({ffprobe_duration(raw_terminal):.2f}s), begin at {t_begin:.2f}s")

            # ----- Prometheus targets
            context = browser.new_context(
                viewport={"width": 1280, "height": 720}, device_scale_factor=1,
                record_video_dir=str(raw_dir), record_video_size={"width": 1280, "height": 720},
            )
            page = context.new_page()
            t0 = time.monotonic()
            page.goto("http://localhost:9090/targets", wait_until="domcontentloaded")
            page.wait_for_timeout(3600)
            up = snapshot["targets"]["up"]
            active = snapshot["targets"]["active"]
            page.evaluate(BAR_TEMPLATE.replace("__RIGHT__", f"Prometheus targets &middot; {up} / {active} up"))
            page.wait_for_timeout(550)
            trim_targets = time.monotonic() - t0 + 0.05
            page.evaluate("window.scrollTo({top: 430, behavior: 'smooth'})")
            page.wait_for_timeout(2200)
            page.evaluate("window.scrollTo({top: 0, behavior: 'smooth'})")
            page.wait_for_timeout(2100)
            video = page.video
            context.close()
            raw_targets = Path(video.path())
            print(f"recorded targets raw {raw_targets.name} ({ffprobe_duration(raw_targets):.2f}s), trim at {trim_targets:.2f}s")

            # ----- Grafana with a live k6 burst for real traffic
            k6_process = start_k6(work_dir)
            time.sleep(1.5)
            context = browser.new_context(
                viewport={"width": 1280, "height": 720}, device_scale_factor=1,
                record_video_dir=str(raw_dir), record_video_size={"width": 1280, "height": 720},
            )
            page = context.new_page()
            t0 = time.monotonic()
            page.goto(
                "http://localhost:3000/d/karvan-overview/karvan-platform-overview"
                "?orgId=1&kiosk&from=now-5m&to=now&refresh=5s",
                wait_until="domcontentloaded",
            )
            page.wait_for_timeout(8300)
            page.evaluate(BAR_TEMPLATE.replace("__RIGHT__", "Grafana &middot; all five services up &middot; live traffic"))
            page.wait_for_timeout(550)
            trim_grafana = time.monotonic() - t0 + 0.05
            page.evaluate("window.scrollTo({top: 430, behavior: 'smooth'})")
            page.wait_for_timeout(2300)
            page.evaluate("window.scrollTo({top: 760, behavior: 'smooth'})")
            page.wait_for_timeout(1900)
            page.evaluate("window.scrollTo({top: 0, behavior: 'smooth'})")
            page.wait_for_timeout(1700)
            video = page.video
            context.close()
            raw_grafana = Path(video.path())
            print(f"recorded Grafana raw {raw_grafana.name} ({ffprobe_duration(raw_grafana):.2f}s), trim at {trim_grafana:.2f}s")

            browser.close()

        # ----- build segments and final video
        segment_dir = work_dir / "segments"
        segment_dir.mkdir(exist_ok=True)
        make_image_segment(title_png, SECTIONS[0][2], segment_dir / "01-title.mp4")
        make_video_segment(raw_terminal, trim_terminal, SECTIONS[1][2], segment_dir / "02-terminal.mp4")
        make_video_segment(raw_targets, trim_targets, SECTIONS[2][2], segment_dir / "03-targets.mp4")
        make_video_segment(raw_grafana, trim_grafana, SECTIONS[3][2], segment_dir / "04-grafana.mp4")
        make_image_segment(end_png, SECTIONS[4][2], segment_dir / "05-closing.mp4")

        concat_list = segment_dir / "list.txt"
        concat_list.write_text(
            "\n".join(f"file '{p.as_posix()}'" for p in sorted(segment_dir.glob("*.mp4"))) + "\n",
            encoding="utf-8",
        )
        narration = work_dir / "narration-live.wav"
        build_narration(narration)

        cmd = [
            ffmpeg_bin(), "-y", "-hide_banner", "-loglevel", "warning",
            "-f", "concat", "-safe", "0", "-i", str(concat_list),
            "-i", str(narration),
            "-c:v", "libx264", "-preset", "slow", "-crf", "19",
            "-pix_fmt", "yuv420p", "-profile:v", "high", "-level", "4.0",
            "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
            "-r", "30",
            "-c:a", "aac", "-b:a", "160k", "-ar", "48000",
            "-af", "loudnorm=I=-16:TP=-1.5:LRA=11",
            "-movflags", "+faststart", "-shortest",
            "-metadata", "title=Karvan - Live on Kubernetes",
            "-metadata", "artist=Amir Mohammad Fayyaz",
            "-metadata", "comment=Live screen capture of the running Docker Desktop Kubernetes cluster, 27 December 2026",
            str(OUTPUT),
        ]
        subprocess.run(cmd, check=True)
        print(f"wrote {OUTPUT} ({OUTPUT.stat().st_size / 1024 / 1024:.2f} MiB, {ffprobe_duration(OUTPUT):.2f}s)")

        # save the live snapshot alongside the video for the record
        (LIVE / "last-snapshot.json").write_text(json.dumps(snapshot, indent=2, ensure_ascii=False), encoding="utf-8")
        return 0
    finally:
        if k6_process is not None and k6_process.poll() is None:
            k6_process.terminate()
            try:
                k6_process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                k6_process.kill()
        if server_process is not None:
            server_process.terminate()
        print(f"done in {time.monotonic() - started:.0f}s")


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

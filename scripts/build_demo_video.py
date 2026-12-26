#!/usr/bin/env python3
"""Render the Karvan walkthrough video from its HTML scenes and narration clips.

Inputs (docs/demo):
  walkthrough.html   seekable, 1280x720 scene deck; window.__seek(seconds) draws a frame
  timeline.json      scene durations, fps and narration clip paths
  narration/*.mp3    one clip per scene

Output:
  docs/demo/Karvan_Demo.mp4

Usage:
  python scripts/build_demo_video.py                 # render all frames + audio + mux
  python scripts/build_demo_video.py --stills OUT    # QA stills for every scene
  python scripts/build_demo_video.py --frames-dir DIR --skip-encode

Requires Playwright (requirements-dev.txt), Chrome and ffmpeg on PATH. Set KARVAN_CHROME
if Chrome is installed somewhere other than the default Windows location.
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
import wave
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "docs" / "demo"
HTML = DEMO / "walkthrough.html"
TIMELINE = DEMO / "timeline.json"
OUTPUT = DEMO / "Karvan_Demo.mp4"
CHROME = os.environ.get("KARVAN_CHROME", r"C:\Program Files\Google\Chrome\Application\chrome.exe")
SAMPLE_RATE = 44100


def load_timeline() -> dict:
    data = json.loads(TIMELINE.read_text(encoding="utf-8"))
    scenes = data["scenes"]
    total = sum(float(scene["duration"]) for scene in scenes)
    declared = float(data.get("total_seconds", total))
    if abs(total - declared) > 0.01:
        raise ValueError(f"timeline durations sum to {total}, but total_seconds is {declared}")
    for scene in scenes:
        clip = DEMO / scene["audio"]
        if not clip.exists():
            raise FileNotFoundError(clip)
    return data


def page_ready(page) -> None:
    page.goto(HTML.resolve().as_uri(), wait_until="load")
    page.evaluate("() => document.fonts.ready.then(() => true)")
    page.evaluate(
        "() => Promise.all(Array.from(document.images).map(i => i.complete ? true : "
        "new Promise(r => { i.onload = r; i.onerror = r; })))"
    )


def configure(page, timeline: dict) -> None:
    durations = [float(scene["duration"]) for scene in timeline["scenes"]]
    page.evaluate("(d) => window.__configure(d)", durations)


def seek(page, t: float) -> None:
    page.evaluate("(t) => window.__seek(t)", t)


def render_stills(timeline: dict, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=CHROME, headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 720}, device_scale_factor=1)
        page_ready(page)
        configure(page, timeline)
        cursor = 0.0
        for i, scene in enumerate(timeline["scenes"], 1):
            duration = float(scene["duration"])
            local = min(6.0, duration * 0.6)
            seek(page, cursor + local)
            page.wait_for_timeout(60)
            target = out_dir / f"s{i}.png"
            page.screenshot(path=str(target))
            print(f"still {i}: {scene['tag']} at {cursor + local:.2f}s -> {target.name}")
            cursor += duration
        browser.close()


def ffmpeg_bin() -> str:
    exe = shutil.which("ffmpeg")
    if not exe:
        raise RuntimeError("ffmpeg was not found on PATH")
    return exe


def decode_clip(mp3: Path) -> bytes:
    result = subprocess.run(
        [ffmpeg_bin(), "-v", "error", "-i", str(mp3), "-f", "s16le", "-ac", "1",
         "-ar", str(SAMPLE_RATE), "-"],
        check=True, stdout=subprocess.PIPE,
    )
    return result.stdout


def build_narration(timeline: dict, target: Path) -> None:
    lead = float(timeline["lead_in_seconds"])
    total = sum(float(s["duration"]) for s in timeline["scenes"])
    total_samples = round(total * SAMPLE_RATE)
    pcm = bytearray()
    cursor = 0.0
    for i, scene in enumerate(timeline["scenes"], 1):
        duration = float(scene["duration"])
        clip = decode_clip(DEMO / scene["audio"])
        clip_seconds = len(clip) / 2 / SAMPLE_RATE
        clip_start = cursor + lead
        clip_end = clip_start + clip_seconds
        scene_end = cursor + duration
        if clip_end > scene_end - 0.08:
            raise ValueError(
                f"narration for scene {i} ends at {clip_end:.2f}s, scene ends at {scene_end:.2f}s"
            )
        pcm.extend(b"\x00" * max(0, round(clip_start * SAMPLE_RATE) * 2 - len(pcm)))
        pcm.extend(clip)
        print(
            f"  narration {i}: {clip_start:.2f}-{clip_end:.2f}s "
            f"({clip_seconds:.2f}s) inside {cursor:.1f}-{scene_end:.1f}s"
        )
        cursor = scene_end
    pcm.extend(b"\x00" * max(0, total_samples * 2 - len(pcm)))
    with wave.open(str(target), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(SAMPLE_RATE)
        handle.writeframes(bytes(pcm[: total_samples * 2]))
    print(f"narration track: {target} ({total_samples / SAMPLE_RATE:.2f}s)")


def render_frames(timeline: dict, frames_dir: Path, fps_override: int | None) -> int:
    fps = int(fps_override or timeline["fps"])
    total = sum(float(s["duration"]) for s in timeline["scenes"])
    frame_count = round(total * fps)
    frames_dir.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=CHROME, headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 720}, device_scale_factor=1)
        page_ready(page)
        configure(page, timeline)
        for i in range(frame_count):
            seek(page, i / fps)
            page.screenshot(
                path=str(frames_dir / f"frame_{i:05d}.jpg"),
                type="jpeg",
                quality=94,
            )
            if i % (fps * 10) == 0:
                elapsed = time.monotonic() - started
                print(f"  frame {i + 1}/{frame_count}  ({elapsed:.0f}s elapsed)", flush=True)
        browser.close()
    print(f"rendered {frame_count} frames at {fps} fps in {time.monotonic() - started:.0f}s")
    return fps


def encode(frames_dir: Path, fps: int, audio: Path) -> None:
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg_bin(), "-y", "-hide_banner", "-loglevel", "warning",
        "-framerate", str(fps), "-i", str(frames_dir / "frame_%05d.jpg"),
        "-i", str(audio),
        "-c:v", "libx264", "-preset", "slow", "-crf", "19",
        "-pix_fmt", "yuv420p", "-profile:v", "high", "-level", "4.0",
        "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
        "-c:a", "aac", "-b:a", "160k", "-ar", "48000",
        "-af", "loudnorm=I=-16:TP=-1.5:LRA=11",
        "-movflags", "+faststart", "-shortest",
        "-metadata", "title=Karvan - Project Walkthrough",
        "-metadata", "artist=Amir Mohammad Fayyaz",
        "-metadata", "comment=Captured walkthrough of the Karvan five-service project",
        str(OUTPUT),
    ]
    subprocess.run(cmd, check=True)
    probe = subprocess.run(
        [shutil.which("ffprobe") or "ffprobe", "-v", "error", "-show_entries",
         "format=duration,size,bit_rate:stream=index,codec_type,codec_name,width,height,r_frame_rate",
         "-of", "json", str(OUTPUT)],
        check=True, capture_output=True, text=True,
    )
    print(probe.stdout)
    print(f"wrote {OUTPUT} ({OUTPUT.stat().st_size / 1024 / 1024:.2f} MiB)")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--stills", metavar="DIR", help="render one QA still per scene and exit")
    parser.add_argument("--frames-dir", metavar="DIR", help="keep rendered JPEG frames in DIR")
    parser.add_argument("--skip-encode", action="store_true", help="render frames and narration only")
    parser.add_argument("--fps", type=int, default=None, help="override timeline fps")
    args = parser.parse_args(argv)

    if not HTML.exists():
        raise FileNotFoundError(HTML)
    timeline = load_timeline()
    if args.stills:
        render_stills(timeline, Path(args.stills))
        return 0

    frames_dir = Path(args.frames_dir) if args.frames_dir else Path(tempfile.mkdtemp(prefix="karvan-demo-frames-"))
    work_dir = Path(tempfile.mkdtemp(prefix="karvan-demo-audio-"))
    try:
        print("building narration track")
        audio = work_dir / "narration_full.wav"
        build_narration(timeline, audio)
        print(f"rendering frames into {frames_dir}")
        fps = render_frames(timeline, frames_dir, args.fps)
        if args.skip_encode:
            print("skipping encode as requested")
            return 0
        print("encoding H.264 + AAC")
        encode(frames_dir, fps, audio)
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)
        if not args.frames_dir:
            shutil.rmtree(frames_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

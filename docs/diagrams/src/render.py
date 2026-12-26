"""Render the four SVG diagrams to 2x PNGs with the installed Chrome.

Run from this directory after `python generate.py`:

    python render.py                 # all four
    python render.py observability   # one diagram
    python render.py --check         # also report text overlaps

Requires the `playwright` Python package (in requirements-dev.txt) and Chrome.
Set KARVAN_CHROME if Chrome is installed elsewhere.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
DIAGRAMS = HERE.parent
EXPORT = DIAGRAMS / "export"
CHROME = os.environ.get("KARVAN_CHROME", "C:/Program Files/Google/Chrome/Application/chrome.exe")
ALL = ["architecture", "observability", "data-model", "checkout-sequence"]

CHECK_JS = r"""
() => {
  const svg = document.querySelector('svg');
  const W = svg.viewBox.baseVal.width, H = svg.viewBox.baseVal.height;
  const boxes = [];
  const walker = document.createTreeWalker(svg, NodeFilter.SHOW_TEXT);
  let node;
  while ((node = walker.nextNode())) {
    const t = node.textContent.trim();
    if (!t) continue;
    const el = node.parentElement;
    if (!el || el.tagName.toLowerCase() !== 'text') continue;
    let bb;
    try { bb = el.getBBox(); } catch { continue; }
    boxes.push({ text: t.slice(0, 60), x: bb.x, y: bb.y, w: bb.width, h: bb.height });
  }
  const overlaps = [], out = [];
  for (let i = 0; i < boxes.length; i++) {
    const a = boxes[i];
    if (a.x < -0.5 || a.y < -0.5 || a.x + a.w > W + 0.5 || a.y + a.h > H + 0.5) out.push(a);
    for (let j = i + 1; j < boxes.length; j++) {
      const b = boxes[j];
      const ox = Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x);
      const oy = Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y);
      if (ox > 2 && oy > 2) {
        overlaps.push({ a: a.text, b: b.text, ox: +ox.toFixed(1), oy: +oy.toFixed(1) });
      }
    }
  }
  return { count: boxes.length, overlaps, out };
}
"""


def main(argv: list[str]) -> int:
    args = [a for a in argv if not a.startswith("--")]
    targets = args or ALL
    unknown = [n for n in targets if n not in ALL]
    if unknown:
        print(f"unknown diagram(s): {', '.join(unknown)}", file=sys.stderr)
        return 2
    do_check = "--check" in argv
    EXPORT.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=CHROME, headless=True)
        for name in targets:
            svg = (DIAGRAMS / f"{name}.svg").read_text(encoding="utf-8")
            match = re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', svg)
            if not match:
                raise RuntimeError(f"no viewBox in {name}.svg")
            width, height = round(float(match[1])), round(float(match[2]))
            page = browser.new_page(
                viewport={"width": width, "height": height}, device_scale_factor=2
            )
            html = "\n".join(
                [
                    "<!doctype html><html><head><meta charset='utf-8'><style>",
                    "html,body{margin:0;padding:0;background:#F8F5EF;}",
                    "svg{display:block;}",
                    "</style></head><body>",
                    re.sub(r"^<\?xml[^>]*\?>\s*", "", svg),
                    "</body></html>",
                ]
            )
            page.set_content(html, wait_until="load")
            page.evaluate("() => document.fonts.ready")
            page.wait_for_timeout(150)
            report = page.evaluate(CHECK_JS)
            png = EXPORT / f"{name}.png"
            page.screenshot(
                path=str(png),
                clip={"x": 0, "y": 0, "width": width, "height": height},
                omit_background=False,
            )
            page.close()
            print(
                f"rendered {name}: {width}x{height} -> {width * 2}x{height * 2} "
                f"({png.stat().st_size:,} bytes, {report['count']} texts)"
            )
            if do_check:
                print(f"  text overlaps: {len(report['overlaps'])}; out of bounds: {len(report['out'])}")
                for overlap in report["overlaps"][:30]:
                    print("   OVERLAP", json.dumps(overlap))
                for item in report["out"][:20]:
                    print("   OUT", json.dumps(item))
        browser.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

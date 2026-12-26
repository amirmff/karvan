"""Shared drawing helpers for the Karvan technical diagram set.

Everything is plain SVG emitted from Python.  Text widths are measured with
the same Windows fonts Chrome uses (Segoe UI, Georgia, Consolas) so labels can
be centred, wrapped and fitted without relying on guesswork.

Run ``python generate.py`` from this folder to rebuild the four SVGs.
"""

from __future__ import annotations

import html
import math
from functools import lru_cache

from PIL import ImageFont

# --------------------------------------------------------------------------
# Palette
# --------------------------------------------------------------------------
PAPER = "#F8F5EF"          # warm paper
PAPER_2 = "#FDFBF6"        # card face
INK = "#1F2A30"            # body ink
INK_2 = "#3C4A51"          # secondary ink
MUTED = "#5F6C72"          # supporting copy
TEAL = "#1E6B66"           # primary accent
TEAL_D = "#164F4B"
TEAL_T = "#E7F1EE"         # pale teal panel
TEAL_T2 = "#D8E8E4"
TEAL_L = "#A9C8C2"         # quiet teal rule
AMBER = "#D89A3E"          # accent (fills only)
AMBER_D = "#8C5E1F"        # amber ink for text / async arrows
AMBER_T = "#F7EDD9"
AMBER_L = "#E4C99A"
TERRA = "#BF5B3C"          # failure accent
TERRA_D = "#98442A"
TERRA_T = "#F7E7DF"
STONE = "#EEEAE1"
STONE_2 = "#E6E1D6"
LINE = "#CFC7B7"           # hairline on paper
LINE_D = "#A9A292"
SHADOW = INK

# --------------------------------------------------------------------------
# Fonts
# --------------------------------------------------------------------------
FONT_DIR = r"C:\Windows\Fonts"
_FONT_FILES = {
    ("sans", 400, False): "segoeui.ttf",
    ("sans", 600, False): "seguisb.ttf",
    ("sans", 700, False): "segoeuib.ttf",
    ("sans", 400, True): "segoeuii.ttf",
    ("serif", 400, False): "georgia.ttf",
    ("serif", 700, False): "georgiab.ttf",
    ("serif", 400, True): "georgiai.ttf",
    ("mono", 400, False): "consola.ttf",
    ("mono", 700, False): "consolab.ttf",
    ("mono", 400, True): "consolai.ttf",
}
CSS_FAMILY = {
    "sans": "'Segoe UI', 'Helvetica Neue', Arial, sans-serif",
    "serif": "Georgia, 'Times New Roman', serif",
    "mono": "Consolas, 'Cascadia Mono', 'Courier New', monospace",
}
CUR = {
    "paper": PAPER,
    "ink": INK,
    "ink2": INK_2,
    "muted": MUTED,
    "teal": TEAL,
    "amber": AMBER_D,
    "terra": TERRA_D,
}


@lru_cache(maxsize=256)
def _font(size, fam, weight, italic):
    weight = 400 if weight <= 400 else (600 if weight < 700 and fam == "sans" else 700)
    key = (fam, weight, bool(italic))
    fname = _FONT_FILES.get(key) or _FONT_FILES.get((fam, 400, False)) or "segoeui.ttf"
    return ImageFont.truetype(f"{FONT_DIR}\\{fname}", size)


def tw(s, size=20, fam="sans", weight=400, italic=False, tracking=0.0):
    """Pixel advance width of *s* as rendered by Chrome with the same fonts."""
    try:
        base = float(_font(int(round(size * 4)), fam, weight, italic).getlength(s)) / 4.0
    except Exception:
        base = len(s) * size * 0.55
    return base + max(0, len(s) - 1) * tracking if tracking else base


def esc(s):
    return html.escape(str(s), quote=False)


def n(v):
    """Compact number for SVG attributes."""
    if isinstance(v, str):
        return v
    if abs(v - round(v)) < 1e-6:
        return str(int(round(v)))
    return f"{v:.2f}".rstrip("0").rstrip(".")


def text(x, y, s, size=20, fam="sans", weight=400, italic=False, fill=INK,
         anchor="start", tracking=0.0, opacity=None, extra=""):
    """A single SVG text line; y is the alphabetic baseline."""
    cls = {"sans": "s", "serif": "f", "mono": "m"}[fam]
    a = [f'x="{n(x)}"', f'y="{n(y)}"', f'class="{cls}"', f'font-size="{n(size)}"']
    if weight != 400:
        a.append(f'font-weight="{weight}"')
    if italic:
        a.append('font-style="italic"')
    a.append(f'fill="{fill}"')
    if anchor != "start":
        a.append(f'text-anchor="{anchor}"')
    if tracking:
        a.append(f'letter-spacing="{n(tracking)}"')
    if opacity is not None:
        a.append(f'opacity="{n(opacity)}"')
    if extra:
        a.append(extra)
    return f'<text {" ".join(a)} xml:space="preserve">{esc(s)}</text>'


def lines(x, y, items, size=20, lh=27, **kw):
    """Stack several text lines.  Each item may be a string or a dict of overrides."""
    out = []
    for i, item in enumerate(items):
        if isinstance(item, dict):
            opts = dict(kw)
            opts.update(item)
            out.append(text(x, y + i * lh, opts.pop("s"), size=opts.pop("size", size), **opts))
        else:
            out.append(text(x, y + i * lh, item, size=size, **kw))
    return "".join(out)


def wrap(s, max_width, size=20, fam="sans", weight=400, italic=False, tracking=0.0):
    """Greedy word wrap using measured widths."""
    words = s.split()
    rows, cur = [], ""
    for w in words:
        cand = (cur + " " + w).strip()
        if tw(cand, size, fam, weight, italic, tracking) <= max_width or not cur:
            cur = cand
        else:
            rows.append(cur)
            cur = w
    if cur:
        rows.append(cur)
    return rows


# --------------------------------------------------------------------------
# Shapes
# --------------------------------------------------------------------------
def rect(x, y, w, h, rx=0, fill="none", stroke=None, sw=1.5, opacity=None, extra=""):
    a = [f'x="{n(x)}"', f'y="{n(y)}"', f'width="{n(w)}"', f'height="{n(h)}"']
    if rx:
        a.append(f'rx="{n(rx)}"')
    a.append(f'fill="{fill}"')
    if stroke:
        a.append(f'stroke="{stroke}" stroke-width="{n(sw)}"')
    if opacity is not None:
        a.append(f'opacity="{n(opacity)}"')
    if extra:
        a.append(extra)
    return f'<rect {" ".join(a)}/>'


def card(x, y, w, h, rx=12, fill=PAPER_2, stroke=LINE, sw=1.5, shadow=False,
         shadow_opacity=0.075):
    out = []
    if shadow:
        out.append(
            f'<rect x="{n(x)}" y="{n(y + 5)}" width="{n(w)}" height="{n(h)}" rx="{n(rx)}" '
            f'fill="{SHADOW}" opacity="{n(shadow_opacity)}" filter="url(#shadow-md)"/>'
        )
    out.append(rect(x, y, w, h, rx=rx, fill=fill, stroke=stroke, sw=sw))
    return "".join(out)


def circle(cx, cy, r, fill="none", stroke=None, sw=1.5, opacity=None):
    a = [f'cx="{n(cx)}"', f'cy="{n(cy)}"', f'r="{n(r)}"', f'fill="{fill}"']
    if stroke:
        a.append(f'stroke="{stroke}" stroke-width="{n(sw)}"')
    if opacity is not None:
        a.append(f'opacity="{n(opacity)}"')
    return f'<circle {" ".join(a)}/>'


def line(x1, y1, x2, y2, color=INK, sw=1.5, dash=None, opacity=None, cap="round"):
    a = [f'x1="{n(x1)}"', f'y1="{n(y1)}"', f'x2="{n(x2)}"', f'y2="{n(y2)}"',
         f'stroke="{color}"', f'stroke-width="{n(sw)}"', f'stroke-linecap="{cap}"']
    if dash:
        a.append(f'stroke-dasharray="{dash}"')
    if opacity is not None:
        a.append(f'opacity="{n(opacity)}"')
    return f'<line {" ".join(a)}/>'


def rounded_path(points, r=10.0):
    pts = [(float(a), float(b)) for a, b in points]
    if len(pts) == 2:
        return f"M {n(pts[0][0])} {n(pts[0][1])} L {n(pts[1][0])} {n(pts[1][1])}"
    d = [f"M {n(pts[0][0])} {n(pts[0][1])}"]
    for i in range(1, len(pts) - 1):
        p0, p1, p2 = pts[i - 1], pts[i], pts[i + 1]
        v1 = (p0[0] - p1[0], p0[1] - p1[1])
        v2 = (p2[0] - p1[0], p2[1] - p1[1])
        l1 = math.hypot(*v1) or 1.0
        l2 = math.hypot(*v2) or 1.0
        rr = min(r, l1 / 2.0, l2 / 2.0)
        a = (p1[0] + v1[0] / l1 * rr, p1[1] + v1[1] / l1 * rr)
        b = (p1[0] + v2[0] / l2 * rr, p1[1] + v2[1] / l2 * rr)
        d.append(f"L {n(a[0])} {n(a[1])}")
        d.append(f"Q {n(p1[0])} {n(p1[1])} {n(b[0])} {n(b[1])}")
    d.append(f"L {n(pts[-1][0])} {n(pts[-1][1])}")
    return " ".join(d)


def arrow(points, color=TEAL, sw=2.2, dash=None, head="filled", head_len=11.0,
          head_w=5.2, r=9.0, opacity=None, trim=None):
    """Polyline with rounded elbows and an arrowhead at the final point.

    head: "filled" | "open" | "none".  Open heads are the quiet UML return style.
    """
    pts = [(float(a), float(b)) for a, b in points]
    (x0, y0), (x1, y1) = pts[-2], pts[-1]
    seg = math.hypot(x1 - x0, y1 - y0) or 1.0
    ux, uy = (x1 - x0) / seg, (y1 - y0) / seg
    nx, ny = -uy, ux
    line_pts = list(pts)
    if head == "filled":
        cut = head_len * 0.78 if trim is None else trim
        line_pts[-1] = (x1 - ux * cut, y1 - uy * cut)
    d = rounded_path(line_pts, r)
    a = [f'd="{d}"', 'fill="none"', f'stroke="{color}"', f'stroke-width="{n(sw)}"',
         'stroke-linecap="round"', 'stroke-linejoin="round"']
    if dash:
        a.append(f'stroke-dasharray="{dash}"')
    if opacity is not None:
        a.append(f'opacity="{n(opacity)}"')
    out = [f'<path {" ".join(a)}/>']
    bx, by = x1 - ux * head_len, y1 - uy * head_len
    if head == "filled":
        tip = (x1, y1)
        p1 = (bx + nx * head_w, by + ny * head_w)
        p2 = (bx - nx * head_w, by - ny * head_w)
        poly = " ".join(f"{n(px)},{n(py)}" for px, py in (tip, p1, p2))
        out.append(f'<polygon points="{poly}" fill="{color}" stroke="{color}" '
                   f'stroke-width="1" stroke-linejoin="round"/>')
    elif head == "open":
        out.append(
            f'<path d="M {n(bx + nx * head_w)} {n(by + ny * head_w)} L {n(x1)} {n(y1)} '
            f'L {n(bx - nx * head_w)} {n(by - ny * head_w)}" fill="none" stroke="{color}" '
            f'stroke-width="{n(sw)}" stroke-linecap="round" stroke-linejoin="round"/>'
        )
    return "".join(out)


def pill(cx, cy, label, size=18.5, fam="sans", weight=600, fill=PAPER, stroke=None,
         text_fill=INK, padx=12, h=None, tracking=0.0, opacity=None):
    """A rounded label centred at (cx, cy); used for labels riding on connectors."""
    w = tw(label, size, fam, weight, tracking=tracking) + 2 * padx
    hh = h if h else round(size + 14)
    out = []
    out.append(rect(cx - w / 2, cy - hh / 2, w, hh, rx=hh / 2, fill=fill,
                    stroke=stroke, sw=1.4, opacity=opacity))
    out.append(text(cx, cy + size * 0.345, label, size=size, fam=fam, weight=weight,
                    fill=text_fill, anchor="middle", tracking=tracking))
    return "".join(out), w


def tag(x, y, label, size=17, fam="mono", weight=700, fill=AMBER_T, stroke=None,
        text_fill=INK, padx=9, h=None, rx=7, tracking=0.0):
    """Small rectangular chip; returns (svg, width)."""
    w = tw(label, size, fam, weight, tracking=tracking) + 2 * padx
    hh = h if h else round(size + 10)
    out = [rect(x, y, w, hh, rx=rx, fill=fill, stroke=stroke, sw=1.3),
           text(x + w / 2, y + hh / 2 + size * 0.34, label, size=size, fam=fam,
                weight=weight, fill=text_fill, anchor="middle", tracking=tracking)]
    return "".join(out), w


def baseline_mid(cy, size, fam="sans"):
    """Baseline that optically centres a cap-height line on cy."""
    return cy + size * (0.34 if fam in ("sans", "mono") else 0.33)


# --------------------------------------------------------------------------
# Document shell + shared brand furniture
# --------------------------------------------------------------------------
COMMON_DEFS = """
    <filter id="shadow-sm" x="-40%" y="-40%" width="180%" height="200%">
      <feGaussianBlur stdDeviation="3"/>
    </filter>
    <filter id="shadow-md" x="-25%" y="-25%" width="150%" height="160%">
      <feGaussianBlur stdDeviation="6"/>
    </filter>
    <pattern id="dotgrid" width="26" height="26" patternUnits="userSpaceOnUse">
      <circle cx="1.25" cy="1.25" r="1" fill="#1F2A30"/>
    </pattern>
"""


def svg_doc(width, height, title, desc, body, style_extra=""):
    css = (
        f".s {{ font-family: {CSS_FAMILY['sans']}; }}\n    "
        f".f {{ font-family: {CSS_FAMILY['serif']}; }}\n    "
        f".m {{ font-family: {CSS_FAMILY['mono']}; }}"
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="{width}" height="{height}" role="img" aria-labelledby="diagram-title diagram-desc">\n'
        f'  <title id="diagram-title">{esc(title)}</title>\n'
        f'  <desc id="diagram-desc">{esc(desc)}</desc>\n'
        '  <defs>\n'
        f'    <style>\n    {css}\n    {style_extra}\n    </style>\n'
        f'{COMMON_DEFS}'
        '  </defs>\n'
        f'  <rect width="{width}" height="{height}" fill="{PAPER}"/>\n'
        f'  <rect width="{width}" height="{height}" fill="url(#dotgrid)" opacity="0.05"/>\n'
        f'{body}\n'
        '</svg>\n'
    )


def karvan_mark(x, y, size=36):
    """Original monogram: a geometric K (paper bar, amber arms) on a teal tile."""
    k = size / 36.0
    parts = [
        f'<rect x="{n(x)}" y="{n(y + 3)}" width="{n(size)}" height="{n(size)}" rx="{n(10 * k)}" '
        f'fill="{INK}" opacity="0.12" filter="url(#shadow-sm)"/>',
        f'<rect x="{n(x)}" y="{n(y)}" width="{n(size)}" height="{n(size)}" rx="{n(10 * k)}" fill="{TEAL}"/>',
        f'<rect x="{n(x + 9.2 * k)}" y="{n(y + 8.6 * k)}" width="{n(3.5 * k)}" height="{n(18.8 * k)}" '
        f'rx="{n(1.5 * k)}" fill="{PAPER}"/>',
    ]
    pts = [(14.3, 18), (25.1, 8.9), (25.1, 13.5), (18.7, 18), (25.1, 22.5), (25.1, 27.1)]
    d = "M " + " L ".join(f"{n(x + px * k)} {n(y + py * k)}" for px, py in pts) + " Z"
    parts.append(f'<path d="{d}" fill="{AMBER}"/>')
    return "".join(parts)


def brand_header(margin, eyebrow, title_segments, subtitle_lines, *,
                 top=38, title_size=40, eyebrow_size=17.5, sub_size=20,
                 title_y=None, width=None, sub_gap=27, eyebrow_gap=32):
    """Mark + eyebrow + Georgia title + supporting lines, left aligned.

    title_segments: list of (text, italic?) tuples so one word can be italic teal.
    Returns (svg, baseline_of_last_line).
    """
    parts = [karvan_mark(margin, top, 36)]
    ex = margin + 48
    parts.append(text(ex, top + 14, eyebrow, size=eyebrow_size, weight=600, fill=TEAL,
                      tracking=2.2))
    ty = title_y if title_y is not None else top + 54 + title_size * 0.72
    tx = margin
    for seg, italic in title_segments:
        fill = TEAL if italic else INK
        parts.append(text(tx, ty, seg, size=title_size, fam="serif", italic=italic, fill=fill,
                          anchor="start"))
        tx += tw(seg, title_size, "serif", 400, italic)
    last = ty
    for i, s in enumerate(subtitle_lines):
        last = ty + eyebrow_gap + 2 + i * sub_gap
        parts.append(text(margin, last, s, size=sub_size, fill=INK_2))
    return "".join(parts), last


def footer(margin, width, y, left, right):
    """Quiet bottom rule with small print at either end."""
    out = [line(margin, y - 20, width - margin, y - 20, color=LINE, sw=1.2, opacity=0.9)]
    out.append(text(margin, y, left, size=16.5, fill=MUTED))
    out.append(text(width - margin, y, right, size=16.5, fill=MUTED, anchor="end"))
    return "".join(out)

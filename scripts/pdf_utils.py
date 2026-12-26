"""Shared helpers for building the Karvan PDF deliverables with headless Chrome."""

from __future__ import annotations

import html
import tempfile
from pathlib import Path

import markdown
from pypdf import PdfReader, PdfWriter
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "docs" / "src"
CSS = SRC / "docs.css"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"

AUTHOR = "Amir Mohammad Fayyaz"
INSTRUCTOR = "Dr. Taghinezhad"
COURSE = "Large-Scale Software Systems"
DATE = "December 2026"


def cover_html(
    *,
    doc_no: str,
    kicker: str,
    title: str,
    subtitle: str,
    note_lines: list[str] | None = None,
) -> str:
    notes = "<br>".join(html.escape(line) for line in (note_lines or []))
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>{html.escape(kicker)}</title>
<link rel="stylesheet" href="{CSS.as_uri()}">
<style>@page {{ size: A4; margin: 0; }}</style>
</head><body>
<div class="cover">
  <div class="orbit o1"></div><div class="orbit o2"></div>
  <div class="orbit o3"></div><div class="orbit o4"></div>
  <div class="cover-top">
    <div class="brandmark"><span class="mark">K</span><span>KARVAN</span></div>
    <div class="doc-no">{html.escape(doc_no)}</div>
  </div>
  <div class="cover-main">
    <div class="cover-kicker">{html.escape(kicker)}</div>
    <h1>{title}</h1>
    <p class="cover-sub">{subtitle}</p>
    <div class="cover-rule"></div>
  </div>
  <div class="cover-note">{notes}</div>
  <div class="cover-footer">
    <div><span class="label">Prepared by</span><strong>{AUTHOR}</strong></div>
    <div><span class="label">Instructor</span><strong>{INSTRUCTOR}</strong></div>
    <div><span class="label">Course</span><strong>{COURSE}</strong></div>
    <div><span class="label">Date</span><strong>{DATE}</strong></div>
  </div>
</div>
</body></html>"""


def markdown_body(markdown_text: str, *, title: str, extra_css: str = "") -> str:
    body = markdown.markdown(
        markdown_text,
        extensions=["tables", "fenced_code", "attr_list", "sane_lists", "md_in_html", "toc"],
        extension_configs={"toc": {"permalink": False}},
    )
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>{html.escape(title)}</title>
<link rel="stylesheet" href="{CSS.as_uri()}">
<style>{extra_css}</style>
</head><body><main class="content">
{body}
</main></body></html>"""


def raw_body(title: str, inner_html: str, extra_css: str = "") -> str:
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>{html.escape(title)}</title>
<link rel="stylesheet" href="{CSS.as_uri()}">
<style>{extra_css}</style>
</head><body><main class="content">
{inner_html}
</main></body></html>"""


def _header_template(left: str, right: str) -> str:
    return f"""<div style="width:100%; padding:0 18mm; box-sizing:border-box; font-family:'Segoe UI',Arial,sans-serif; font-size:7.2pt; color:#7a898d; display:flex; justify-content:space-between; align-items:center; border-bottom:0.4pt solid #d8d3c7; padding-bottom:2.4mm; margin-top:3mm;">
<span style="letter-spacing:0.13em; text-transform:uppercase;">{html.escape(left)}</span>
<span style="letter-spacing:0.06em;">{html.escape(right)}</span>
</div>"""


def _footer_template(left: str) -> str:
    return f"""<div style="width:100%; padding:0 18mm; box-sizing:border-box; font-family:'Segoe UI',Arial,sans-serif; font-size:7.2pt; color:#7a898d; display:flex; justify-content:space-between; align-items:center; margin-bottom:2mm;">
<span>{html.escape(left)}</span>
<span>Page <span class="pageNumber"></span> of <span class="totalPages"></span></span>
</div>"""


def build_pdf(
    *,
    cover_html_path: Path,
    body_html_path: Path,
    output_path: Path,
    header_left: str,
    header_right: str,
    footer_left: str,
    title: str,
    subject: str,
    keep_temps: bool = False,
) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="karvan-pdf-") as tmp:
        tmp_dir = Path(tmp)
        cover_pdf = tmp_dir / "cover.pdf"
        body_pdf = tmp_dir / "body.pdf"
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=CHROME, headless=True)
            page = browser.new_page(viewport={"width": 1240, "height": 1754})
            page.goto(cover_html_path.resolve().as_uri(), wait_until="load")
            page.evaluate("document.fonts.ready")
            page.emulate_media(media="print")
            page.pdf(
                path=str(cover_pdf),
                format="A4",
                print_background=True,
                prefer_css_page_size=True,
                margin={"top": "0", "right": "0", "bottom": "0", "left": "0"},
            )
            page.goto(body_html_path.resolve().as_uri(), wait_until="load")
            page.evaluate("document.fonts.ready")
            page.emulate_media(media="print")
            page.pdf(
                path=str(body_pdf),
                format="A4",
                print_background=True,
                prefer_css_page_size=False,
                display_header_footer=True,
                header_template=_header_template(header_left, header_right),
                footer_template=_footer_template(footer_left),
                margin={"top": "21mm", "right": "0mm", "bottom": "18mm", "left": "0mm"},
            )
            browser.close()

        writer = PdfWriter()
        for pdf in (cover_pdf, body_pdf):
            reader = PdfReader(str(pdf))
            for pdf_page in reader.pages:
                writer.add_page(pdf_page)
        writer.add_metadata(
            {
                "/Title": title,
                "/Author": AUTHOR,
                "/Subject": subject,
                "/Creator": "Karvan submission",
            }
        )
        with output_path.open("wb") as handle:
            writer.write(handle)

        if keep_temps:
            (output_path.parent / f"{output_path.stem}_cover.html").write_text(
                cover_html_path.read_text(encoding="utf-8"), encoding="utf-8"
            )
            (output_path.parent / f"{output_path.stem}_body.html").write_text(
                body_html_path.read_text(encoding="utf-8"), encoding="utf-8"
            )
        cover_pages = len(PdfReader(str(cover_pdf)).pages)
        body_pages = len(PdfReader(str(body_pdf)).pages)
        if cover_pages != 1:
            print(f"warning: cover rendered to {cover_pages} pages for {cover_html_path.name}")
        print(f"{output_path.name}: cover {cover_pages} + body {body_pages} pages")
    return output_path

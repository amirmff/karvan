#!/usr/bin/env python3
"""Build the final report and system design PDFs from their Markdown sources."""

from __future__ import annotations

import re
from pathlib import Path

import fitz

from pdf_utils import ROOT, SRC, build_pdf, cover_html, markdown_body

PDF_DIR = ROOT / "docs" / "pdf"


def word_count(pdf_path: Path, skip_first: int = 1) -> int:
    doc = fitz.open(str(pdf_path))
    text = "\n".join(doc[index].get_text() for index in range(skip_first, doc.page_count))
    doc.close()
    return len(re.findall(r"\S+", text))


def build_report() -> None:
    md = (ROOT / "docs" / "report.md").read_text(encoding="utf-8")
    cover = cover_html(
        doc_no="01 / FINAL REPORT",
        kicker="Practical assignment · microservice architecture",
        title="Karvan: a<br>microservice<br>e-commerce platform",
        subtitle="Final report: design choices, implementation, testing and deployment of a five-service shop.",
        note_lines=["22 REST endpoints · 5 services", "310 unit tests · 8 integration tests", "One local Kubernetes cluster"],
    )
    body = markdown_body(md, title="Karvan — Final Report")
    cover_path = SRC / "report-cover.html"
    body_path = SRC / "report-body.html"
    cover_path.write_text(cover, encoding="utf-8", newline="\n")
    body_path.write_text(body, encoding="utf-8", newline="\n")
    out = PDF_DIR / "Karvan_Final_Report.pdf"
    build_pdf(
        cover_html_path=cover_path,
        body_html_path=body_path,
        output_path=out,
        header_left="Karvan · final report",
        header_right="December 2026",
        footer_left="Practical Assignment · Microservice Architecture Development",
        title="Karvan: A Microservice E-Commerce Platform — Final Report",
        subject="Final report for the microservice architecture practical assignment",
    )
    print(f"Final report body word count: {word_count(out)}")


def build_design() -> None:
    md = (ROOT / "docs" / "design.md").read_text(encoding="utf-8")
    cover = cover_html(
        doc_no="02 / SYSTEM DESIGN",
        kicker="Architecture · data · interfaces",
        title="Five services,<br>clear boundaries",
        subtitle="System design and database schema for the Karvan storefront: responsibilities, interfaces and failure behaviour.",
        note_lines=["Architecture & data model", "Checkout sequence & failure paths", "Deployment and observability"],
    )
    body = markdown_body(md, title="Karvan — System Design")
    cover_path = SRC / "design-cover.html"
    body_path = SRC / "design-body.html"
    cover_path.write_text(cover, encoding="utf-8", newline="\n")
    body_path.write_text(body, encoding="utf-8", newline="\n")
    out = PDF_DIR / "Karvan_System_Design.pdf"
    build_pdf(
        cover_html_path=cover_path,
        body_html_path=body_path,
        output_path=out,
        header_left="Karvan · system design",
        header_right="Version 1.0.0 · December 2026",
        footer_left="Architecture, service definitions, data schema and deployment",
        title="Karvan — System Design, Architecture and Database Schema",
        subject="Architecture diagram, service definitions, API overview, database schema and design decisions",
    )
    print(f"Design document word count: {word_count(out)}")


if __name__ == "__main__":
    PDF_DIR.mkdir(parents=True, exist_ok=True)
    build_report()
    build_design()

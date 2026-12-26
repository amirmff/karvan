"""Observability diagram for Karvan (docs/diagrams/observability.svg)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from karvan_diagram import *  # noqa: E402,F401,F403


W, H = 1500, 720
M = 48
SYNC = TEAL
ASYNC = "#A86F22"
DASH = "7 6"


def service_card(x, y, w, h, title, port, job):
    out = [card(x, y, w, h, rx=12, fill=PAPER_2, stroke=LINE, sw=1.5, shadow=True,
                shadow_opacity=0.06)]
    out.append(text(x + 16, y + 30, title, size=20, weight=600))
    cw = tw(port, 15.5, "mono", 700) + 16
    chip, _ = tag(x + w - 14 - cw, y + 11, port, size=15.5, fam="mono", weight=700,
                  fill=AMBER_T, stroke=AMBER_L, text_fill=INK, padx=8, h=25, rx=6)
    out.append(chip)
    out.append(text(x + 16, y + 55, f"job: {job}", size=17.5, fam="mono", fill=MUTED))
    out.append(circle(x + 21, y + 76, 3.0, fill=TEAL))
    out.append(text(x + 31, y + 82, "GET /metrics", size=18, fam="mono", weight=700, fill=TEAL))
    return "".join(out)


def build():
    p = []

    # ------------------------------------------------------------------ header
    hdr, _ = brand_header(
        M,
        "KARVAN  ·  OBSERVABILITY",
        [("Metrics, dashboards ", False), ("& alerts", True)],
        ["Prometheus pulls metrics from every service, Grafana reads them, and Alertmanager emails the rules that fire."],
        top=28, title_size=38,
    )
    p.append(hdr)

    # pull / stdout note, top right
    rx = 1452
    p.append(text(rx, 52, "PULL, NOT PUSH", size=15.5, weight=600, fill=TEAL, anchor="end",
                  tracking=2.0))
    p.append(text(rx, 79, "Prometheus scrapes /metrics; nothing is pushed.", size=18.5,
                  fill=INK_2, anchor="end"))
    p.append(text(rx, 103, "Logs stay on stdout.", size=18.5, fill=INK_2, anchor="end"))

    # ------------------------------------------------------------------ service row
    cards_y, cards_h = 156, 94
    xs = [48, 332, 616, 900, 1184]
    cxs = [x + 134 for x in xs]
    services = [
        ("User Service", "8001", "user-service"),
        ("Product Service", "8002", "product-service"),
        ("Order Service", "8003", "order-service"),
        ("Payment Service", "8004", "payment-service"),
        ("Notification Service", "8005", "notification-service"),
    ]
    for x, (title, port, job) in zip(xs, services):
        p.append(service_card(x, cards_y, 268, cards_h, title, port, job))

    # ------------------------------------------------------------------ scrape bus
    bus_y = 290
    bottom = cards_y + cards_h
    for cx in cxs:
        p.append(line(cx, bottom, cx, bus_y, color=TEAL, sw=1.8))
        p.append(circle(cx, bus_y, 2.8, fill=TEAL))
    p.append(line(cxs[0], bus_y, cxs[-1], bus_y, color=TEAL, sw=1.8))

    # pill riding on the bus between the 3rd and 4th drops
    pill_svg, _ = pill((cxs[2] + cxs[3]) / 2, bus_y, "scrape /metrics every 5 s", size=18,
                       weight=600, fill=PAPER, stroke=None, text_fill=TEAL_D, padx=14, h=32)
    p.append(pill_svg)

    # ------------------------------------------------------------------ main row boxes
    box_y, box_h = 346, 160
    box_bot = box_y + box_h

    # Prometheus drop from the bus
    prom_x, prom_w = 396, 320
    p.append(arrow([(560, bus_y), (560, box_y - 3)], color=TEAL, sw=2.2, head_len=10, head_w=5))
    p.append(circle(560, bus_y, 3.4, fill=TEAL))

    def box(x, w, title, port, accent=False):
        fill = "#F3F8F6" if accent else PAPER_2
        stroke = TEAL_L if accent else LINE
        out = [card(x, box_y, w, box_h, rx=12, fill=fill, stroke=stroke, sw=1.6 if accent else 1.5,
                    shadow=True, shadow_opacity=0.06)]
        out.append(text(x + 16, box_y + 34, title, size=23, weight=600))
        cw = tw(port, 15.5, "mono", 700) + 16
        chip, _ = tag(x + w - 14 - cw, box_y + 15, port, size=15.5, fam="mono", weight=700,
                      fill=AMBER_T, stroke=AMBER_L, text_fill=INK, padx=8, h=25, rx=6)
        out.append(chip)
        return "".join(out)

    def body(x, y0, lines_, lh=23, size=18.5, fill=INK_2, mono_idx=()):
        out = []
        for i, s in enumerate(lines_):
            if i in mono_idx:
                out.append(text(x, y0 + i * lh, s, size=size - 0.5, fam="mono", fill=fill))
            else:
                out.append(text(x, y0 + i * lh, s, size=size, fill=fill))
        return "".join(out)

    # Grafana
    p.append(box(48, 264, "Grafana", "3000"))
    p.append(body(64, 410, [
        "Karvan overview dashboard",
        "anonymous Viewer access",
        "datasource: Prometheus",
        "uid: karvan-prom",
    ], mono_idx=(3,)))

    # Prometheus
    p.append(box(prom_x, prom_w, "Prometheus", "9090", accent=True))
    p.append(body(prom_x + 16, 410, [
        "scrapes 5 jobs every 5 s",
        "path /metrics · timeout 3 s",
        "evaluates alert rules every 5 s",
        "sends firing + resolved alerts",
    ]))

    # Alertmanager
    p.append(box(820, 320, "Alertmanager", "9093"))
    p.append(body(836, 410, [
        "groups by alertname + service",
        "emails oncall@karvan.store",
        "SMTP → mailpit:1025",
        "firing + resolved notices",
    ]))

    # Mailpit
    p.append(box(1210, 242, "Mailpit", "8025"))
    p.append(body(1226, 410, [
        "SMTP :1025 · UI :8025",
        "order emails + alerts",
        "local inbox, no relay",
    ], mono_idx=(0,)))

    # ------------------------------------------------------------------ arrows between boxes
    ay = 430
    p.append(arrow([(312, ay), (396, ay)], color=SYNC, sw=2.2, head_len=10, head_w=5))
    p.append(text(354, ay - 10, "queries", size=18, fill=MUTED, anchor="middle"))
    p.append(arrow([(716, ay), (820, ay)], color=SYNC, sw=2.2, head_len=10, head_w=5))
    p.append(text(768, ay - 10, "firing alerts", size=18, fill=MUTED, anchor="middle"))
    p.append(arrow([(1140, ay), (1210, ay)], color=SYNC, sw=2.2, head_len=10, head_w=5))
    p.append(text(1175, ay - 10, "SMTP", size=18, fill=MUTED, anchor="middle"))

    # order emails: Notification Service -> Mailpit (dashed, event-driven)
    p.append(arrow([(1434, cards_y + cards_h), (1434, box_y - 3)], color=ASYNC, sw=2.4, dash=DASH,
                   head_len=11, head_w=5.4, r=0))
    p.append(text(1420, 319, "order emails", size=18, fill=MUTED, anchor="end"))

    # ------------------------------------------------------------------ alert rules panel
    px, py, pw, ph = 48, 522, 1404, 154
    p.append(card(px, py, pw, ph, rx=12, fill=PAPER_2, stroke=LINE, sw=1.5, shadow=True,
                  shadow_opacity=0.06))
    p.append(text(px + 24, py + 32, "Alert rules", size=21.5, weight=600))
    sub_x = px + 24 + tw("Alert rules", 21.5, "sans", 600) + 14
    p.append(text(sub_x, py + 32, "evaluated by Prometheus every 5 s", size=18.5, fill=MUTED))

    # severity legend
    lx = 1404
    p.append(circle(lx - 192, py + 26, 4.5, fill=TERRA))
    p.append(text(lx - 181, py + 32, "critical", size=17.5, fill=INK_2))
    p.append(circle(lx - 84, py + 26, 4.5, fill=AMBER))
    p.append(text(lx - 73, py + 32, "warning", size=17.5, fill=INK_2))

    alerts = [
        [("KarvanServiceDown", "30s", "critical"), ("KarvanReplicaDown", "30s", "warning"),
         ("KarvanHighErrorRate", "2m", "warning")],
        [("KarvanHighLatencyP95", "2m", "warning"), ("KarvanPaymentFailureRateHigh", "2m", "warning"),
         ("KarvanCircuitBreakerOpen", "20s", "warning")],
        [("KarvanOutboxBacklog", "1m", "warning"), ("KarvanNotificationConsumerDown", "1m", "warning"),
         ("KarvanHighMemoryUsage", "5m", "warning")],
        [("KarvanHighCpuUsage", "5m", "warning")],
    ]
    col_x = [72, 532, 992]
    row_y = [py + 64, py + 86, py + 108, py + 130]
    for r, row in enumerate(alerts):
        for c, (name, dur, sev) in enumerate(row):
            cx0 = col_x[c]
            p.append(circle(cx0 + 5, row_y[r] - 6, 4.2, fill=TERRA if sev == "critical" else AMBER))
            p.append(text(cx0 + 20, row_y[r], name, size=19, fam="mono", fill=INK))
            p.append(text(cx0 + 416, row_y[r], f"for {dur}", size=16.5, fill=MUTED, anchor="end"))

    # ------------------------------------------------------------------ footer
    p.append(line(M, 688, W - M, 688, color=LINE, sw=1.2, opacity=0.9))
    p.append(text(M, 705, "The NGINX gateway exposes no /metrics endpoint and is not scraped.",
                  size=16.5, fill=MUTED))
    p.append(text(W - M, 705, "Prometheus 2.55.1 · Grafana 11.4.0 · Alertmanager 0.27.0",
                  size=16.5, fill=MUTED, anchor="end"))

    body_svg = "\n".join(p)
    desc = ("Observability of Karvan: Prometheus scrapes GET /metrics on the five services every 5 s, "
            "evaluates ten alert rules every 5 s and feeds Grafana (port 3000, datasource uid "
            "karvan-prom, anonymous Viewer). Firing and resolved alerts go to Alertmanager on 9093, "
            "which emails oncall@karvan.store through Mailpit SMTP on 1025; Mailpit also receives "
            "order emails from Notification Service. Metrics are pulled; logs stay on stdout.")
    return svg_doc(W, H, "Karvan observability and alerting", desc, body_svg)


if __name__ == "__main__":
    out = Path(__file__).resolve().parent.parent / "observability.svg"
    out.write_text(build(), encoding="utf-8")
    print(f"wrote {out} ({out.stat().st_size} bytes)")

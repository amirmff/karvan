"""Architecture diagram for Karvan (docs/diagrams/architecture.svg)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from karvan_diagram import *  # noqa: E402,F401,F403


W, H = 1600, 960
M = 48

SYNC = TEAL
ASYNC = "#A86F22"          # amber-brown, readable as a line on paper
DBLINE = "#8F897B"
DASH_ASYNC = "7 6"


def mini_cylinder(cx, top, rw=11, ry=3.6, h=19, fill=STONE, stroke="#8F897B"):
    d = (f"M {cx - rw} {top + ry} L {cx - rw} {top + h - ry} "
         f"A {rw} {ry} 0 0 0 {cx + rw} {top + h - ry} L {cx + rw} {top + ry} Z")
    top_path = (f"M {cx - rw} {top + ry} A {rw} {ry} 0 0 1 {cx + rw} {top + ry} "
                f"A {rw} {ry} 0 0 1 {cx - rw} {top + ry} Z")
    return (
        f'<path d="{d}" fill="{fill}" stroke="{stroke}" stroke-width="1.5" stroke-linejoin="round"/>'
        f'<path d="{top_path}" fill="#F6F2EA" stroke="{stroke}" stroke-width="1.5" stroke-linejoin="round"/>'
    )


def cylinder(cx, y, w, h, name, engine, tables, *, fill=STONE, top_fill="#F6F2EA",
             stroke="#9A9485", name_size=20, table_size=18.5, title_baseline=None):
    x = cx - w / 2
    ry = 14
    body = (f"M {x} {y + ry} L {x} {y + h - ry} A {w / 2} {ry} 0 0 0 {x + w} {y + h - ry} "
            f"L {x + w} {y + ry} Z")
    top = (f"M {x} {y + ry} A {w / 2} {ry} 0 0 1 {x + w} {y + ry} "
           f"A {w / 2} {ry} 0 0 1 {x} {y + ry} Z")
    out = []
    out.append(f'<path d="{body}" fill="{INK}" opacity="0.07" filter="url(#shadow-md)" transform="translate(0,6)"/>')
    out.append(f'<path d="{body}" fill="{fill}" stroke="{stroke}" stroke-width="1.6" stroke-linejoin="round"/>')
    out.append(f'<path d="{top}" fill="{top_fill}" stroke="{stroke}" stroke-width="1.6" stroke-linejoin="round"/>')
    tb = title_baseline if title_baseline is not None else y + 49
    out.append(text(cx, tb, name, size=name_size, fam="mono", weight=700, fill=INK, anchor="middle"))
    out.append(text(cx, tb + 24, engine, size=16.5, fill=MUTED, anchor="middle"))
    ly = tb + 51
    for i, t in enumerate(tables):
        out.append(text(cx, ly + i * 21, t, size=table_size, fam="mono", fill=INK_2, anchor="middle"))
    return "".join(out)


def build():
    p = []

    # ------------------------------------------------------------------ header
    hdr, _ = brand_header(
        M,
        "KARVAN  ·  SYSTEM ARCHITECTURE",
        [("Karvan platform ", False), ("architecture", True)],
        ["Five FastAPI services, each with its own store, behind one API gateway."],
        top=32, title_size=40,
    )
    p.append(hdr)

    # JWT callout (top right)
    jx, jy, jw, jh = 1020, 32, 532, 108
    p.append(rect(jx, jy + 5, jw, jh, rx=12, fill=INK, opacity=0.07, extra='filter="url(#shadow-md)"'))
    p.append(rect(jx, jy, jw, jh, rx=12, fill=TEAL_T, stroke="#B9D6D0", sw=1.4))
    p.append(line(jx + 11, jy + 20, jx + 11, jy + jh - 20, color=TEAL, sw=3.0))
    p.append(text(jx + 26, jy + 28, "JWT, verified locally", size=19, weight=600, fill=TEAL))
    chip, cw = tag(jx + 206, jy + 14, "HS256", size=15.5, fam="mono", weight=700, fill=PAPER_2,
                   stroke="#B9D6D0", text_fill=TEAL_D, padx=7, h=24, rx=6)
    p.append(chip)
    p.append(lines(jx + 26, jy + 56, [
        "User Service signs HS256 access & refresh tokens.",
        "Every service verifies them locally with the shared",
        "secret — no login call per request.",
    ], size=18.5, lh=22, fill=INK_2))
    # hint of the left accent sitting under the text baseline block is fine

    # ------------------------------------------------------------------ entry lane
    ey, eh = 168, 104

    def entry(x, w):
        return card(x, ey, w, eh, rx=12, fill=PAPER_2, stroke=LINE, sw=1.5, shadow=True)

    # Clients
    p.append(entry(48, 230))
    p.append(text(64, 200, "Clients", size=23, weight=600))
    p.append(text(64, 228, "Shoppers & admin", size=19.5, fill=INK_2))
    p.append(text(64, 253, "curl · Swagger · k6", size=17.5, fam="mono", fill=MUTED))

    # Ingress
    p.append(entry(340, 272))
    p.append(text(356, 200, "Kubernetes Ingress", size=21.5, weight=600))
    p.append(text(356, 228, "NGINX · host karvan.local", size=18.5, fill=INK_2))
    p.append(text(356, 253, "/ → gateway:80", size=17.5, fam="mono", fill=MUTED))

    # Gateway
    p.append(entry(676, 328))
    p.append(text(692, 200, "API Gateway", size=23, weight=600))
    p.append(text(692, 228, "NGINX · routes /api/*", size=19, fill=INK_2))
    chip, cw = tag(1004 - 15 - 54.6, 206, "8080", size=16.5, fam="mono", weight=700, fill=AMBER_T,
                   stroke=AMBER_L, text_fill=INK, padx=8, h=26, rx=7)
    p.append(chip)
    p.append(text(692, 253, "gateway for Compose + Kubernetes", size=18.5, fill=MUTED))

    # entry arrows
    p.append(arrow([(278, 220), (340, 220)], color=SYNC, sw=2.2, head_len=10, head_w=5))
    p.append(text(309, 209, "HTTP", size=16.5, weight=600, fill=MUTED, anchor="middle", tracking=1.2))
    p.append(arrow([(612, 220), (676, 220)], color=SYNC, sw=2.2, head_len=10, head_w=5))
    p.append(text(644, 209, "HTTP", size=16.5, weight=600, fill=MUTED, anchor="middle", tracking=1.2))

    # ------------------------------------------------------------------ gateway fan-out
    centers = [178, 478, 799, 1118, 1419]
    bus_y, card_top, card_bot = 300, 344, 540
    p.append(line(840, 272, 840, bus_y, color=SYNC, sw=2.0))
    p.append(line(centers[0], bus_y, centers[-1], bus_y, color=SYNC, sw=2.0))
    p.append(circle(840, bus_y, 3.6, fill=SYNC))
    for cx in centers:
        p.append(arrow([(cx, bus_y), (cx, card_top - 4)], color=SYNC, sw=2.0, head_len=9.5,
                       head_w=4.6, r=0))
    p.append(text(1552, 289, "routes /api/* to five services", size=18, fill=MUTED, anchor="end"))

    # ------------------------------------------------------------------ service cards
    cards = {
        "user": dict(x=48, w=260, title="User Service", port="8001", tag="Identity & accounts",
                     desc=["Accounts & profiles", "Argon2id password hashes",
                           "Signs HS256 JWT access &", "refresh tokens"]),
        "product": dict(x=351, w=254, title="Product Service", port="8002", tag="Product catalog",
                        desc=["Catalog CRUD, search &", "filter, pagination",
                              "MongoDB · products", "GET /products?q=…"], hint=True),
        "order": dict(x=648, w=302, title="Order Service", port="8003", tag="Checkout orchestration",
                      desc=["Checkout, totals & tracking", "Calls Product and Payment",
                            "Outbox publisher · 1 s poll", "POST /orders · /orders/{id}"], hint=True),
        "payment": dict(x=993, w=250, title="Payment Service", port="8004", tag="Payment simulator",
                        desc=["Simulated processor", "Idempotent payment API",
                              "Stores succeeded / failed", "POST /payments"], hint=True),
        "notification": dict(x=1286, w=266, title="Notification Service", port="8005", tag="Email composer",
                             desc=["RabbitMQ consumer", "Dedupes by event_id",
                                   "Renders & sends email", "GET /notifications"], hint=True),
    }
    for key, c in cards.items():
        x, w = c["x"], c["w"]
        is_order = key == "order"
        fill = "#F1F8F6" if is_order else PAPER_2
        stroke = TEAL_L if is_order else LINE
        p.append(card(x, card_top, w, card_bot - card_top, rx=13, fill=fill, stroke=stroke,
                      sw=1.6 if is_order else 1.5, shadow=True, shadow_opacity=0.06))
        p.append(text(x + 16, 377, c["title"], size=22, weight=600))
        p.append(text(x + 16, 406, c["tag"], size=19, weight=600, fill=TEAL if not is_order else TEAL_D))
        chip, cw = tag(x + w - 15 - (len(c["port"]) * 9.35 + 16), 392, c["port"], size=16.5, fam="mono",
                       weight=700, fill=AMBER_T, stroke=AMBER_L, text_fill=INK, padx=8, h=26, rx=7)
        p.append(chip)
        for i, ln in enumerate(c["desc"]):
            if c.get("hint") and i == 3:
                p.append(text(x + 16, 514, ln, size=18, fam="mono", fill=MUTED))
            else:
                p.append(text(x + 16, 440 + i * 24.5, ln, size=19.5, fill=INK_2))

    # ------------------------------------------------------------------ DB connectors
    db_top, db_bot = 646, 778
    for cx in (178, 382, 799, 1085, 1419):
        p.append(line(cx, card_bot, cx, db_top, color=DBLINE, sw=1.8))
        p.append(circle(cx, db_top, 2.8, fill=DBLINE))

    # ------------------------------------------------------------------ databases
    p.append(cylinder(178, db_top, 204, 132, "karvan_users", "PostgreSQL 16", ["users"]))
    p.append(cylinder(478, db_top, 232, 132, "karvan_products", "MongoDB 7", ["products · collection"]))
    p.append(cylinder(799, db_top, 312, 132, "karvan_orders", "PostgreSQL 16",
                      ["orders, order_items", "order_events, outbox_events"]))
    p.append(cylinder(1118, db_top, 212, 132, "karvan_payments", "PostgreSQL 16", ["payments"]))
    p.append(cylinder(1419, db_top, 246, 132, "karvan_notifications", "PostgreSQL 16", ["notifications"]))

    # ------------------------------------------------------------------ synchronous flows (Order -> Product / Payment)
    p.append(arrow([(700, card_bot), (700, 560), (572, 560), (572, card_bot)], color=SYNC, sw=2.4,
                   head_len=12, head_w=5.6, r=9))
    lx = 636
    p.append(text(lx, 588, "GET /products/{id}", size=20, fam="mono", weight=700, anchor="middle"))
    p.append(text(lx, 610, "REST · 1.5 s timeout", size=18.5, fill=INK_2, anchor="middle"))
    p.append(text(lx, 632, "2 attempts on timeout / 502–504", size=18.5, fill=INK_2, anchor="middle"))

    p.append(arrow([(860, card_bot), (860, 560), (1016, 560), (1016, card_bot)], color=SYNC, sw=2.4,
                   head_len=12, head_w=5.6, r=9))
    rx = 940
    p.append(text(rx, 588, "POST /payments", size=20, fam="mono", weight=700, anchor="middle"))
    p.append(text(rx, 610, "Idempotency-Key: order id", size=18.5, fam="mono", fill=INK_2, anchor="middle"))
    p.append(text(rx, 632, "3 attempts · circuit breaker", size=18.5, fill=INK_2, anchor="middle"))

    # ------------------------------------------------------------------ async lane
    # Order outbox -> RabbitMQ
    p.append(arrow([(955, 700), (986, 700), (986, 838)], color=ASYNC, sw=2.5, dash=DASH_ASYNC,
                   head_len=12, head_w=5.8, r=10))
    p.append(text(962, 802, "outbox publisher", size=18.5, fill=INK_2, anchor="end", weight=600))
    p.append(text(962, 824, "order.paid · order.payment_failed", size=18, fam="mono", fill=INK_2, anchor="end"))

    # RabbitMQ node
    rx0, rw = 704, 330
    p.append(rect(rx0, 838 + 5, rw, 92, rx=12, fill=INK, opacity=0.07, extra='filter="url(#shadow-md)"'))
    p.append(rect(rx0, 838, rw, 92, rx=12, fill=AMBER_T, stroke=AMBER_L, sw=1.5))
    p.append(text(rx0 + 16, 868, "RabbitMQ", size=22, weight=600, fill=INK))
    p.append(text(rx0 + 16, 892, "exchange karvan.events · topic", size=17.5, fam="mono", fill=INK_2))
    p.append(text(rx0 + 16, 915, "queue notification-service", size=17.5, fam="mono", fill=INK_2))

    # RabbitMQ -> Notification (consumes)
    p.append(arrow([(1034, 884), (1254, 884), (1254, 430), (1286, 430)], color=ASYNC, sw=2.5,
                   dash=DASH_ASYNC, head_len=12, head_w=5.8, r=11))
    p.append(text(1082, 873, "consumes", size=18, fill=MUTED))

    # Notification -> Mailpit (SMTP)
    p.append(arrow([(1286, 492), (1272, 492), (1272, 902), (1300, 902)], color=ASYNC, sw=2.5,
                   dash=DASH_ASYNC, head_len=12, head_w=5.8, r=9))
    p.append(text(1281, 606, "SMTP :1025", size=17.5, fam="mono", fill=INK_2))

    # Mailpit node
    mx0, mw = 1300, 252
    p.append(rect(mx0, 838 + 5, mw, 92, rx=12, fill=INK, opacity=0.07, extra='filter="url(#shadow-md)"'))
    p.append(rect(mx0, 838, mw, 92, rx=12, fill=PAPER_2, stroke=LINE, sw=1.5))
    p.append(text(mx0 + 16, 868, "Mailpit", size=22, weight=600))
    chip, cw = tag(mx0 + mw - 15 - 44.4, 850, "8025", size=15.5, fam="mono", weight=700, fill=TEAL_T,
                   stroke="#B9D6D0", text_fill=TEAL_D, padx=7, h=24, rx=6)
    p.append(chip)
    p.append(text(mx0 + 16, 892, "SMTP :1025 · UI :8025", size=17.5, fam="mono", fill=INK_2))
    p.append(text(mx0 + 16, 915, "order + alert emails", size=18, fill=MUTED))

    # ------------------------------------------------------------------ legend (bottom left)
    lgx, lgy = 48, 838
    p.append(text(lgx, 856, "LEGEND", size=16.5, weight=600, fill=TEAL, tracking=2.0))
    ay = 884
    p.append(arrow([(lgx, ay), (lgx + 44, ay)], color=SYNC, sw=2.2, head_len=10, head_w=5, r=0))
    p.append(text(lgx + 54, ay + 6, "Synchronous REST call", size=18, fill=INK_2))
    p.append(arrow([(320, ay), (364, ay)], color=ASYNC, sw=2.5, dash=DASH_ASYNC, head_len=11,
                   head_w=5.4, r=0))
    p.append(text(374, ay + 6, "Asynchronous message", size=18, fill=INK_2))

    ay2 = 916
    p.append(mini_cylinder(lgx + 11, ay2 - 17, rw=11, ry=3.4, h=19))
    p.append(text(lgx + 34, ay2 + 6, "Service-owned database", size=18, fill=INK_2))
    p.append(text(320, ay2 + 6, "Retry + circuit breaker on outbound calls", size=18, fill=INK_2))

    body = "\n".join(p)
    desc = ("Architecture of Karvan: shoppers and admin clients reach the NGINX API gateway through a "
            "Kubernetes ingress or directly in Compose; the gateway routes to five FastAPI services, each "
            "with a private database. Order Service calls Product and Payment synchronously and publishes "
            "order events through its outbox to RabbitMQ for Notification Service, which sends email to "
            "Mailpit. JWTs are verified locally by every service.")
    return svg_doc(W, H, "Karvan platform architecture", desc, body)


if __name__ == "__main__":
    out = Path(__file__).resolve().parent.parent / "architecture.svg"
    out.write_text(build(), encoding="utf-8")
    print(f"wrote {out} ({out.stat().st_size} bytes)")

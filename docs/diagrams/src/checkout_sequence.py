"""Checkout sequence diagram for Karvan (docs/diagrams/checkout-sequence.svg)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from karvan_diagram import *  # noqa: E402,F401,F403


W, H = 1500, 1010
M = 44

SYNC = TEAL
ASYNC = "#A86F22"
RET = "#69777B"
RET_DASH = "5 5"
ASYNC_DASH = "7 6"
INK_SOFT = "#26343A"

STYLE = {
    "sync": dict(color=SYNC, sw=2.3, dash=None, head="filled", head_len=11.5, head_w=5.4),
    "async": dict(color=ASYNC, sw=2.5, dash=ASYNC_DASH, head="filled", head_len=12.0, head_w=5.8),
    "return": dict(color=RET, sw=1.7, dash=RET_DASH, head="open", head_len=10.0, head_w=4.8),
}
BADGE = {
    "sync": dict(fill=TEAL, text=PAPER, stroke=None),
    "async": dict(fill=ASYNC, text=PAPER, stroke=None),
    "return": dict(fill=PAPER, text="#58666B", stroke="#8D989B"),
}

# column centres, left to right: Order DB sits next to Order Service so its
# short lattice of calls is readable; the rest follows the request's journey.
CENTERS = [118, 276, 434, 592, 750, 908, 1066, 1224, 1382]
CLIENT, GATEWAY, ORDER, ORDERDB, PRODUCT, PAYMENT, RABBIT, NOTIFY, MAILPIT = range(9)

BOX_Y, BOX_H, BOX_W = 152, 84, 150
LIFE_TOP, LIFE_BOT = 236, 966

LINE_STEP = 20.5


def seg(text_, fam="sans", weight=400, fill=None):
    return (text_, fam, weight, fill)


def L(*parts, size=20, lh=None):
    return {"parts": list(parts), "size": size}


def line_w(ln):
    return sum(tw(p[0], ln["size"], p[1], p[2]) for p in ln["parts"])


def label_block(cx, y, lines_, *, gap=13, pad=9, min_left=None, max_right=None, left=None,
                plate=True):
    """A paper plate holding a centred label block above an arrow at y."""
    widths = [line_w(ln) for ln in lines_]
    maxw = max(widths)
    if left is not None:
        cx = left + maxw / 2
    if min_left is not None:
        cx = max(cx, min_left + pad + maxw / 2)
    if max_right is not None:
        cx = min(cx, max_right - pad - maxw / 2)
    n = len(lines_)
    last_base = y - gap
    first_base = last_base - (n - 1) * LINE_STEP
    top = first_base - lines_[0]["size"] * 0.86 - 2
    bottom = last_base + lines_[-1]["size"] * 0.28 + 2
    out = []
    if plate:
        out.append(rect(cx - maxw / 2 - pad, top, maxw + 2 * pad, bottom - top, rx=7, fill=PAPER))
    for i, ln in enumerate(lines_):
        base = first_base + i * LINE_STEP
        size = ln["size"]
        x = cx - widths[i] / 2
        for p in ln["parts"]:
            s, fam, weight = p[0], p[1], p[2]
            fill = p[3] if len(p) > 3 and p[3] else ln.get("fill", INK)
            out.append(text(x, base, s, size=size, fam=fam, weight=weight, fill=fill))
            x += tw(s, size, fam, weight)
    return "".join(out)


def free_note(cx, top, lines_, *, padx=10, pady=7, plate=True, fill=PAPER, maxw=None):
    """A small label block below an arrow, top-aligned."""
    widths = [line_w(ln) for ln in lines_]
    w = max(widths)
    if maxw is not None:
        w = min(w, maxw)
    if plate:
        out = [rect(cx - w / 2 - padx, top, w + 2 * padx, pady + (len(lines_) - 1) * 22 + 22 + pady,
                    rx=7, fill=fill)]
    else:
        out = []
    base = top + pady + 15
    for i, ln in enumerate(lines_):
        x = cx - widths[i] / 2
        for p in ln["parts"]:
            s, fam, weight = p[0], p[1], p[2]
            fill_ = p[3] if len(p) > 3 and p[3] else ln.get("fill", INK_2)
            out.append(text(x, base + i * 22, s, size=ln["size"], fam=fam, weight=weight, fill=fill_))
            x += tw(s, ln["size"], fam, weight)
    return "".join(out)


def message(y, src, dst, lines_=None, *, kind="sync", num=None, cx=None, min_left=None,
            left=None, gap=13):
    c1, c2 = CENTERS[src], CENTERS[dst]
    st = STYLE[kind]
    out = [arrow([(c1, y), (c2, y)], color=st["color"], sw=st["sw"], dash=st["dash"],
                 head=st["head"], head_len=st["head_len"], head_w=st["head_w"], r=0)]
    if lines_:
        out.append(label_block(cx if cx is not None else (c1 + c2) / 2, y, lines_, gap=gap,
                               min_left=min_left, left=left))
    if num is not None:
        b = BADGE[kind]
        bx = c1 + (17 if c2 > c1 else -17)
        out.append(circle(bx, y, 10.5, fill=b["fill"], stroke=b["stroke"], sw=1.3 if b["stroke"] else None))
        out.append(text(bx, y + 14 * 0.34, str(num), size=14, weight=700, fill=b["text"], anchor="middle"))
    return "".join(out)


def participant_svg(idx, title_lines, sub, style, sub_fam="mono"):
    cx = CENTERS[idx]
    x = cx - BOX_W / 2
    fill, stroke, sw, tfill, sfill, lcol, lsw = style
    out = []
    out.append(line(cx, BOX_Y + BOX_H, cx, LIFE_BOT, color=lcol, sw=lsw))
    out.append(rect(x, BOX_Y + 4, BOX_W, BOX_H, rx=11, fill=INK, opacity=0.07,
                    extra='filter="url(#shadow-md)"'))
    out.append(rect(x, BOX_Y, BOX_W, BOX_H, rx=11, fill=fill, stroke=stroke, sw=sw))
    if len(title_lines) == 2:
        out.append(text(cx, BOX_Y + 27, title_lines[0], size=20, weight=600, fill=tfill, anchor="middle"))
        out.append(text(cx, BOX_Y + 48, title_lines[1], size=20, weight=600, fill=tfill, anchor="middle"))
        out.append(text(cx, BOX_Y + 70, sub, size=15.5, fam=sub_fam, fill=sfill, anchor="middle"))
    else:
        out.append(text(cx, BOX_Y + 37, title_lines[0], size=20, weight=600, fill=tfill, anchor="middle"))
        out.append(text(cx, BOX_Y + 62, sub, size=15.5, fam=sub_fam, fill=sfill, anchor="middle"))
    return "".join(out)


def side_note(x, y, w, title, body, *, tone="info"):
    if tone == "warn":
        fill, stroke, accent, tfill = "#FCF1EC", "#EBCFC3", TERRA, TERRA_D
    else:
        fill, stroke, accent, tfill = PAPER_2, LINE, TEAL, TEAL_D
    inner = w - 36
    rows = wrap(body, inner, 18)
    for r in rows:
        if tw(r, 18) > inner + 0.5:
            raise AssertionError(f"side note line too wide: {r}")
    heading_base = y + 28
    first = y + 53
    lh = 22
    last = first + (len(rows) - 1) * lh
    h = (last - y) + 17
    out = [rect(x, y + 3, w, h, rx=11, fill=INK, opacity=0.05, extra='filter="url(#shadow-md)"'),
           rect(x, y, w, h, rx=11, fill=fill, stroke=stroke, sw=1.4),
           rect(x + 1.5, y + 11, 4, h - 22, rx=2, fill=accent),
           text(x + 18, heading_base, title, size=19, weight=600, fill=tfill)]
    for i, r in enumerate(rows):
        out.append(text(x + 18, first + i * lh, r, size=18, fill=INK_2))
    return "".join(out), y + h


def build():
    p = []

    # ------------------------------------------------------------------ header
    hdr, _ = brand_header(
        M,
        "KARVAN  ·  CHECKOUT WALKTHROUGH",
        [("Placing an order, ", False), ("step by step", True)],
        ["Happy path from POST /api/orders to the order email; payment failure and open-circuit branches sit in the margins."],
        top=24, title_size=37,
    )
    p.append(hdr)

    # legend (top right)
    leg_y = 54
    sample_y = 48
    items = [("sync", "synchronous call"), ("async", "async message"), ("return", "return")]
    lab_w = [tw(lbl, 18) for _, lbl in items]
    total = sum(40 + 8 + w for w in lab_w) + 24 * (len(items) - 1)
    x = W - M - total
    for (kind, lbl), wl in zip(items, lab_w):
        st = STYLE[kind]
        p.append(arrow([(x, sample_y), (x + 40, sample_y)], color=st["color"], sw=st["sw"],
                       dash=st["dash"], head=st["head"], head_len=st["head_len"] - 1.5,
                       head_w=st["head_w"] - 0.6, r=0))
        p.append(text(x + 48, leg_y, lbl, size=18, fill=INK_2))
        x += 40 + 8 + wl + 24
    p.append(text(W - M, 84, "numbered in order · terracotta notes mark failure branches",
                  size=16.5, fill=MUTED, anchor="end"))

    # ------------------------------------------------------------------ participants
    LIFELINE = "#C9C2B4"
    white = (PAPER_2, LINE, 1.5, INK, MUTED, LIFELINE, 1.4)
    stone = (STONE, "#A19A8B", 1.5, INK, MUTED, "#B9B2A3", 1.4)
    teal_t = (TEAL_T, TEAL_L, 1.5, INK, MUTED, "#B5CEC9", 1.4)
    amber_t = (AMBER_T, AMBER_L, 1.5, INK, AMBER_D, "#D8BC8C", 1.4)
    order_st = (TEAL, "#164F4B", 1.7, PAPER, "#CFE5E1", TEAL, 1.8)

    p.append(participant_svg(CLIENT, ["Client"], "shopper or admin", white, sub_fam="sans"))
    p.append(participant_svg(GATEWAY, ["Gateway"], "NGINX · :8080", teal_t))
    p.append(participant_svg(ORDER, ["Order", "Service"], ":8003", order_st))
    p.append(participant_svg(ORDERDB, ["Order DB"], "karvan_orders", stone))
    p.append(participant_svg(PRODUCT, ["Product", "Service"], ":8002", white))
    p.append(participant_svg(PAYMENT, ["Payment", "Service"], ":8004", white))
    p.append(participant_svg(RABBIT, ["RabbitMQ"], "karvan.events", amber_t))
    p.append(participant_svg(NOTIFY, ["Notification", "Service"], ":8005", white))
    p.append(participant_svg(MAILPIT, ["Mailpit"], "SMTP :1025", white))

    # ------------------------------------------------------------------ messages
    # 1-2  intake
    p.append(message(272, CLIENT, GATEWAY, [
        L(seg("POST /api/orders", "mono", 700), seg(" · Bearer JWT", "sans", 400), size=20),
    ], num=1))
    p.append(message(306, GATEWAY, ORDER, [
        L(seg("forwards to ", "sans", 400), seg("order-service:8003", "mono", 600), size=20),
    ], num=2))

    # 3-4  product validation
    p.append(message(364, ORDER, PRODUCT, [
        L(seg("GET /products/{id}", "mono", 700), seg(" · REST, per line item", "sans", 400), size=20),
        L(seg("timeout 1.5 s · 2 attempts on timeout / 502–504", "sans", 400, INK_2), size=18),
    ], num=3))
    p.append(message(402, PRODUCT, ORDER, [
        L(seg("200 product snapshot", "sans", 400, INK_2), size=20),
    ], kind="return", num=4))

    # 5  insert pending order
    p.append(message(464, ORDER, ORDERDB, [
        L(seg("INSERT order", "mono", 700), seg(" · ", "mono", 400), seg("PAYMENT_PENDING", "mono", 600, TEAL_D), size=20),
        L(seg("+ ", "sans", 600), seg("order.created", "mono", 600), seg(" event", "sans", 400), size=18),
    ], num=5, cx=520, min_left=372))

    # 6-7  charge
    p.append(message(544, ORDER, PAYMENT, [
        L(seg("POST ", "mono", 400), seg("/payments", "mono", 700), seg(" · ", "sans", 400),
          seg("Idempotency-Key", "mono", 600), seg(" = order id", "sans", 400), size=20),
        L(seg("3 attempts on timeout / 5xx — declines are never retried", "sans", 400, INK_2), size=18),
        L(seg("circuit breaker opens after 3 failed calls · 15 s recovery", "sans", 400, INK_2), size=18),
    ], num=6))
    p.append(message(598, PAYMENT, ORDER, [
        L(seg("201 payment", "mono", 600), seg(" · stored ", "sans", 400),
          seg("succeeded", "mono", 600), seg(" / ", "sans", 400), seg("failed", "mono", 600), size=20),
    ], kind="return", num=7))

    # tok_timeout annotation under message 7
    p.append(free_note(692, 610, [
        L(seg("tok_timeout", "mono", 700, AMBER_D),
          seg(" — payment committed first; the reply arrives 4 s late.", "sans", 400, INK_2), size=18),
        L(seg("The 1.5 s timeout retries; the same key replays the stored payment.", "sans", 400, INK_2), size=18),
    ]))

    # 8  finalise order + outbox in one transaction
    p.append(message(720, ORDER, ORDERDB, [
        L(seg("UPDATE order", "mono", 600), seg(" → ", "sans", 400), seg("PAID", "mono", 700, TEAL_D),
          seg(" | ", "sans", 400), seg("PAYMENT_FAILED", "mono", 700, TERRA_D), size=20),
        L(seg("+ payment event + outbox row · one transaction", "sans", 400, INK_2), size=18),
    ], num=8, cx=548, min_left=372))

    # 9-10  response
    p.append(message(762, ORDER, GATEWAY, [
        L(seg("201 Order", "mono", 700), seg(" — ", "sans", 400), seg("PAID", "mono", 600, TEAL_D),
          seg(" or ", "sans", 400), seg("PAYMENT_FAILED", "mono", 600, TERRA_D),
          seg("; still 201", "sans", 600), size=20),
    ], kind="return", num=9))
    p.append(message(802, GATEWAY, CLIENT, [
        L(seg("201 Created", "mono", 600), seg(" → shopper", "sans", 400), size=20),
    ], kind="return", num=10))

    # 11  outbox publisher -> RabbitMQ
    p.append(message(870, ORDER, RABBIT, [
        L(seg("outbox publisher", "sans", 600), seg(" · publishes ", "sans", 400),
          seg("order.paid", "mono", 700), seg(" / ", "sans", 400),
          seg("order.payment_failed", "mono", 700), size=20),
        L(seg("exchange ", "sans", 400), seg("karvan.events", "mono", 600),
          seg(" · routing key = event type · polled every 1 s", "sans", 400, INK_2), size=18),
    ], kind="async", num=11))

    # 12  RabbitMQ -> Notification
    p.append(message(908, RABBIT, NOTIFY, [
        L(seg("consumes", "sans", 600), seg(" · dedupe by ", "sans", 400),
          seg("event_id", "mono", 600), seg(" · render email", "sans", 400), size=20),
    ], kind="async", num=12))

    # 13  Notification -> Mailpit
    p.append(message(946, NOTIFY, MAILPIT, [
        L(seg("SMTP :1025", "mono", 700), seg(" · order email", "sans", 400), size=20),
    ], kind="async", num=13))

    # ------------------------------------------------------------------ margin notes (left)
    x0, w0 = M, 316
    n1, b1 = side_note(x0, 300, w0, "Validate, then price",
                       "Each line: product exists and stock covers the quantity; orders are USD only. "
                       "Totals = subtotal + shipping. Shipping is 599¢ below 10,000¢, free at or above.",
                       tone="info")
    p.append(n1)
    n2, b2 = side_note(x0, b1 + 12, w0, "Payment failure",
                       "The order is saved as PAYMENT_FAILED; the response is still 201 and a failure email is sent.",
                       tone="warn")
    p.append(n2)
    n3, b3 = side_note(x0, b2 + 12, w0, "Open circuit",
                       "No payment call is made; the failure is recorded fast as PAYMENT_FAILED.",
                       tone="warn")
    p.append(n3)
    if b3 > 720:
        print(f"WARN: side notes end at {b3:.1f} (R9 label starts ~731)")

    # ------------------------------------------------------------------ footer
    fy = 993
    p.append(line(M, fy - 21, W - M, fy - 21, color=LINE, sw=1.2, opacity=0.9))
    p.append(text(M, fy, "Steps 11–13 are decoupled from the request: the outbox row is the hand-off.",
                  size=17, fill=MUTED))
    p.append(text(W - M, fy, "Failed email: 3 attempts, then nack → karvan.dlx → notification-service.dead",
                  size=17, fill=MUTED, anchor="end"))

    body = "\n".join(p)
    desc = ("Checkout sequence for Karvan. The client posts to the gateway, which forwards to Order Service. "
            "Order Service validates line items against Product Service, computes subtotal plus shipping, "
            "inserts a PAYMENT_PENDING order, charges Payment Service idempotently (Idempotency-Key is the "
            "order id), then updates the order and writes the outbox row in one transaction. The 201 response "
            "goes back through the gateway even when payment failed. An outbox publisher publishes order.paid "
            "or order.payment_failed to RabbitMQ; Notification Service consumes, dedupes by event_id, renders "
            "and emails via SMTP to Mailpit. Failure and open-circuit notes sit in the left margin.")
    return svg_doc(W, H, "Placing an order, step by step", desc, body)


if __name__ == "__main__":
    out = Path(__file__).resolve().parent.parent / "checkout-sequence.svg"
    out.write_text(build(), encoding="utf-8")
    print(f"wrote {out} ({out.stat().st_size} bytes)")

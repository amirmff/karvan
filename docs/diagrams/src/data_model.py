"""Data model diagram for Karvan (docs/diagrams/data-model.svg)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from karvan_diagram import *  # noqa: E402,F401,F403


W, H = 1600, 1120
M = 48

ROW = 23.0
TB_HEAD = 30.0
TB_PAD = 8.0
HEAD_H = 60.0
PANEL_PAD = 14.0

T_BORDER = "#D9D2C4"
ROW_INK = "#243137"
MUTED_BADGE = "#E3F0EC"

# tints: (panel fill, panel stroke, accent ink)
TINT = {
    "users": ("#E9F2EF", "#BDD8D2", TEAL),
    "products": ("#F8EEDB", "#E5CFA8", AMBER_D),
    "orders": ("#F8EAE2", "#E8C8B8", TERRA_D),
    "payments": ("#EFEBE2", "#D9D1C2", "#6E6450"),
    "notifications": ("#E8EFEC", "#C5D5CF", TEAL_D),
}


def fit(label, width, limit, what=""):
    if width > limit + 0.25:
        raise AssertionError(f"{what}: '{label}' is {width:.1f}px, limit {limit:.1f}px")


def tb_height(n):
    return TB_HEAD + n * ROW + TB_PAD


_BADGE = {
    "PK": (TEAL, PAPER, None),
    "UQ": ("#DDEBE7", TEAL_D, "#B5D2CC"),
    "FK": ("#F7E2D9", TERRA_D, "#E5C2B2"),
}


def badge(x_right, base, kind, size=14.5, h=20, padx=6):
    fill, fg, stroke = _BADGE[kind]
    w = tw(kind, size, "mono", 700, tracking=0.5) + 2 * padx
    x = x_right - w
    y = base - 15.1
    out = [rect(x, y, w, h, rx=5, fill=fill, stroke=stroke, sw=1.1 if stroke else None),
           text(x + w / 2, y + h / 2 + size * 0.34, kind, size=size, fam="mono", weight=700,
                fill=fg, anchor="middle", tracking=0.5)]
    return "".join(out), w


def crow_foot(x1, x2, y, color="#6B777A"):
    """Quiet 1-to-many connector: a line from the parent, a crow's foot at the child."""
    fan = x2 - 11
    out = [
        line(x1, y, fan, y, color=color, sw=1.8),
        f'<path d="M {n(fan)} {n(y)} L {n(x2)} {n(y - 7.5)} M {n(fan)} {n(y)} L {n(x2)} {n(y)} '
        f'M {n(fan)} {n(y)} L {n(x2)} {n(y + 7.5)}" fill="none" stroke="{color}" '
        f'stroke-width="1.8" stroke-linecap="round"/>',
        text(x1 + 8, y - 9, "1", size=16.5, fam="mono", weight=600, fill=INK_2),
    ]
    return "".join(out)


def mini_db(cx, top, rw=10, ry=3.4, h=20, fill=PAPER_2, stroke="#8F897B"):
    d = (f"M {n(cx - rw)} {n(top + ry)} L {n(cx - rw)} {n(top + h - ry)} "
         f"A {n(rw)} {n(ry)} 0 0 0 {n(cx + rw)} {n(top + h - ry)} L {n(cx + rw)} {n(top + ry)} Z")
    t = (f"M {n(cx - rw)} {n(top + ry)} A {n(rw)} {n(ry)} 0 0 1 {n(cx + rw)} {n(top + ry)} "
         f"A {n(rw)} {n(ry)} 0 0 1 {n(cx - rw)} {n(top + ry)} Z")
    return (f'<path d="{d}" fill="{fill}" stroke="{stroke}" stroke-width="1.5" stroke-linejoin="round"/>'
            f'<path d="{t}" fill="#F6F2EA" stroke="{stroke}" stroke-width="1.5" stroke-linejoin="round"/>')


def panel_frame(x, y, w, h, key):
    fill, stroke, _ = TINT[key]
    return (
        f'<rect x="{n(x)}" y="{n(y + 4)}" width="{n(w)}" height="{n(h)}" rx="14" fill="{INK}" '
        f'opacity="0.055" filter="url(#shadow-md)"/>'
        + rect(x, y, w, h, rx=14, fill=fill, stroke=stroke, sw=1.5)
    )


def panel_header(x, y, w, key, dbname, engine, owner):
    _, _, accent = TINT[key]
    out = [mini_db(x + PANEL_PAD + 10, y + 9, stroke=accent)]
    out.append(text(x + PANEL_PAD + 30, y + 30, dbname, size=21, fam="mono", weight=700, fill=INK))
    sub = f"{engine} · owned by {owner}"
    fit(sub, tw(sub, 15.5, "sans", 400), w - 2 * PANEL_PAD, f"{key} db subline")
    out.append(text(x + PANEL_PAD, y + 51, sub, size=15.5, fill=MUTED))
    return "".join(out)


def table_card(x, y, w, name, rows, kind="TABLE", fn_label=None, kind_w=None):
    """rows: list of (column, badge-kind-or-None)."""
    h = tb_height(len(rows))
    out = [card(x, y, w, h, rx=10, fill=PAPER_2, stroke=T_BORDER, sw=1.3, shadow=False)]
    out.append(text(x + 14, y + 22, name, size=20, fam="mono", weight=700, fill=INK))
    if kind:
        kw = tw(kind, 14, "sans", 600, tracking=1.4)
        kx = x + w - 14 - kw
        fit(name, tw(name, 20, "mono", 700) + 14 + 12 + kw, w - 16, f"{name} header")
        out.append(text(kx, y + 21, kind, size=14, weight=600, fill=MUTED, tracking=1.4))
    out.append(line(x + 8, y + TB_HEAD - 1, x + w - 8, y + TB_HEAD - 1, color="#E4DED1", sw=1.1))
    for i, (col, mark) in enumerate(rows):
        base = y + TB_HEAD + 16.5 + i * ROW
        row_top = y + TB_HEAD + i * ROW
        badge_w = 0.0
        if mark == "FK":
            out.append(rect(x + 6, row_top + 0.5, w - 12, ROW - 1.5, rx=5, fill="#FBEDE6"))
        if mark:
            b_svg, badge_w = badge(x + w - 14, base, mark)
            out.append(b_svg)
        lw = tw(col, 20, "mono", 400)
        limit = w - 14 - 14 - (badge_w + 10 if mark else 0)
        fit(col, lw, limit, f"{name}.{col}")
        out.append(text(x + 14, base, col, size=20, fam="mono", fill=ROW_INK))
    return "".join(out), h


def notes_card(x, y, w, heading, groups, accent=TEAL):
    """A small editorial note card. groups: list of lists of lines."""
    lh = 23
    out = []
    inner_x = x + 18
    body_y = y + 60
    line_i = 0
    body = []
    for gi, group in enumerate(groups):
        if gi:
            body_y += 7
        for ln in group:
            fit(ln, tw(ln, 18.5), w - 36, "notes")
            body.append(text(inner_x, body_y, ln, size=18.5, fill=INK_2))
            body_y += lh
    last = body_y - lh
    h = (last - y) + 20
    out.append(card(x, y, w, h, rx=12, fill=PAPER_2, stroke=LINE, sw=1.5, shadow=True,
                    shadow_opacity=0.06))
    out.append(rect(x, y, 5, h, rx=2.5, fill=accent))
    out.append(text(inner_x, y + 33, heading, size=20, weight=600, fill=INK))
    out.extend(body)
    return "".join(out), h


def build():
    p = []

    # ------------------------------------------------------------------ header
    hdr, _ = brand_header(
        M,
        "KARVAN  ·  DATA MODEL",
        [("Data model ", False), ("& store ownership", True)],
        ["Each service owns one store; there are no cross-service foreign keys — IDs are application-level references."],
        top=26, title_size=37,
    )
    p.append(hdr)

    # header legend (right)
    right = 1552
    size = 18
    items = [("PK", "primary key"), ("UQ", "unique"), ("FK", "foreign key")]
    total = sum(tw(k, 14.5, "mono", 700, tracking=0.5) + 12 + 6 + tw(lbl, size) for k, lbl in items) + 22 * 2
    x0 = right - total
    for i, (k, lbl) in enumerate(items):
        b_svg, bw = badge(x0 + tw(k, 14.5, "mono", 700, tracking=0.5) + 12, 56, k)
        p.append(b_svg)
        p.append(text(x0 + tw(k, 14.5, "mono", 700, tracking=0.5) + 12 + 6, 56, lbl, size=size, fill=INK_2))
        x0 += tw(k, 14.5, "mono", 700, tracking=0.5) + 12 + 6 + tw(lbl, size) + 22

    # crow's foot legend sample
    foot_text = "one-to-many FK · same database"
    fw = 54 + 10 + tw(foot_text, size)
    fx = right - fw
    p.append(text(fx, 79, "1", size=15.5, fam="mono", fill=MUTED))
    p.append(line(fx + 12, 86, fx + 44, 86, color="#6B777A", sw=1.8))
    p.append(f'<path d="M {fx + 44} 86 L {fx + 54} 79.5 M {fx + 44} 86 L {fx + 54} 86 '
             f'M {fx + 44} 86 L {fx + 54} 92.5" fill="none" stroke="#6B777A" stroke-width="1.8" stroke-linecap="round"/>')
    p.append(text(fx + 64, 92, foot_text, size=size, fill=INK_2))

    # ------------------------------------------------------------------ column 1: users + payments
    uy = 156
    u_rows = [("id", "PK"), ("email", "UQ"), ("password_hash", None), ("full_name", None),
              ("phone", None), ("address_line", None), ("city", None), ("postal_code", None),
              ("country", None), ("role", None), ("created_at", None), ("updated_at", None)]
    u_h = HEAD_H + tb_height(len(u_rows)) + 12
    p.append(panel_frame(48, uy, 348, u_h, "users"))
    p.append(panel_header(48, uy, 348, "users", "karvan_users", "PostgreSQL 16", "user-service"))
    t, _ = table_card(62, uy + HEAD_H, 320, "users", u_rows)
    p.append(t)

    py_ = uy + u_h + 14
    pay_rows = [("id", "PK"), ("idempotency_key", "UQ"), ("order_id", None), ("user_id", None),
                ("amount_cents", None), ("currency", None), ("status", None), ("failure_code", None),
                ("failure_message", None), ("provider_reference", None), ("created_at", None),
                ("updated_at", None)]
    pay_h = HEAD_H + tb_height(len(pay_rows)) + 12
    p.append(panel_frame(48, py_, 348, pay_h, "payments"))
    p.append(panel_header(48, py_, 348, "payments", "karvan_payments", "PostgreSQL 16", "payment-service"))
    t, _ = table_card(62, py_ + HEAD_H, 320, "payments", pay_rows)
    p.append(t)

    # ------------------------------------------------------------------ column 2: products + notes
    x2, w2 = 412, 392
    prod_rows = [("_id", "PK"), ("sku", "UQ"), ("name", None), ("slug", "UQ"), ("name_lower", None),
                 ("category", None), ("category_lower", None), ("price_cents", None), ("currency", None),
                 ("stock", None), ("tags", None), ("image_url", None), ("description", None),
                 ("created_at", None), ("updated_at", None)]

    # compute products panel height dynamically: header + table + indexes + note
    ix_x = x2 + 28
    ix_right = x2 + w2 - 28
    chips = ["uniq sku", "uniq slug", "category", "category_lower", "price_cents",
             "created_at ↓", "name_lower"]
    chip_h, chip_gap = 27, 7
    chip_w = [tw(c, 17, "mono", 700) + 18 for c in chips]
    rows_pack, cur, curw = [], [], 0
    for c, cw_ in zip(chips, chip_w):
        if cur and curw + chip_gap + cw_ > ix_right - ix_x:
            rows_pack.append(cur)
            cur, curw = [], 0
        cur.append((c, cw_))
        curw += cw_ + (chip_gap if len(cur) > 1 else 0)
    rows_pack.append(cur)
    n_index_rows = len(rows_pack)
    prod_table_h = tb_height(len(prod_rows))
    ix_head_y = uy + HEAD_H + prod_table_h + 31          # baseline of INDEXES
    chips_top = ix_head_y + 11
    chips_bottom = chips_top + n_index_rows * chip_h + (n_index_rows - 1) * chip_gap
    note_lines = ["No text index — q runs a case-insensitive", "$regex substring over name, description,", "tags and category."]
    note_y = chips_bottom + 28
    prod_panel_h = (note_y + 2 * 24 + 6 + 12) - uy
    p.append(panel_frame(x2, uy, w2, prod_panel_h, "products"))
    p.append(panel_header(x2, uy, w2, "products", "karvan_products", "MongoDB 7", "product-service"))
    t, _ = table_card(x2 + 14, uy + HEAD_H, w2 - 28, "products", prod_rows, kind="COLLECTION")
    p.append(t)
    p.append(text(ix_x, ix_head_y, "INDEXES", size=14.5, weight=600, fill=AMBER_D, tracking=1.8))
    cy = chips_top
    for row in rows_pack:
        cx = ix_x
        for c, cw_ in row:
            p.append(rect(cx, cy, cw_, chip_h, rx=7, fill=PAPER_2, stroke="#E2CDA8", sw=1.2))
            p.append(text(cx + 9, cy + chip_h / 2 + 17 * 0.34, c, size=17, fam="mono", weight=700,
                          fill=INK_2))
            cx += cw_ + chip_gap
        cy += chip_h + chip_gap
    for i, ln in enumerate(note_lines):
        fit(ln, tw(ln, 18.5), w2 - 56, "products note")
        p.append(text(ix_x, note_y + i * 24, ln, size=18.5, fill=INK_2))

    # notes card below products
    ny = uy + prod_panel_h + 16
    groups = [
        ["One store per service. No cross-service", "foreign keys — user_id, product_id and",
         "order_id are application-level references."],
        ["orders 1—* order_items and order_events", "via order_id FKs that cascade on delete."],
    ]
    nc, nh = notes_card(x2, ny, w2, "Boundaries & keys", groups)
    p.append(nc)

    # ------------------------------------------------------------------ column 3: orders + notifications
    x3, w3 = 820, 732
    order_rows = [("id", "PK"), ("user_id", None), ("user_email", None), ("customer_name", None),
                  ("status", None), ("subtotal_cents", None), ("shipping_cents", None),
                  ("total_cents", None), ("currency", None), ("payment_id", None),
                  ("payment_status", None), ("failure_code", None), ("failure_message", None),
                  ("shipping_name", None), ("shipping_address_line", None), ("shipping_city", None),
                  ("shipping_postal_code", None), ("shipping_country", None), ("created_at", None),
                  ("updated_at", None)]
    item_rows = [("id", "PK"), ("order_id", "FK"), ("product_id", None), ("sku", None), ("name", None),
                 ("unit_price_cents", None), ("quantity", None), ("line_total_cents", None)]
    event_rows = [("id", "PK"), ("order_id", "FK"), ("event_type", None), ("note", None),
                  ("created_at", None)]
    outbox_rows = [("id", "PK"), ("event_type", None), ("payload", None), ("created_at", None),
                   ("published_at", None), ("attempts", None), ("last_error", None)]

    orders_x = x3 + 16
    orders_w = 320
    child_x = orders_x + orders_w + 52
    child_w = 316

    orders_table_y = uy + HEAD_H
    orders_table_h = tb_height(len(order_rows))
    child1_y = orders_table_y
    child1_h = tb_height(len(item_rows))
    child2_y = child1_y + child1_h + 12
    child2_h = tb_height(len(event_rows))
    child3_y = child2_y + child2_h + 12
    child3_h = tb_height(len(outbox_rows))
    orders_content_h = max(orders_table_h, child3_y + child3_h - orders_table_y)
    orders_panel_h = HEAD_H + orders_content_h + 12

    p.append(panel_frame(x3, uy, w3, orders_panel_h, "orders"))
    p.append(panel_header(x3, uy, w3, "orders", "karvan_orders", "PostgreSQL 16", "order-service"))
    t, _ = table_card(orders_x, orders_table_y, orders_w, "orders", order_rows)
    p.append(t)
    t, _ = table_card(child_x, child1_y, child_w, "order_items", item_rows)
    p.append(t)
    t, _ = table_card(child_x, child2_y, child_w, "order_events", event_rows)
    p.append(t)
    t, _ = table_card(child_x, child3_y, child_w, "outbox_events", outbox_rows, kind="STANDALONE")
    p.append(t)

    # relationships: orders 1---* order_items / order_events (FK rows line up)
    y_rel1 = child1_y + TB_HEAD + ROW + ROW / 2          # order_items.order_id row centre
    y_rel2 = child2_y + TB_HEAD + ROW + ROW / 2          # order_events.order_id row centre
    p.append(crow_foot(orders_x + orders_w, child_x, y_rel1))
    p.append(crow_foot(orders_x + orders_w, child_x, y_rel2))

    # note inside the orders panel, under the orders table
    note1_y = orders_table_y + orders_table_h + 46
    p.append(line(orders_x, note1_y - 15, orders_x, note1_y + 29, color=TERRA, sw=2.6))
    p.append(text(orders_x + 14, note1_y, "outbox_events is standalone by design:", size=18.2,
                  fill=INK_2))
    p.append(text(orders_x + 14, note1_y + 23, "no FK; its JSON payload embeds order_id.",
                  size=18.2, fill=INK_2))

    # notifications: wide panel, three row groups
    notif_y = uy + orders_panel_h + 16
    notif_rows = [
        ("id", "PK"), ("event_id", "UQ"), ("event_type", None), ("order_id", None), ("user_id", None),
        ("recipient_email", None), ("recipient_name", None), ("subject", None), ("body_text", None),
        ("status", None), ("attempts", None), ("error", None), ("provider_message_id", None),
        ("created_at", None), ("updated_at", None), ("sent_at", None),
    ]
    ncols = 3
    nrows = (len(notif_rows) + ncols - 1) // ncols
    nt_x, nt_w = x3 + 14, w3 - 28
    nt_y = notif_y + HEAD_H
    nt_h = tb_height(nrows)
    notif_h = HEAD_H + nt_h + 12
    p.append(panel_frame(x3, notif_y, w3, notif_h, "notifications"))
    p.append(panel_header(x3, notif_y, w3, "notifications", "karvan_notifications", "PostgreSQL 16",
                          "notification-service"))
    p.append(card(nt_x, nt_y, nt_w, nt_h, rx=10, fill=PAPER_2, stroke=T_BORDER, sw=1.3, shadow=False))
    p.append(text(nt_x + 14, nt_y + 22, "notifications", size=20, fam="mono", weight=700, fill=INK))
    kw = tw("TABLE", 14, "sans", 600, tracking=1.4)
    p.append(text(nt_x + nt_w - 14 - kw, nt_y + 21, "TABLE", size=14, weight=600, fill=MUTED, tracking=1.4))
    p.append(line(nt_x + 8, nt_y + TB_HEAD - 1, nt_x + nt_w - 8, nt_y + TB_HEAD - 1,
                  color="#E4DED1", sw=1.1))
    sub_w, sub_gap = 218, 12
    sub_x0 = nt_x + 12
    # quiet column separators make the three groups read as one wide table
    for sep_x in (sub_x0 + sub_w + sub_gap / 2, sub_x0 + 2 * (sub_w + sub_gap) - sub_gap / 2):
        p.append(line(sep_x, nt_y + TB_HEAD + 2, sep_x, nt_y + nt_h - 8, color="#E4DED1", sw=1.1))
    for i, (col, mark) in enumerate(notif_rows):
        ci, ri = divmod(i, nrows)
        cx0 = sub_x0 + ci * (sub_w + sub_gap)
        base = nt_y + TB_HEAD + 16.5 + ri * ROW
        row_top = nt_y + TB_HEAD + ri * ROW
        badge_w = 0.0
        if mark == "FK":
            p.append(rect(cx0 - 4, row_top + 0.5, sub_w + 8, ROW - 1.5, rx=5, fill="#FBEDE6"))
        if mark:
            b_svg, badge_w = badge(cx0 + sub_w, base, mark)
            p.append(b_svg)
        fit(col, tw(col, 20, "mono", 400), sub_w - (badge_w + 10 if mark else 0), f"notifications.{col}")
        p.append(text(cx0, base, col, size=20, fam="mono", fill=ROW_INK))

    body_svg = "\n".join(p)
    desc = ("Data model of Karvan: five private stores. karvan_users (users), karvan_products "
            "(MongoDB collection products with its indexes), karvan_orders (orders, order_items, "
            "order_events and the standalone outbox_events table), karvan_payments (payments) and "
            "karvan_notifications (notifications). orders has one-to-many foreign keys to order_items "
            "and order_events; there are no cross-service foreign keys.")
    return svg_doc(W, H, "Karvan data model and store ownership", desc, body_svg)


if __name__ == "__main__":
    out = Path(__file__).resolve().parent.parent / "data-model.svg"
    out.write_text(build(), encoding="utf-8")
    print(f"wrote {out} ({out.stat().st_size} bytes)")

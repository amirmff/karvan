import html
from dataclasses import dataclass

from notification_service.schemas import EventEnvelope, OrderData, ShippingAddress


@dataclass(frozen=True)
class EmailContent:
    subject: str
    text: str
    html: str


FAILURE_COPY = {
    "card_declined": "Your card was declined by the bank.",
    "insufficient_funds": "There weren't enough funds available on your card.",
    "payment_service_unavailable": "Our payment provider was temporarily unavailable.",
}
DEFAULT_FAILURE_COPY = "The payment could not be completed."

CURRENCY_SYMBOLS = {
    "USD": "$",
    "EUR": "€",
    "GBP": "£",
    "CAD": "CA$",
    "AUD": "A$",
}


def format_money(cents: int, currency: str = "USD") -> str:
    code = (currency or "USD").strip().upper()
    sign = "-" if cents < 0 else ""
    whole, fraction = divmod(abs(int(cents)), 100)
    amount = f"{whole:,}.{fraction:02d}"
    symbol = CURRENCY_SYMBOLS.get(code)
    if symbol is not None:
        return f"{sign}{symbol}{amount}"
    return f"{sign}{code} {amount}"


def failure_reason(failure_code: str | None, failure_message: str | None) -> str:
    code = (failure_code or "").strip().lower()
    known = FAILURE_COPY.get(code)
    if known is not None:
        return known
    message = _inline(failure_message or "")
    if message:
        return _sentence(message)
    return DEFAULT_FAILURE_COPY


def build_email(envelope: EventEnvelope) -> EmailContent:
    data = envelope.data
    order_ref = _inline(data.order_id) or "unknown"
    greeting = _inline(data.customer.name) or "there"

    if envelope.event_type == "order.paid":
        subject = f"Your Karvan order {order_ref} is confirmed"
        text = _paid_text(data, order_ref, greeting)
        page = _paid_html(data, order_ref, greeting)
    else:
        reason = failure_reason(data.failure_code, data.failure_message)
        subject = f"Payment for order {order_ref} did not go through"
        text = _failed_text(data, order_ref, greeting, reason)
        page = _failed_html(data, order_ref, greeting, reason)
    return EmailContent(subject=subject, text=text, html=page)


def _inline(value: object) -> str:
    return " ".join(str(value).split())


def _esc(value: object) -> str:
    return html.escape(_inline(value), quote=True)


def _sentence(value: str) -> str:
    return value if value.endswith((".", "!", "?")) else f"{value}."


def _shipping_lines(shipping: ShippingAddress) -> list[str]:
    city_line = " ".join(
        part for part in (_inline(shipping.city), _inline(shipping.postal_code)) if part
    )
    lines = [
        _inline(shipping.full_name),
        _inline(shipping.address_line),
        city_line,
        _inline(shipping.country),
    ]
    return [line for line in lines if line]


def _text_items(data: OrderData) -> str:
    blocks = []
    for item in data.items:
        blocks.append(
            f"{_inline(item.name) or 'Item'}\n"
            f"  {item.quantity} x {format_money(item.unit_price_cents, data.currency)}"
            f" = {format_money(item.line_total_cents, data.currency)}"
        )
    return "\n\n".join(blocks)


def _text_totals(data: OrderData) -> str:
    return "\n".join(
        [
            f"Subtotal: {format_money(data.subtotal_cents, data.currency)}",
            f"Shipping: {format_money(data.shipping_cents, data.currency)}",
            f"Total: {format_money(data.total_cents, data.currency)}",
        ]
    )


def _text_address(shipping: ShippingAddress | None) -> str:
    if shipping is None:
        return ""
    return "\n".join(_shipping_lines(shipping))


def _paid_text(data: OrderData, order_ref: str, greeting: str) -> str:
    blocks = [
        f"Hi {greeting},",
        f"Thank you for your order. Payment for order {order_ref} was received "
        "and your order is confirmed.",
        _text_items(data),
        _text_totals(data),
    ]
    address = _text_address(data.shipping)
    if address:
        blocks.append(f"Shipping address:\n{address}")
    blocks.append("Thanks for shopping with Karvan.")
    return "\n\n".join(block for block in blocks if block)


def _failed_text(data: OrderData, order_ref: str, greeting: str, reason: str) -> str:
    blocks = [
        f"Hi {greeting},",
        f"We couldn't complete the payment for order {order_ref}. {reason}",
        "No charge was completed, and your order has not been confirmed. "
        "You can try again when you're ready.",
        _text_items(data),
        _text_totals(data),
        "Karvan",
    ]
    return "\n\n".join(block for block in blocks if block)


def _html_page(heading: str, content: str) -> str:
    return (
        "<!doctype html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{_esc(heading)}</title>\n"
        "</head>\n"
        '<body style="margin:0;padding:24px 12px;background-color:#f5f3ee;'
        'font-family:Arial,Helvetica,sans-serif;color:#1f2328;line-height:1.55;">\n'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        'style="border-collapse:collapse;">\n'
        '<tr><td align="center">\n'
        '<table role="presentation" width="600" cellpadding="0" cellspacing="0" '
        'style="width:100%;max-width:600px;border-collapse:collapse;background-color:#ffffff;'
        'border:1px solid #e2ded4;border-radius:6px;">\n'
        '<tr><td style="padding:32px 32px 4px 32px;">\n'
        '<p style="margin:0 0 24px 0;font-size:13px;font-weight:bold;letter-spacing:1.5px;'
        'text-transform:uppercase;color:#8a5a2b;">Karvan</p>\n'
        '<h1 style="margin:0 0 20px 0;font-size:22px;line-height:1.3;color:#1f2328;">'
        f"{_esc(heading)}</h1>\n"
        f"{content}\n"
        "</td></tr>\n"
        '<tr><td style="padding:0 32px 28px 32px;">\n'
        '<p style="margin:28px 0 0 0;font-size:12px;color:#6b6f76;">'
        "Karvan &middot; Order updates</p>\n"
        "</td></tr>\n"
        "</table>\n"
        "</td></tr>\n"
        "</table>\n"
        "</body>\n"
        "</html>\n"
    )


def _html_items(data: OrderData) -> str:
    if not data.items:
        return ""
    cell = "padding:10px 0;border-bottom:1px solid #ece8df;font-size:14px;"
    head = (
        "padding:0 0 8px 0;font-size:12px;font-weight:bold;letter-spacing:0.5px;"
        "text-transform:uppercase;color:#6b6f76;"
    )
    rows = []
    for item in data.items:
        rows.append(
            "<tr>"
            f'<td style="{cell}">{_esc(item.name)}</td>'
            f'<td align="right" style="{cell}white-space:nowrap;">'
            f"{_esc(item.quantity)} &times; "
            f"{_esc(format_money(item.unit_price_cents, data.currency))}</td>"
            f'<td align="right" style="{cell}padding-left:16px;white-space:nowrap;">'
            f"{_esc(format_money(item.line_total_cents, data.currency))}</td>"
            "</tr>"
        )
    return (
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        'style="width:100%;border-collapse:collapse;margin:20px 0 8px 0;">\n'
        "<tr>"
        f'<th align="left" scope="col" style="{head}">Item</th>'
        f'<th align="right" scope="col" style="{head}">Quantity</th>'
        f'<th align="right" scope="col" style="{head}padding-left:16px;">Total</th>'
        "</tr>\n" + "\n".join(rows) + "\n</table>"
    )


def _html_totals(data: OrderData) -> str:
    rows = [
        ("Subtotal", format_money(data.subtotal_cents, data.currency)),
        ("Shipping", format_money(data.shipping_cents, data.currency)),
        ("Total", format_money(data.total_cents, data.currency)),
    ]
    html_rows = []
    for label, amount in rows:
        if label == "Total":
            html_rows.append(
                "<tr>"
                '<td style="padding:10px 0 0 0;border-top:2px solid #1f2328;font-size:15px;'
                'font-weight:bold;">Total</td>'
                '<td align="right" style="padding:10px 0 0 0;border-top:2px solid #1f2328;'
                'font-size:15px;font-weight:bold;white-space:nowrap;">'
                f"{_esc(amount)}</td>"
                "</tr>"
            )
        else:
            html_rows.append(
                "<tr>"
                f'<td style="padding:3px 0;font-size:14px;color:#4a4f55;">{label}</td>'
                '<td align="right" style="padding:3px 0;font-size:14px;color:#4a4f55;'
                f'white-space:nowrap;">{_esc(amount)}</td>'
                "</tr>"
            )
    return (
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        'style="width:100%;border-collapse:collapse;margin:8px 0 0 0;">\n'
        + "\n".join(html_rows)
        + "\n</table>"
    )


def _html_address(shipping: ShippingAddress | None) -> str:
    if shipping is None:
        return ""
    lines = _shipping_lines(shipping)
    if not lines:
        return ""
    joined = "<br>\n".join(_esc(line) for line in lines)
    return (
        '<div style="margin:24px 0 0 0;font-size:14px;">\n'
        '<p style="margin:0 0 6px 0;font-size:12px;font-weight:bold;letter-spacing:0.5px;'
        'text-transform:uppercase;color:#6b6f76;">Shipping address</p>\n'
        f'<p style="margin:0;line-height:1.5;">{joined}</p>\n'
        "</div>"
    )


def _paid_html(data: OrderData, order_ref: str, greeting: str) -> str:
    parts = [
        f'<p style="margin:0 0 16px 0;font-size:15px;">Hi {_esc(greeting)},</p>',
        '<p style="margin:0 0 16px 0;font-size:15px;">'
        f"Thank you for your order. Payment for order <strong>{_esc(order_ref)}</strong> "
        "was received and your order is confirmed.</p>",
        _html_items(data),
        _html_totals(data),
        _html_address(data.shipping),
        '<p style="margin:24px 0 0 0;font-size:15px;">Thanks for shopping with Karvan.</p>',
    ]
    return _html_page("Your order is confirmed", "\n".join(part for part in parts if part))


def _failed_html(data: OrderData, order_ref: str, greeting: str, reason: str) -> str:
    parts = [
        f'<p style="margin:0 0 16px 0;font-size:15px;">Hi {_esc(greeting)},</p>',
        '<p style="margin:0 0 16px 0;font-size:15px;">'
        f"We couldn't complete the payment for order <strong>{_esc(order_ref)}</strong>. "
        f"{_esc(reason)}</p>",
        '<p style="margin:0 0 16px 0;font-size:15px;">'
        "No charge was completed, and your order has not been confirmed. "
        "You can try again when you're ready.</p>",
        _html_items(data),
        _html_totals(data),
        '<p style="margin:24px 0 0 0;font-size:15px;">Karvan</p>',
    ]
    return _html_page("Payment not completed", "\n".join(part for part in parts if part))

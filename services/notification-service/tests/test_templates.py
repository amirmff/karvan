import pytest

from notification_test_helpers import failed_event, paid_event
from notification_service.schemas import EventEnvelope
from notification_service.templates import build_email, format_money


def render(envelope: dict):
    return build_email(EventEnvelope.model_validate(envelope))


def test_paid_email_contains_order_details():
    content = render(paid_event(event_id="evt_paid_1", order_id="ord_1001"))

    assert content.subject == "Your Karvan order ord_1001 is confirmed"
    for expected in [
        "Hi Buyer Name,",
        "Payment for order ord_1001 was received and your order is confirmed.",
        "Arc Desk Lamp",
        "  1 x $129.00 = $129.00",
        "Subtotal: $129.00",
        "Shipping: $0.00",
        "Total: $129.00",
        "Shipping address:",
        "Buyer Name",
        "12 Example St",
        "Berlin 10115",
        "DE",
        "Thanks for shopping with Karvan.",
    ]:
        assert expected in content.text
    assert "12 Example St" in content.html
    assert "Arc Desk Lamp" in content.html
    assert "Your order is confirmed" in content.html
    assert "Payment not completed" not in content.html
    assert "did not go through" not in content.text


def test_paid_email_lists_every_item_and_totals():
    content = render(
        paid_event(
            event_id="evt_paid_2",
            order_id="ord_1002",
            items=[
                {
                    "product_id": "prd_lamp",
                    "name": "Arc Desk Lamp",
                    "quantity": 2,
                    "unit_price_cents": 12900,
                    "line_total_cents": 25800,
                },
                {
                    "product_id": "prd_table",
                    "name": "Walnut Side Table",
                    "quantity": 1,
                    "unit_price_cents": 8900,
                    "line_total_cents": 8900,
                },
            ],
            subtotal_cents=34700,
            shipping_cents=500,
            total_cents=35200,
        )
    )

    assert "  2 x $129.00 = $258.00" in content.text
    assert "  1 x $89.00 = $89.00" in content.text
    assert "Subtotal: $347.00" in content.text
    assert "Shipping: $5.00" in content.text
    assert "Total: $352.00" in content.text
    assert "Walnut Side Table" in content.html
    assert "$352.00" in content.html


def test_html_escapes_event_supplied_values():
    content = render(
        paid_event(
            event_id="evt_xss_1",
            order_id="ord_<i>42</i>",
            name='<script>alert("name")</script> & "Co',
            items=[
                {
                    "product_id": "prd_x",
                    "name": "<b>Lamp & Co</b>",
                    "quantity": 1,
                    "unit_price_cents": 12900,
                    "line_total_cents": 12900,
                }
            ],
            shipping={
                "full_name": "<b>Mallory</b>",
                "address_line": "<img src=x onerror=alert(1)>",
                "city": "Berlin",
                "postal_code": "10115",
                "country": "DE",
            },
        )
    )

    assert "<script>" not in content.html
    assert "<img" not in content.html
    assert "<b>" not in content.html
    assert "&lt;script&gt;alert(&quot;name&quot;)&lt;/script&gt; &amp; &quot;Co" in content.html
    assert "&lt;b&gt;Lamp &amp; Co&lt;/b&gt;" in content.html
    assert "&lt;img src=x onerror=alert(1)&gt;" in content.html
    assert "&lt;b&gt;Mallory&lt;/b&gt;" in content.html
    assert "ord_&lt;i&gt;42&lt;/i&gt;" in content.html
    assert '<script>alert("name")</script> & "Co' in content.text
    assert "<b>Lamp & Co</b>" in content.text


def test_failed_email_uses_known_failure_copy():
    content = render(
        failed_event(
            event_id="evt_failed_1",
            order_id="ord_2002",
            failure_code="card_declined",
            failure_message="gateway response 51",
        )
    )

    assert content.subject == "Payment for order ord_2002 did not go through"
    assert "Hi Buyer Name," in content.text
    assert "We couldn't complete the payment for order ord_2002." in content.text
    assert "Your card was declined by the bank." in content.text
    assert "No charge was completed, and your order has not been confirmed." in content.text
    assert "You can try again when you're ready." in content.text
    assert "Arc Desk Lamp" in content.text
    assert "Total: $129.00" in content.text
    assert "gateway response 51" not in content.text
    assert "Shipping address:" not in content.text
    assert "Your card was declined by the bank." in content.html
    assert "No charge was completed" in content.html
    assert "Payment not completed" in content.html


@pytest.mark.parametrize(
    ("code", "expected_text", "expected_html"),
    [
        (
            "card_declined",
            "Your card was declined by the bank.",
            "Your card was declined by the bank.",
        ),
        (
            "insufficient_funds",
            "There weren't enough funds available on your card.",
            "There weren&#x27;t enough funds available on your card.",
        ),
        (
            "payment_service_unavailable",
            "Our payment provider was temporarily unavailable.",
            "Our payment provider was temporarily unavailable.",
        ),
    ],
)
def test_failed_email_maps_known_failure_codes(code, expected_text, expected_html):
    content = render(failed_event(event_id=f"evt_{code}", failure_code=code))
    assert expected_text in content.text
    assert expected_html in content.html


def test_failed_email_unknown_code_uses_failure_message():
    content = render(
        failed_event(
            event_id="evt_failed_unknown",
            failure_code="bank_offline",
            failure_message="Payment window closed by <issuer>",
        )
    )

    assert "Payment window closed by <issuer>." in content.text
    assert "Payment window closed by &lt;issuer&gt;." in content.html
    assert "The payment could not be completed." not in content.text
    assert "No charge was completed" in content.text


def test_failed_email_without_details_falls_back_to_generic_copy():
    content = render(
        failed_event(event_id="evt_failed_generic", failure_code=None, failure_message=None)
    )

    assert "We couldn't complete the payment for order" in content.text
    assert "The payment could not be completed." in content.text
    assert "No charge was completed" in content.text
    assert "You can try again when you're ready." in content.text
    assert "None" not in content.text
    assert "None" not in content.html


def test_paid_email_tolerates_missing_shipping_address():
    content = render(paid_event(event_id="evt_paid_noship", shipping=None))

    assert "Shipping address:" not in content.text
    assert "Shipping address" not in content.html
    assert "Total: $129.00" in content.text
    assert "Your Karvan order" in content.subject


def test_paid_email_with_empty_shipping_lines_skips_address_block():
    content = render(
        paid_event(
            event_id="evt_paid_emptyship",
            shipping={
                "full_name": "",
                "address_line": "",
                "city": "",
                "postal_code": "",
                "country": "",
            },
        )
    )
    assert "Shipping address" not in content.text
    assert "Shipping address" not in content.html


@pytest.mark.parametrize(
    ("cents", "currency", "expected"),
    [
        (12900, "USD", "$129.00"),
        (129900, "USD", "$1,299.00"),
        (5, "USD", "$0.05"),
        (0, "USD", "$0.00"),
        (1000, "EUR", "€10.00"),
        (8900, "GBP", "£89.00"),
        (2500, "CHF", "CHF 25.00"),
        (-500, "USD", "-$5.00"),
        (12900, "", "$129.00"),
    ],
)
def test_format_money(cents, currency, expected):
    assert format_money(cents, currency) == expected


@pytest.mark.parametrize("builder", [paid_event, failed_event])
def test_subject_never_contains_line_breaks(builder):
    event = builder(order_id="ord_1\r\nBcc: attacker@example.com")
    content = render(event)

    assert "\r" not in content.subject
    assert "\n" not in content.subject
    assert "ord_1 Bcc: attacker@example.com" in content.subject
    assert "\r" not in content.text.splitlines()[0]


def test_occurred_at_is_optional():
    event = paid_event(event_id="evt_no_occurred", order_id="ord_no_occurred")
    del event["occurred_at"]
    content = render(event)
    assert content.subject == "Your Karvan order ord_no_occurred is confirmed"

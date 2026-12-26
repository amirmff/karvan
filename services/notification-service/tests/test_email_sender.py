import smtplib

import pytest

from notification_test_helpers import paid_event
from notification_service.email_sender import (
    SmtpDeliveryError,
    SmtpEmailSender,
    compose_message,
)
from notification_service.schemas import EventEnvelope
from notification_service.templates import build_email


class FakeSMTP:
    instances: list["FakeSMTP"] = []
    refused: dict = {}

    def __init__(self, host, port, timeout=None):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.started_tls = False
        self.credentials = None
        self.sent = []
        self.entered = False
        self.exited = False
        FakeSMTP.instances.append(self)

    def __enter__(self):
        self.entered = True
        return self

    def __exit__(self, *exc_info):
        self.exited = True
        return False

    def starttls(self):
        self.started_tls = True

    def login(self, username, password):
        self.credentials = (username, password)

    def send_message(self, message):
        self.sent.append(message)
        return FakeSMTP.refused


@pytest.fixture(autouse=True)
def _reset_fake_smtp(monkeypatch):
    FakeSMTP.instances = []
    FakeSMTP.refused = {}
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)


def _content_and_message():
    envelope = EventEnvelope.model_validate(
        paid_event(event_id="evt_mail_1", order_id="ord_mail_1")
    )
    content = build_email(envelope)
    message = compose_message(
        from_address="Karvan <orders@karvan.local>",
        to_email="buyer@example.com",
        to_name="Buyer Name",
        subject=content.subject,
        body_text=content.text,
        body_html=content.html,
    )
    return content, message


def test_compose_message_has_plain_and_html_alternatives():
    content, message = _content_and_message()

    assert message["From"] == "Karvan <orders@karvan.local>"
    assert "buyer@example.com" in message["To"]
    assert "Buyer Name" in message["To"]
    assert message["Subject"] == "Your Karvan order ord_mail_1 is confirmed"
    assert message.is_multipart()

    plain_part = message.get_body(preferencelist=("plain",))
    html_part = message.get_body(preferencelist=("html",))
    assert plain_part is not None
    assert html_part is not None
    assert plain_part.get_content_type() == "text/plain"
    assert html_part.get_content_type() == "text/html"
    assert plain_part.get_content().strip() == content.text.strip()
    assert html_part.get_content().strip() == content.html.strip()


def test_compose_message_flattens_display_name_line_breaks():
    display = "Buyer\r\nBcc: attacker@example.com"

    rebuilt = compose_message(
        from_address="Karvan <orders@karvan.local>",
        to_email="buyer@example.com",
        to_name=display,
        subject="Subject",
        body_text="text",
        body_html="<p>html</p>",
    )
    assert "\r" not in rebuilt["To"]
    assert "\n" not in rebuilt["To"]
    assert "Buyer Bcc: attacker@example.com" in rebuilt["To"]


def test_smtp_sender_sends_without_auth_and_returns_message_id():
    _, message = _content_and_message()
    sender = SmtpEmailSender(
        host="mailpit",
        port=1025,
        from_address="Karvan <orders@karvan.local>",
        timeout=3.0,
    )

    provider_message_id = sender.send(message)

    assert len(FakeSMTP.instances) == 1
    client = FakeSMTP.instances[0]
    assert client.host == "mailpit"
    assert client.port == 1025
    assert client.timeout == 3.0
    assert client.started_tls is False
    assert client.credentials is None
    assert client.entered is True
    assert client.exited is True
    assert len(client.sent) == 1
    assert client.sent[0] is message
    assert provider_message_id == message["Message-ID"]
    assert provider_message_id.startswith("<")
    assert provider_message_id.endswith("@karvan.local>")


def test_smtp_sender_uses_starttls_and_credentials():
    _, message = _content_and_message()
    sender = SmtpEmailSender(
        host="smtp.example.com",
        port=587,
        username="mailer",
        password="smtp-password",
        starttls=True,
        from_address="Karvan <orders@karvan.local>",
    )

    sender.send(message)

    client = FakeSMTP.instances[0]
    assert client.started_tls is True
    assert client.credentials == ("mailer", "smtp-password")
    assert len(client.sent) == 1


def test_smtp_sender_raises_when_recipient_is_refused():
    _, message = _content_and_message()
    FakeSMTP.refused = {"buyer@example.com": (550, b"mailbox unavailable")}
    sender = SmtpEmailSender(host="mailpit", port=1025)

    with pytest.raises(SmtpDeliveryError, match="buyer@example.com"):
        sender.send(message)


def test_smtp_sender_keeps_existing_message_id():
    _, message = _content_and_message()
    message["Message-ID"] = "<preset@karvan.local>"
    sender = SmtpEmailSender(host="mailpit", port=1025)

    assert sender.send(message) == "<preset@karvan.local>"
    assert FakeSMTP.instances[0].sent[0]["Message-ID"] == "<preset@karvan.local>"

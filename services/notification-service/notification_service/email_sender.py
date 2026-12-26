import smtplib
from email.message import EmailMessage
from email.utils import formataddr, make_msgid, parseaddr
from typing import Protocol


class EmailSender(Protocol):
    def send(self, message: EmailMessage) -> str | None: ...


class SmtpDeliveryError(RuntimeError):
    pass


def compose_message(
    *,
    from_address: str,
    to_email: str,
    to_name: str,
    subject: str,
    body_text: str,
    body_html: str,
) -> EmailMessage:
    message = EmailMessage()
    message["From"] = from_address
    display_name = " ".join(to_name.split())
    message["To"] = formataddr((display_name, to_email)) if display_name else to_email
    message["Subject"] = subject
    message.set_content(body_text, subtype="plain", charset="utf-8")
    message.add_alternative(body_html, subtype="html", charset="utf-8")
    return message


class SmtpEmailSender:
    def __init__(
        self,
        *,
        host: str = "localhost",
        port: int = 1025,
        username: str | None = None,
        password: str | None = None,
        starttls: bool = False,
        from_address: str = "Karvan <orders@karvan.local>",
        timeout: float = 10.0,
    ) -> None:
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.starttls = starttls
        self.from_address = from_address
        self.timeout = timeout

    def send(self, message: EmailMessage) -> str | None:
        if "Message-ID" not in message:
            _, sender_address = parseaddr(self.from_address)
            domain = sender_address.rpartition("@")[2] or "karvan.local"
            message["Message-ID"] = make_msgid(domain=domain)
        with smtplib.SMTP(self.host, self.port, timeout=self.timeout) as client:
            if self.starttls:
                client.starttls()
            if self.username:
                client.login(self.username, self.password or "")
            refused = client.send_message(message)
        if refused:
            raise SmtpDeliveryError(
                "SMTP server refused recipient(s): " + ", ".join(sorted(refused))
            )
        return str(message["Message-ID"])

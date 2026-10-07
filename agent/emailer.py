"""Send the digest over SMTP (Gmail app password by default)."""
from __future__ import annotations

import os
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, make_msgid


def parse_recipients(raw: str) -> list[str]:
    return [r.strip() for r in raw.replace(";", ",").replace("\n", ",").split(",") if r.strip()]


def send(subject: str, html: str, text: str, recipients: list[str] | None = None) -> int:
    user = os.environ["SMTP_USER"]
    password = os.environ["SMTP_APP_PASSWORD"]
    recipients = recipients if recipients is not None else parse_recipients(os.environ["EMAIL_RECIPIENTS"])
    if not recipients:
        raise ValueError("EMAIL_RECIPIENTS is empty")
    host = os.environ.get("SMTP_HOST", "smtp.gmail.com")
    port = int(os.environ.get("SMTP_PORT", "465"))

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = formataddr(("AMS Research Radar", user))
    msg["To"] = formataddr(("AMS Research Radar", user))   # recipients go in BCC
    msg["Message-ID"] = make_msgid(domain=user.split("@")[-1])
    msg.set_content(text)
    msg.add_alternative(html, subtype="html")

    with smtplib.SMTP_SSL(host, port, context=ssl.create_default_context(), timeout=60) as smtp:
        smtp.login(user, password)
        smtp.send_message(msg, from_addr=user, to_addrs=recipients)
    return len(recipients)

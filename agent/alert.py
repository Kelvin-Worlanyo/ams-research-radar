"""Operator alerts.

A pipeline that refuses to deliver bad output is only half of "fail loudly": somebody has
to be told. The 2026-10-15 outage (an invalid API key) ran undetected for twelve days
because the failure was visible only in CI logs nobody was watching.

    python -m agent.alert "subject" "body"
"""
from __future__ import annotations

import os
import sys

from .delivery import parse_recipients
from .emailer import send


def recipients() -> list[str]:
    raw = os.environ.get("ALERT_RECIPIENTS") or os.environ.get("EMAIL_RECIPIENTS", "")
    addrs = [a for a, _ in parse_recipients(raw)]
    return addrs[:1] if not os.environ.get("ALERT_RECIPIENTS") else addrs   # default: the operator only


def alert(subject: str, body: str) -> bool:
    """Best-effort: never let a failed alert mask the original failure."""
    try:
        to = recipients()
        if not to or not os.environ.get("SMTP_USER"):
            return False
        send(f"[AMS Radar] {subject}", f"<pre>{body}</pre>", body, recipients=to)
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"alert delivery failed: {exc}", file=sys.stderr)
        return False


if __name__ == "__main__":
    subject = sys.argv[1] if len(sys.argv) > 1 else "Run failed"
    body = sys.argv[2] if len(sys.argv) > 2 else "No details supplied."
    print("alert sent" if alert(subject, body) else "alert not sent")

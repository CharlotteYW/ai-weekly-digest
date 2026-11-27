"""Stage ⑩: send the email. Credentials come from environment variables (GitHub secrets)."""

from __future__ import annotations

import os
import smtplib
import ssl
from email.message import EmailMessage

import httpx

from .config import Delivery


class DeliveryError(RuntimeError):
    pass


def _env(name: str, default: str | None = None, required: bool = True) -> str:
    value = os.environ.get(name, "").strip() or default
    if required and not value:
        raise DeliveryError(f"missing environment variable / secret: {name}")
    return value or ""


def _recipients() -> list[str]:
    return [a.strip() for a in _env("EMAIL_TO").split(",") if a.strip()]


def missing_settings(cfg: Delivery) -> list[str]:
    """Names of required secrets that are not set (empty list = ready)."""
    if cfg.method == "smtp":
        needed = ["SMTP_USER", "SMTP_PASSWORD", "EMAIL_TO"]
    elif cfg.method == "resend":
        needed = ["RESEND_API_KEY", "EMAIL_FROM", "EMAIL_TO"]
    else:
        needed = []
    return [n for n in needed if not os.environ.get(n, "").strip()]


def send_smtp(subject: str, html: str, text: str) -> None:
    host = _env("SMTP_HOST", "smtp.gmail.com")
    port = int(_env("SMTP_PORT", "465"))
    user = _env("SMTP_USER")
    password = _env("SMTP_PASSWORD")
    sender = _env("EMAIL_FROM", user)
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = ", ".join(_recipients())
    msg.set_content(text)
    msg.add_alternative(html, subtype="html")
    context = ssl.create_default_context()
    if port == 465:
        with smtplib.SMTP_SSL(host, port, context=context, timeout=60) as s:
            s.login(user, password)
            s.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=60) as s:
            s.starttls(context=context)
            s.login(user, password)
            s.send_message(msg)


def send_resend(subject: str, html: str, text: str) -> None:
    resp = httpx.post(
        "https://api.resend.com/emails",
        headers={"Authorization": f"Bearer {_env('RESEND_API_KEY')}"},
        json={"from": _env("EMAIL_FROM"), "to": _recipients(), "subject": subject, "html": html, "text": text},
        timeout=30,
    )
    if resp.status_code >= 300:
        raise DeliveryError(f"Resend error {resp.status_code}: {resp.text[:300]}")


def send(cfg: Delivery, subject: str, html: str, text: str) -> None:
    if cfg.method == "smtp":
        send_smtp(subject, html, text)
    elif cfg.method == "resend":
        send_resend(subject, html, text)

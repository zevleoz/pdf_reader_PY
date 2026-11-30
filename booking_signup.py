"""Company-email verification for booking accounts."""
from __future__ import annotations

import os
from hmac import digest
import re
import smtplib
import ssl
from email.message import EmailMessage

from flask import current_app
from itsdangerous import BadData, URLSafeTimedSerializer


def _domains() -> set[str]:
    return {value.strip().lower() for value in os.environ.get("BOOKING_COMPANY_EMAIL_DOMAINS", "app-ark.com").split(",")
            if value.strip()}


def configured() -> bool:
    return bool(_domains() and os.environ.get("BOOKING_SMTP_HOST") and os.environ.get("BOOKING_SMTP_FROM"))


def company_email(value) -> str:
    email = value.strip().lower() if isinstance(value, str) else ""
    if (len(email) > 100 or not re.fullmatch(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-z0-9.-]+", email)
            or email.rsplit("@", 1)[-1] not in _domains()):
        return ""
    return email


def _serializer():
    return URLSafeTimedSerializer(current_app.secret_key, salt="booking-account-receipt")


def grant(booking_id: int, created_at: str) -> str:
    return _serializer().dumps([booking_id, created_at])


def read_grant(token) -> tuple[int, str] | None:
    if not isinstance(token, str) or len(token) > 512:
        return None
    try:
        payload = _serializer().loads(token, max_age=3600)
    except BadData:
        return None
    if (not isinstance(payload, list) or len(payload) != 2 or type(payload[0]) is not int
            or payload[0] <= 0 or not isinstance(payload[1], str)):
        return None
    return payload[0], payload[1]


def code_digest(booking_id: int, email: str, code: str) -> str:
    key = current_app.secret_key
    key = key.encode() if isinstance(key, str) else key
    return digest(key, f"booking-signup:{booking_id}:{email}:{code}".encode(), "sha256").hex()


def send_code(email: str, code: str) -> None:
    message = EmailMessage()
    message["From"] = os.environ["BOOKING_SMTP_FROM"]
    message["To"] = email
    message["Subject"] = "凭远预约账号验证码"
    message.set_content(f"你的预约账号验证码是 {code}。验证码 10 分钟内有效。")
    host = os.environ["BOOKING_SMTP_HOST"]
    implicit_tls = os.environ.get("BOOKING_SMTP_TLS", "starttls") == "implicit"
    port = int(os.environ.get("BOOKING_SMTP_PORT", "465" if implicit_tls else "587"))
    context = ssl.create_default_context()
    connection = (smtplib.SMTP_SSL(host, port, timeout=8, context=context) if implicit_tls
                  else smtplib.SMTP(host, port, timeout=8))
    with connection as mail:
        if not implicit_tls:
            mail.starttls(context=context)
        username = os.environ.get("BOOKING_SMTP_USERNAME")
        if username:
            mail.login(username, os.environ.get("BOOKING_SMTP_PASSWORD", ""))
        mail.send_message(message)

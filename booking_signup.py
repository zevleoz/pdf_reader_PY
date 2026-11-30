"""Booking account identifiers and signed signup receipts."""
from __future__ import annotations

import os
import re

from flask import current_app
from itsdangerous import BadData, URLSafeTimedSerializer


def normalize_identifier(value) -> str:
    if not isinstance(value, str):
        return ""
    value = value.strip()
    if "@" in value:
        email = value.lower()
        if len(email) <= 100 and re.fullmatch(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-z0-9.-]+", email):
            return email
        return ""
    phone = re.sub(r"[\s()-]", "", value)
    if re.fullmatch(r"1[0-9]{10}", phone):
        return "+86" + phone
    return phone if re.fullmatch(r"\+[1-9][0-9]{7,14}", phone) else ""


def signup_identifier(value) -> str:
    identifier = normalize_identifier(value)
    if "@" in identifier:
        domains = {domain.strip().lower() for domain in
                   os.environ.get("BOOKING_COMPANY_EMAIL_DOMAINS", "app-ark.com").split(",")}
        if identifier.rsplit("@", 1)[-1] not in domains:
            return ""
    return identifier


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

"""Contact-form backend: an AWS Lambda behind a Lambda Function URL.

The website POSTs JSON {name, email, message, website} here; this validates it and
emails it to you through Amazon SES. Configuration comes from environment variables
(set by infra/template.yaml):
    CONTACT_TO     where messages are delivered (your inbox)
    CONTACT_FROM   the SES-verified sender address
CORS (which websites may call this) is enforced by the Function URL configuration.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re

logger = logging.getLogger()
logger.setLevel(logging.INFO)

LIMITS = {"name": (1, 100), "email": (3, 200), "message": (10, 5000)}
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")

_ses = None


def _ses_client():
    # Created lazily and reused across invocations (faster warm starts); tests pass their own
    global _ses
    if _ses is None:
        import boto3
        _ses = boto3.client("ses")
    return _ses


def _response(status: int, payload: dict) -> dict:
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json", "Cache-Control": "no-store"},
        "body": json.dumps(payload),
    }


def _single_line(value: str) -> str:
    # Values used in email headers (subject, reply-to) must never contain line breaks,
    # otherwise someone could inject extra headers
    return re.sub(r"[\r\n\t]+", " ", value).strip()


def validate(data: dict) -> tuple[dict | None, str | None]:
    """Return (clean_fields, None) if valid, otherwise (None, error_message)."""
    clean = {}
    for field, (lo, hi) in LIMITS.items():
        value = data.get(field)
        if not isinstance(value, str):
            return None, f"'{field}' is required."
        value = value.strip()
        if not lo <= len(value) <= hi:
            return None, f"'{field}' must be between {lo} and {hi} characters."
        clean[field] = value
    clean["name"] = _single_line(clean["name"])
    clean["email"] = _single_line(clean["email"])
    if not EMAIL_RE.match(clean["email"]):
        return None, "Please enter a valid email address."
    return clean, None


def handler(event, context, ses=None):
    http = (event.get("requestContext") or {}).get("http") or {}
    method = http.get("method", "POST")
    if method == "OPTIONS":  # CORS preflight (normally answered by the Function URL itself)
        return {"statusCode": 204, "headers": {}, "body": ""}
    if method != "POST":
        return _response(405, {"error": "Method not allowed."})

    raw = event.get("body") or ""
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode("utf-8", errors="replace")
    if len(raw) > 20_000:
        return _response(413, {"error": "Message too large."})
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError
    except ValueError:
        return _response(400, {"error": "Invalid request."})

    # Honeypot: real visitors never see the "website" field, so anything in it means a bot.
    # Pretend it worked, so the bot learns nothing.
    if str(data.get("website", "")).strip():
        logger.info("honeypot triggered from %s", http.get("sourceIp"))
        return _response(200, {"ok": True})

    fields, error = validate(data)
    if error:
        return _response(400, {"error": error})

    to_addr, from_addr = os.environ.get("CONTACT_TO"), os.environ.get("CONTACT_FROM")
    if not to_addr or not from_addr:
        logger.error("CONTACT_TO / CONTACT_FROM are not configured")
        return _response(500, {"error": "The contact form isn't configured yet."})

    body = (
        f"New message from your website\n\n"
        f"Name:    {fields['name']}\n"
        f"Email:   {fields['email']}\n\n"
        f"{fields['message']}\n\n"
        f"--\nSender IP: {http.get('sourceIp', 'unknown')}\n"
        f"User agent: {http.get('userAgent', 'unknown')}\n"
    )
    try:
        (ses or _ses_client()).send_email(
            Source=from_addr,
            Destination={"ToAddresses": [to_addr]},
            ReplyToAddresses=[fields["email"]],  # so you can just hit "Reply"
            Message={
                "Subject": {"Data": f"Website message from {fields['name']}"[:200], "Charset": "UTF-8"},
                "Body": {"Text": {"Data": body, "Charset": "UTF-8"}},
            },
        )
    except Exception:  # SES/network errors: log the details, show the visitor a friendly message
        logger.exception("SES send_email failed")
        return _response(502, {"error": "Sorry - the message couldn't be sent right now."})

    logger.info("message sent from %s", fields["email"])
    return _response(200, {"ok": True})

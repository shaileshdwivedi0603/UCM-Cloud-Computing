"""Tests for the contact-form Lambda, using a fake SES client (no AWS calls)."""

import base64
import importlib.util
import json
from pathlib import Path

import pytest

# Load lambda/contact/app.py as a module ("lambda" is a Python keyword, so no normal import)
_spec = importlib.util.spec_from_file_location(
    "contact_app", Path(__file__).resolve().parent.parent / "lambda" / "contact" / "app.py")
app = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(app)


class FakeSES:
    def __init__(self, fail=False):
        self.sent, self.fail = [], fail

    def send_email(self, **kwargs):
        if self.fail:
            raise RuntimeError("SES down")
        self.sent.append(kwargs)
        return {"MessageId": "fake"}


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("CONTACT_TO", "owner@example.org")
    monkeypatch.setenv("CONTACT_FROM", "site@example.org")


def event(body, method="POST", b64=False):
    raw = json.dumps(body) if not isinstance(body, str) else body
    if b64:
        raw = base64.b64encode(raw.encode()).decode()
    return {"body": raw, "isBase64Encoded": b64,
            "requestContext": {"http": {"method": method, "sourceIp": "203.0.113.9", "userAgent": "pytest"}}}


GOOD = {"name": "Ada Lovelace", "email": "ada@example.com", "message": "Hello, I'd like to chat!", "website": ""}


def test_valid_message_is_sent():
    ses = FakeSES()
    res = app.handler(event(GOOD), None, ses=ses)
    assert res["statusCode"] == 200 and json.loads(res["body"]) == {"ok": True}
    sent = ses.sent[0]
    assert sent["Destination"]["ToAddresses"] == ["owner@example.org"]
    assert sent["ReplyToAddresses"] == ["ada@example.com"]
    assert "Hello, I'd like to chat!" in sent["Message"]["Body"]["Text"]["Data"]


def test_base64_body_is_decoded():
    ses = FakeSES()
    assert app.handler(event(GOOD, b64=True), None, ses=ses)["statusCode"] == 200


def test_honeypot_pretends_success_but_sends_nothing():
    ses = FakeSES()
    res = app.handler(event({**GOOD, "website": "http://spam.example"}), None, ses=ses)
    assert res["statusCode"] == 200 and ses.sent == []


@pytest.mark.parametrize("change, error", [
    ({"email": "not-an-email"}, "valid email"),
    ({"message": "short"}, "message"),
    ({"name": ""}, "name"),
    ({"name": None}, "name"),
])
def test_invalid_input_is_rejected(change, error):
    ses = FakeSES()
    res = app.handler(event({**GOOD, **change}), None, ses=ses)
    assert res["statusCode"] == 400 and error in json.loads(res["body"])["error"]
    assert ses.sent == []


def test_header_injection_is_neutralised():
    ses = FakeSES()
    app.handler(event({**GOOD, "name": "Eve\r\nBcc: victim@example.com"}), None, ses=ses)
    assert "\n" not in ses.sent[0]["Message"]["Subject"]["Data"]


def test_bad_json_and_wrong_method():
    assert app.handler(event("{not json"), None, ses=FakeSES())["statusCode"] == 400
    assert app.handler(event(GOOD, method="GET"), None, ses=FakeSES())["statusCode"] == 405


def test_ses_failure_returns_friendly_502():
    res = app.handler(event(GOOD), None, ses=FakeSES(fail=True))
    assert res["statusCode"] == 502 and "couldn't be sent" in json.loads(res["body"])["error"]


def test_missing_configuration(monkeypatch):
    monkeypatch.delenv("CONTACT_TO")
    assert app.handler(event(GOOD), None, ses=FakeSES())["statusCode"] == 500

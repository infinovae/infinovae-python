"""Webhook signatures, checked exactly as Infinovae's webhook.send.ts makes them."""

from __future__ import annotations

import inspect
from typing import Any

import pytest

from infinovae import WebhookVerificationError, sign_webhook, verify_webhook

SECRET = "whsec_test_8f2c"
TIMESTAMP = "1797069600"
BODY = (
    '{"id":"6759a1b2c3d4e5f601234567","event":"invoice.validated","entity":"65f000000000000000000001",'
    '"occurredAt":"2026-12-12T10:00:00.000Z","actor":"65f0000000000000000000aa",'
    '"data":{"id":"inv1","ref":"FA2612-0001"},"record":{"id":"inv1","ref":"FA2612-0001","total":12000}}'
).encode()
# Computed by Node.js exactly as Infinovae's `webhook.send.ts` signs:
# `v1=` + createHmac('sha256', secret).update(`${timestamp}.${body}`).digest('hex').
SIGNATURE = "v1=ffb9e2934c237f0646b17d1022c12116f01c164e22d662b8aa36b61a1080024f"
NOW = 1797069610


def headers(**changes: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "content-type": "application/json",
        "x-infinovae-event": "invoice.validated",
        "x-infinovae-delivery": "6759a1b2c3d4e5f601234567",
        "x-infinovae-timestamp": TIMESTAMP,
        "x-infinovae-signature": SIGNATURE,
    }
    for name, value in changes.items():
        key = name.replace("_", "-")
        if value is None:
            base.pop(key, None)
        else:
            base[key] = value
    return base


def refused(body: bytes | str, given: Any, secret: str = SECRET, now: float = NOW) -> str:
    with pytest.raises(WebhookVerificationError) as caught:
        verify_webhook(body, given, secret, 300, now)
    return caught.value.code


def test_accepts_a_delivery_signed_as_infinovae_signs_it() -> None:
    event = verify_webhook(BODY, headers(), SECRET, now=NOW)
    assert event.event == "invoice.validated"
    assert event.delivery == "6759a1b2c3d4e5f601234567"
    assert event.timestamp == int(TIMESTAMP)
    assert event.data == {"id": "inv1", "ref": "FA2612-0001"}
    assert event.record is not None
    assert event.record["total"] == 12000
    assert event.payload["entity"] == "65f000000000000000000001"
    assert event.payload["occurredAt"] == "2026-12-12T10:00:00.000Z"


def test_takes_headers_in_any_case_lists_environ_and_pairs() -> None:
    shouting = {name.upper(): [value] for name, value in headers().items()}
    assert verify_webhook(BODY, shouting, SECRET, now=NOW).event == "invoice.validated"
    environ = {"HTTP_" + name.upper().replace("-", "_"): value for name, value in headers().items()}
    assert verify_webhook(BODY, environ, SECRET, now=NOW).event == "invoice.validated"
    asgi = [(name.encode(), str(value).encode()) for name, value in headers().items()]
    assert verify_webhook(BODY, asgi, SECRET, now=NOW).event == "invoice.validated"
    # A body given as text is taken as its UTF-8 bytes; a memoryview as it is.
    assert verify_webhook(BODY.decode(), headers(), SECRET.encode(), now=NOW).delivery == "6759a1b2c3d4e5f601234567"
    assert verify_webhook(memoryview(BODY), headers(), SECRET, now=NOW).event == "invoice.validated"


def test_matches_the_signature_sign_webhook_makes() -> None:
    assert sign_webhook(SECRET, TIMESTAMP, BODY) == SIGNATURE
    assert sign_webhook(SECRET, int(TIMESTAMP), BODY.decode()) == SIGNATURE


def test_takes_a_non_ascii_body_byte_for_byte() -> None:
    accented = '{"id":"d1","event":"customer.created","data":{"name":"Société Générale — Été"}}'.encode()
    # Node.js, as above.
    signature = "v1=6a499b5446503bef252468588c52e18e4b1a0baf1a5d8ac86499dddecf993d51"
    event = verify_webhook(accented, headers(x_infinovae_signature=signature), SECRET, now=NOW)
    assert event.data == {"name": "Société Générale — Été"}
    assert event.record is None
    # Headers first, the body's own values otherwise.
    bare = {"x-infinovae-timestamp": TIMESTAMP, "x-infinovae-signature": signature}
    event = verify_webhook(accented, bare, SECRET, now=NOW)
    assert event.event == "customer.created"
    assert event.delivery == "d1"


def test_refuses_a_delivery_outside_the_tolerance() -> None:
    assert refused(BODY, headers(), now=int(TIMESTAMP) + 301) == "timestamp_out_of_tolerance"
    assert refused(BODY, headers(), now=int(TIMESTAMP) - 301) == "timestamp_out_of_tolerance"
    verify_webhook(BODY, headers(), SECRET, 300, int(TIMESTAMP) + 300)
    verify_webhook(BODY, headers(), SECRET, 3600, int(TIMESTAMP) + 3000)


def test_refuses_a_tampered_body_a_wrong_secret_a_replayed_signature_with_a_new_timestamp() -> None:
    assert refused(BODY.replace(b"12000", b"1"), headers()) == "bad_signature"
    assert refused(BODY, headers(), "another") == "bad_signature"
    assert refused(BODY, headers(x_infinovae_timestamp=str(NOW))) == "bad_signature"
    flipped = SIGNATURE[:-1] + ("1" if SIGNATURE.endswith("0") else "0")
    assert refused(BODY, headers(x_infinovae_signature=flipped)) == "bad_signature"
    assert refused(BODY, headers(x_infinovae_signature=SIGNATURE[3:])) == "bad_signature"
    assert refused(BODY, headers(x_infinovae_signature="v0=" + SIGNATURE[3:])) == "bad_signature"
    # Several signatures: one valid is enough.
    verify_webhook(BODY, headers(x_infinovae_signature="v2=abc, " + SIGNATURE), SECRET, now=NOW)
    # In capitals: still the same hex.
    verify_webhook(BODY, headers(x_infinovae_signature="v1=" + SIGNATURE[3:].upper()), SECRET, now=NOW)


def test_refuses_missing_or_malformed_headers_and_a_body_that_is_not_json() -> None:
    assert refused(BODY, headers(x_infinovae_signature=None)) == "missing_header"
    assert refused(BODY, headers(x_infinovae_signature=[])) == "missing_header"
    assert refused(BODY, headers(x_infinovae_timestamp="12a")) == "bad_timestamp"
    assert refused(BODY, headers(x_infinovae_timestamp="１２")) == "bad_timestamp"
    text = b"not json"
    assert refused(text, headers(x_infinovae_signature=sign_webhook(SECRET, TIMESTAMP, text))) == "bad_payload"
    string = b'"a string"'
    assert refused(string, headers(x_infinovae_signature=sign_webhook(SECRET, TIMESTAMP, string))) == "bad_payload"
    with pytest.raises(ValueError, match="secret"):
        verify_webhook(BODY, headers(), "", now=NOW)
    with pytest.raises(TypeError, match="raw body"):
        verify_webhook({"id": "x"}, headers(), SECRET, now=NOW)  # type: ignore[arg-type]


def test_compares_in_constant_time() -> None:
    # hmac.compare_digest, not ==: checked in the source, as timing cannot be measured reliably here.
    from infinovae import _webhook

    assert "hmac.compare_digest(expected, value.lower())" in inspect.getsource(_webhook)

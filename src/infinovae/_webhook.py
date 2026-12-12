"""Checking that a webhook delivery comes from Infinovae.

Each delivery is a POST whose ``x-infinovae-signature`` is ``v1=`` and the
HMAC-SHA256, in lowercase hex, of ``<x-infinovae-timestamp>.<raw body>``
keyed with the webhook's secret.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import time
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Protocol, TypeAlias, Union

from typing_extensions import TypedDict

from ._errors import WebhookVerificationError

DEFAULT_TOLERANCE = 300


class _HasItems(Protocol):
    def items(self) -> Iterable[tuple[Any, Any]]: ...


#: The headers of a request: anything with ``items()`` (Flask's
#: ``request.headers``, Starlette's, ``http.server``'s, a dict, a WSGI environ
#: with ``HTTP_*`` keys) or pairs (an ASGI scope's), their names in any case,
#: a value or a list of values each.
HeadersLike: TypeAlias = Union[_HasItems, Iterable[tuple[Any, Any]]]


class WebhookPayload(TypedDict):
    """The body of a delivery."""

    #: The delivery's id.
    id: str
    #: The event, as ``invoice.validated``.
    event: str
    #: The entity where it happened.
    entity: str
    #: When, in ISO 8601, UTC.
    occurredAt: str
    #: The account that did it; empty for a scheduled task.
    actor: str
    #: What the event says of itself.
    data: dict[str, Any]
    #: The record concerned, read with the webhook owner's rights, or ``None``.
    record: dict[str, Any] | None


@dataclass(frozen=True)
class WebhookEvent:
    """A verified webhook delivery."""

    #: ``x-infinovae-event``, as ``invoice.validated``.
    event: str
    #: ``x-infinovae-delivery``: keep the ones processed, and do not process one twice.
    delivery: str
    #: ``x-infinovae-timestamp``, in seconds since the epoch.
    timestamp: int
    #: The body: ``id``, ``event``, ``entity``, ``occurredAt``, ``actor``, ``data`` and ``record``.
    payload: WebhookPayload

    @property
    def data(self) -> dict[str, Any]:
        """What the event says of itself."""
        return self.payload["data"]

    @property
    def record(self) -> dict[str, Any] | None:
        """The record concerned, or ``None``."""
        return self.payload["record"]


def sign_webhook(secret: str | bytes, timestamp: str | int, raw_body: str | bytes) -> str:
    """The signature Infinovae puts on a delivery: ``v1=<hex>``. For tests,
    and for sending deliveries to oneself."""
    return "v1=" + _hmac(secret, str(timestamp), _bytes(raw_body))


def verify_webhook(
    raw_body: str | bytes | bytearray | memoryview,
    headers: HeadersLike,
    secret: str | bytes,
    tolerance: int = DEFAULT_TOLERANCE,
    now: float | None = None,
) -> WebhookEvent:
    """Checks a delivery and returns what it says, or raises a
    ``WebhookVerificationError`` (answer ``401`` then).

    The signature is compared in constant time (``hmac.compare_digest``), and
    a timestamp more than ``tolerance`` seconds away from now is refused, so
    an intercepted delivery cannot be replayed later.

    ``raw_body`` is the body exactly as it arrived, before any JSON decoding:
    Flask's ``request.get_data()``, FastAPI's ``await request.body()``.
    ``now`` is now in seconds (tests).
    """
    if not secret:
        raise ValueError("verify_webhook() needs the webhook secret")
    normalized = _normalize(headers)
    timestamp = normalized.get("x-infinovae-timestamp", "")
    signature = normalized.get("x-infinovae-signature", "")
    if not timestamp or not signature:
        raise WebhookVerificationError(
            WebhookVerificationError.MISSING_HEADER, "x-infinovae-timestamp or x-infinovae-signature missing"
        )
    if not re.fullmatch(r"[0-9]{1,12}", timestamp):
        raise WebhookVerificationError(
            WebhookVerificationError.BAD_TIMESTAMP, "x-infinovae-timestamp is not a number of seconds"
        )
    current = time.time() if now is None else now
    if abs(current - int(timestamp)) > tolerance:
        raise WebhookVerificationError(
            WebhookVerificationError.TIMESTAMP_OUT_OF_TOLERANCE,
            f"x-infinovae-timestamp is more than {tolerance} seconds away from now",
        )

    body = _bytes(raw_body)
    expected = _hmac(secret, timestamp, body)
    # ``v1=<hex>``; several, comma-separated, should a later version add its own.
    valid = False
    for part in signature.split(","):
        version, separator, value = part.strip().partition("=")
        if not separator or version != "v1" or not re.fullmatch(r"[0-9a-fA-F]{64}", value):
            continue
        if hmac.compare_digest(expected, value.lower()):
            valid = True
    if not valid:
        raise WebhookVerificationError(WebhookVerificationError.BAD_SIGNATURE, "the signature does not match")

    try:
        decoded = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise WebhookVerificationError(WebhookVerificationError.BAD_PAYLOAD, "the body is not JSON") from None
    if not isinstance(decoded, dict):
        raise WebhookVerificationError(WebhookVerificationError.BAD_PAYLOAD, "the body is not a JSON object")

    def text(key: str) -> str:
        value = decoded.get(key)
        return value if isinstance(value, str) else ""

    record = decoded.get("record")
    payload: WebhookPayload = {
        **decoded,
        "id": text("id"),
        "event": text("event"),
        "entity": text("entity"),
        "occurredAt": text("occurredAt"),
        "actor": text("actor"),
        "data": decoded["data"] if isinstance(decoded.get("data"), dict) else {},
        "record": record if isinstance(record, dict) else None,
    }
    return WebhookEvent(
        event=normalized.get("x-infinovae-event") or payload["event"],
        delivery=normalized.get("x-infinovae-delivery") or payload["id"],
        timestamp=int(timestamp),
        payload=payload,
    )


def _hmac(secret: str | bytes, timestamp: str, body: bytes) -> str:
    key = secret.encode("utf-8") if isinstance(secret, str) else secret
    return hmac.new(key, timestamp.encode("ascii") + b"." + body, hashlib.sha256).hexdigest()


def _bytes(raw_body: str | bytes | bytearray | memoryview) -> bytes:
    if isinstance(raw_body, str):
        return raw_body.encode("utf-8")
    if isinstance(raw_body, (bytes, bytearray, memoryview)):
        return bytes(raw_body)
    raise TypeError("the raw body is bytes (or a str), exactly as received: not parsed JSON")


def _normalize(headers: HeadersLike) -> dict[str, str]:
    """Header names in lowercase, a WSGI environ's ``HTTP_X_INFINOVAE_EVENT``
    as ``x-infinovae-event``, the first value of a list."""
    items: Iterable[tuple[Any, Any]] = headers.items() if hasattr(headers, "items") else headers
    normalized: dict[str, str] = {}
    for raw_name, raw_value in items:
        name = raw_name.decode("latin-1") if isinstance(raw_name, bytes) else str(raw_name)
        name = name.lower()
        if name.startswith("http_"):
            name = name[5:].replace("_", "-")
        value = raw_value
        if isinstance(value, (list, tuple)):
            value = value[0] if value else None
        if isinstance(value, bytes):
            value = value.decode("latin-1")
        if not isinstance(value, (str, int)) or isinstance(value, bool) or name in normalized:
            continue
        normalized[name] = str(value).strip()
    return normalized

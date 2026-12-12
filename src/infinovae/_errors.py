"""What the client raises when Infinovae refuses a call, or does not answer."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from ._types import RateLimit


@dataclass(frozen=True)
class FieldError:
    """One field a request got wrong (``request.validation_failed``)."""

    path: str
    code: str
    message: str


def _text(values: dict[str, Any], key: str) -> str:
    value = values.get(key)
    return value if isinstance(value, str) else ""


class InfinovaeError(Exception):
    """A call Infinovae refused: the HTTP status and the problem's stable ``code``.

    Built from the API's ``application/problem+json`` answer (RFC 9457):
    ``code`` (``invoice.not_found``, ``conflict.stale_version``) is what to
    test; ``detail`` is the variable part (a permission, a field), never a
    sentence to show.

    Raised as the subclass of its status: ``NotFoundError``,
    ``ConflictError``, ``ValidationError``… Catch this class for all.
    """

    def __init__(
        self,
        status: int,
        code: str,
        *,
        operation: str,
        title: str | None = None,
        detail: str | None = None,
        errors: list[FieldError] | None = None,
        request_id: str | None = None,
        retry_after: int | None = None,
        rate_limit: RateLimit | None = None,
        body: dict[str, Any] | str | None = None,
    ) -> None:
        super().__init__(f"{operation}: {status} {code}" + (f" ({detail})" if detail else ""))
        self.status = status
        #: The problem's stable, machine-readable code: what to test.
        self.code = code
        self.title = title if title is not None else code
        #: The variable part: a permission, a field, a value; never a sentence.
        self.detail = detail
        #: One per field a request got wrong (``request.validation_failed``).
        self.errors: list[FieldError] = errors or []
        #: The server's request id, when it sends one (``x-request-id``).
        self.request_id = request_id
        #: Seconds to wait before asking again (``Retry-After``), on a 429 or a 503.
        self.retry_after = retry_after
        #: The token's rate, when the answer said it.
        self.rate_limit = rate_limit
        #: The operation called, as ``invoice.validate``, or ``METHOD /path`` for a raw request.
        self.operation = operation
        #: The whole problem document, or the text answered if it was none.
        self.body = body

    @staticmethod
    def from_answer(
        operation: str,
        status: int,
        body: dict[str, Any] | str | None,
        request_id: str | None = None,
        retry_after: int | None = None,
        rate_limit: RateLimit | None = None,
    ) -> InfinovaeError:
        """The exception for a refusal: the subclass of its status."""
        problem = body if isinstance(body, dict) else {}
        code = problem.get("code") if isinstance(problem.get("code"), str) else f"http.{status}"
        assert isinstance(code, str)
        listed = problem.get("errors")
        errors = [
            FieldError(path=_text(error, "path"), code=_text(error, "code"), message=_text(error, "message"))
            for error in (listed if isinstance(listed, list) else [])
            if isinstance(error, dict)
        ]
        kind: type[InfinovaeError]
        if status == 400 and (code == "request.validation_failed" or errors):
            kind = ValidationError
        elif status == 400:
            kind = BadRequestError
        elif status == 401:
            kind = AuthenticationError
        elif status == 403:
            kind = PermissionDeniedError
        elif status == 404:
            kind = NotFoundError
        elif status == 409:
            kind = ConflictError
        elif status == 429:
            kind = RateLimitError
        elif status >= 500:
            kind = ServerError
        else:
            kind = InfinovaeError
        title = problem.get("title")
        detail = problem.get("detail")
        return kind(
            status,
            code,
            operation=operation,
            title=title if isinstance(title, str) else None,
            detail=detail if isinstance(detail, str) else None,
            errors=errors,
            request_id=request_id,
            retry_after=retry_after,
            rate_limit=rate_limit,
            body=body,
        )

    def is_not_found(self) -> bool:
        """404: the record does not exist, or the token cannot see it."""
        return self.status == 404

    def is_conflict(self) -> bool:
        """409: a stale version, a duplicate value, a record in the wrong state."""
        return self.status == 409

    def is_rate_limited(self) -> bool:
        """429: too many calls; see ``retry_after``."""
        return self.status == 429

    def is_validation(self) -> bool:
        """400 with field errors (``request.validation_failed``); see ``errors``."""
        return self.status == 400 and (self.code == "request.validation_failed" or bool(self.errors))

    def is_unauthorized(self) -> bool:
        """401: the token is unknown, expired or revoked."""
        return self.status == 401

    def is_forbidden(self) -> bool:
        """403: the token lacks the permission (``detail`` names it), or the module is off."""
        return self.status == 403


class BadRequestError(InfinovaeError):
    """400 Bad Request."""


class ValidationError(BadRequestError):
    """400 with field errors (``request.validation_failed``): see ``errors``."""


class AuthenticationError(InfinovaeError):
    """401: the token is unknown, expired or revoked."""


class PermissionDeniedError(InfinovaeError):
    """403: the token lacks the permission (``detail`` names it), or the module is off."""


class NotFoundError(InfinovaeError):
    """404: the record does not exist, or the token cannot see it."""


class ConflictError(InfinovaeError):
    """409: a stale version, a duplicate value, a record in the wrong state."""


class RateLimitError(InfinovaeError):
    """429 Too Many Requests: see ``retry_after`` and ``rate_limit``."""


class ServerError(InfinovaeError):
    """5xx: the server failed, or is unavailable for a while (503)."""


class InfinovaeConnectionError(Exception):
    """No usable answer at all: the network failed, the call timed out, or the answer broke off."""

    def __init__(
        self, operation: str, timed_out: bool, cause: BaseException | None = None, reason: str | None = None
    ) -> None:
        if timed_out:
            why = "timed out"
        else:
            why = "connection failed" + (reason if reason is not None else (f" ({cause})" if cause else ""))
        super().__init__(f"{operation}: {why}")
        #: The operation called, as ``invoice.validate``, or ``METHOD /path`` for a raw request.
        self.operation = operation
        #: Whether it timed out.
        self.timed_out = timed_out
        self.__cause__ = cause


WebhookVerificationCode = Literal[
    "missing_header", "bad_timestamp", "timestamp_out_of_tolerance", "bad_signature", "bad_payload"
]


class WebhookVerificationError(Exception):
    """A webhook delivery that is not from Infinovae, was altered, or comes too late: answer 401.

    ``code`` says why: ``missing_header``, ``bad_timestamp``,
    ``timestamp_out_of_tolerance``, ``bad_signature`` or ``bad_payload``.
    """

    MISSING_HEADER: WebhookVerificationCode = "missing_header"
    BAD_TIMESTAMP: WebhookVerificationCode = "bad_timestamp"
    TIMESTAMP_OUT_OF_TOLERANCE: WebhookVerificationCode = "timestamp_out_of_tolerance"
    BAD_SIGNATURE: WebhookVerificationCode = "bad_signature"
    BAD_PAYLOAD: WebhookVerificationCode = "bad_payload"

    def __init__(self, code: WebhookVerificationCode, message: str) -> None:
        super().__init__(message)
        self.code: WebhookVerificationCode = code

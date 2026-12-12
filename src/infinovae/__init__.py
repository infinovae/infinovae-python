"""The Python client for the Infinovae REST API.

::

    from infinovae import Infinovae

    infinovae = Infinovae(base_url="https://erp.example.com", token=os.environ["INFINOVAE_TOKEN"])
    page = infinovae.invoice.list({"status": "validated", "late": True})

Every public operation as a method named after its ``operationId``
(``client.invoice.validate(id, body)``), retries, idempotency keys, typed
errors, pages, files, exact money and webhook verification.
"""

from ._client import AsyncInfinovae, Infinovae, retry_after_seconds
from ._errors import (
    AuthenticationError,
    BadRequestError,
    ConflictError,
    FieldError,
    InfinovaeConnectionError,
    InfinovaeError,
    NotFoundError,
    PermissionDeniedError,
    RateLimitError,
    ServerError,
    ValidationError,
    WebhookVerificationError,
)
from ._files import File, Upload
from ._generated import CONTRACT_VERSION
from ._money import HALF_AWAY, REJECT, Money, Scale, from_minor, to_minor
from ._pager import AsyncPager, Pager
from ._types import PathParam, RateLimit, RequestOptions, ResponseInfo, UploadFile
from ._version import __version__
from ._webhook import WebhookEvent, WebhookPayload, sign_webhook, verify_webhook

__all__ = [
    "CONTRACT_VERSION",
    "HALF_AWAY",
    "REJECT",
    "AsyncInfinovae",
    "AsyncPager",
    "AuthenticationError",
    "BadRequestError",
    "ConflictError",
    "FieldError",
    "File",
    "Infinovae",
    "InfinovaeConnectionError",
    "InfinovaeError",
    "Money",
    "NotFoundError",
    "Pager",
    "PathParam",
    "PermissionDeniedError",
    "RateLimit",
    "RateLimitError",
    "RequestOptions",
    "ResponseInfo",
    "Scale",
    "ServerError",
    "Upload",
    "UploadFile",
    "ValidationError",
    "WebhookEvent",
    "WebhookPayload",
    "WebhookVerificationError",
    "__version__",
    "from_minor",
    "retry_after_seconds",
    "sign_webhook",
    "to_minor",
    "verify_webhook",
]

"""Types the client and the generated code share."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import IO, Literal, TypeAlias, Union

import httpx
from typing_extensions import TypedDict

from ._files import Upload

#: A path parameter: an id, a code. Sent URL-encoded.
PathParam: TypeAlias = Union[str, int]

#: A file field of an upload: an ``Upload``, bytes, a path (``pathlib.Path``)
#: or a binary file object. A plain ``str`` is sent as text, never read as a path.
UploadFile: TypeAlias = Union[Upload, bytes, bytearray, memoryview, os.PathLike[str], IO[bytes]]


class RequestOptions(TypedDict, total=False):
    """What every generated method takes as keyword arguments, beside its parameters."""

    #: The ``Idempotency-Key`` to send: every POST gets a random one unless
    #: given; ``False`` sends none.
    idempotency_key: str | Literal[False]
    #: Headers for this call.
    headers: Mapping[str, str]
    #: Retries after a 429, a 503 or a network failure, for this call.
    max_retries: int
    #: This call's timeout per attempt, in seconds.
    timeout: float


@dataclass(frozen=True)
class RateLimit:
    """The rate a token is held to, as the last answer said it (``X-RateLimit-*``)."""

    #: Calls allowed per minute.
    limit: int
    #: Calls left in the current minute.
    remaining: int
    #: Seconds until the count starts again.
    reset: int

    @staticmethod
    def from_headers(headers: httpx.Headers) -> RateLimit | None:
        """From an answer's ``X-RateLimit-*`` headers, when it has them."""
        limit = headers.get("x-ratelimit-limit")
        remaining = headers.get("x-ratelimit-remaining")
        if not limit or not remaining:
            return None
        reset = headers.get("x-ratelimit-reset")
        try:
            return RateLimit(int(limit), int(remaining), int(reset) if reset else 0)
        except ValueError:
            return None


@dataclass(frozen=True)
class ResponseInfo:
    """What the client tells ``on_response`` of each answer, retried ones included."""

    #: The operation, as ``invoice.validate``, or ``METHOD /path`` for a raw request.
    operation: str
    method: str
    url: str
    status: int
    #: 0 for the first attempt, 1 for the first retry…
    attempt: int
    headers: httpx.Headers

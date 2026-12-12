"""The clients: ``Infinovae`` (synchronous) and ``AsyncInfinovae``.

Authentication, retries, idempotency keys, refusals as typed exceptions, the
token's rate, pages and files. The operations themselves
(``client.invoice.list()``) are the generated namespaces of ``Facade`` and
``AsyncFacade``.
"""

from __future__ import annotations

import importlib
import inspect
import json as _json
import math
import random
import re
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from email.utils import parsedate_to_datetime
from types import TracebackType
from typing import TYPE_CHECKING, Any, Literal, TypeAlias, Union
from urllib.parse import quote

import anyio
import httpx
from typing_extensions import Self

from ._errors import InfinovaeConnectionError, InfinovaeError
from ._files import File, Multipart, as_text, iso_date
from ._generated._facade import NAMESPACES, AsyncFacade, Facade
from ._money import Money
from ._pager import AsyncPager, Pager
from ._types import RateLimit, ResponseInfo
from ._version import __version__

#: Methods a server may receive twice without harm (RFC 9110).
_IDEMPOTENT = frozenset({"GET", "HEAD", "OPTIONS", "PUT", "DELETE"})
_BASE_DELAY = 0.5
_MAX_DELAY = 8.0
# The generated operations' flags, as scripts/generate.py writes them.
F_JSON = 1
F_MULTIPART = 2
F_PAGED = 4
F_NOT_A_LIST = 8
F_QUERY = 16
_OPTIONS = frozenset({"idempotency_key", "headers", "max_retries", "timeout"})
_MISSING: Any = object()

Token: TypeAlias = Union[str, Callable[[], str], None]
AsyncToken: TypeAlias = Union[str, Callable[[], Union[str, Awaitable[str]]], None]


def retry_after_seconds(value: str | None, now: float | None = None) -> int | None:
    """``Retry-After``: seconds, or an HTTP date."""
    text = (value or "").strip()
    if not text:
        return None
    if re.fullmatch(r"[0-9]+(\.[0-9]+)?", text):
        return math.ceil(float(text))
    try:
        moment = parsedate_to_datetime(text)
    except (TypeError, ValueError):
        return None
    return max(0, math.ceil(moment.timestamp() - (time.time() if now is None else now)))


def _query_string(query: Mapping[str, Any] | None) -> str:
    """``?a=1&b=true&c=x&c=y``: ``None`` left out, booleans as ``true``/``false``,
    lists repeated, dates in ISO 8601, objects as JSON."""
    pairs: list[str] = []
    for name, value in (query or {}).items():
        for one in value if isinstance(value, (list, tuple)) else [value]:
            if one is None:
                continue
            pairs.append(f"{quote(str(name), safe='')}={quote(as_text(one), safe='')}")
    return "?" + "&".join(pairs) if pairs else ""


def _json_ready(value: Any) -> Any:
    """Dates as ISO 8601 strings, as the API reads them; ``Money`` as its
    decimal string. A ``Decimal`` is refused: the API takes amounts as
    integers in minor units (``to_minor()``)."""
    if isinstance(value, date):
        return iso_date(value)
    if isinstance(value, Money):
        return str(value)
    if isinstance(value, Decimal):
        raise TypeError(f"{value!r}: send amounts as integers in minor units, as to_minor('{value}', 2)")
    if isinstance(value, Mapping):
        return {str(key): _json_ready(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_ready(item) for item in value]
    return value


def _fill_path(operation: str, path: str, params: Mapping[str, Any]) -> str:
    def fill(match: re.Match[str]) -> str:
        value = params.get(match.group(1))
        if value is None or value == "" or isinstance(value, bool) or not isinstance(value, (str, int)):
            raise ValueError(f'{operation}: path parameter "{match.group(1)}" is missing')
        return quote(str(value), safe="")

    return re.sub(r"\{([^}]+)\}", fill, path)


def _is_json(content_type: str) -> bool:
    return bool(re.search(r"[/+]json\b", content_type, re.IGNORECASE))


def _check_options(options: Mapping[str, Any], operation: str) -> None:
    for name in options:
        if name not in _OPTIONS:
            known = ", ".join(sorted(_OPTIONS))
            raise TypeError(f'{operation}: unknown option "{name}" (known: {known})')


@dataclass
class _Prepared:
    """A request ready to send, and how it may be sent again."""

    operation: str
    method: str
    url: str
    headers: dict[str, str]
    content: bytes | None
    safe: bool
    max_retries: int
    timeout: float | None


def _next_page(answer: Any, page: int) -> tuple[list[Any], bool]:
    """A page's items, and whether there may be another."""
    data = answer.get("data") if isinstance(answer, dict) else None
    items = list(data) if isinstance(data, list) else []
    meta = answer.get("meta") if isinstance(answer, dict) else None
    meta = meta if isinstance(meta, dict) else {}
    given = meta.get("limit")
    limit = given if isinstance(given, int) and not isinstance(given, bool) else len(items)
    if not items or len(items) < limit:
        return items, False
    total = meta.get("total")
    if meta.get("atLeast") is not True and isinstance(total, int) and page * limit >= total:
        return items, False
    return items, True


class _Base:
    """What both clients share: the request's making and the answer's reading."""

    _http_owned: bool

    def __init__(
        self,
        base_url: str,
        *,
        timeout: float,
        max_retries: int,
        max_retry_after_seconds: float,
        headers: Mapping[str, str] | None,
        on_response: Callable[[ResponseInfo], None] | None,
    ) -> None:
        base = (base_url or "").strip().rstrip("/")
        if not base:
            raise ValueError("Infinovae: base_url is required")
        self._base = base if base.endswith("/api/v1") else f"{base}/api/v1"
        self._timeout = timeout
        self._max_retries = max_retries
        self._max_retry_after_seconds = max_retry_after_seconds
        self._headers = dict(headers or {})
        self._on_response = on_response
        self._rate_limit: RateLimit | None = None

    @property
    def base_url(self) -> str:
        """The API's address, ``/api/v1`` included."""
        return self._base

    @property
    def rate_limit(self) -> RateLimit | None:
        """The token's rate, as the last answer said it (``X-RateLimit-*``)."""
        return self._rate_limit

    def __dir__(self) -> list[str]:
        return sorted({*super().__dir__(), *NAMESPACES})

    def _namespace(self, name: str, prefix: str) -> Any:
        spec = NAMESPACES.get(name)
        if spec is None:
            raise AttributeError(f"{type(self).__name__} has no attribute or namespace {name!r}")
        module = importlib.import_module(f"infinovae._generated.{spec[0]}")
        built = getattr(module, prefix + spec[1])(self)
        self.__dict__[name] = built
        return built

    def _prepare(
        self,
        operation: str,
        method: str,
        path: str,
        query: Mapping[str, Any] | None,
        json: Any,
        multipart: Mapping[str, Any] | None,
        idempotency_key: str | Literal[False] | None,
        headers: Mapping[str, str] | None,
        max_retries: int | None,
        timeout: float | None,
    ) -> _Prepared:
        method = method.upper()
        url = self._base + path + _query_string(query)
        sent = {"User-Agent": f"infinovae-python/{__version__}", **self._headers, **(headers or {})}
        content: bytes | None = None
        if multipart is not None:
            form = Multipart(dict(multipart))
            content = form.body()
            sent["Content-Type"] = form.content_type
        elif json is not _MISSING and json is not None:
            content = _json.dumps(_json_ready(json), ensure_ascii=False, separators=(",", ":")).encode()
            sent["Content-Type"] = "application/json"

        # A POST may be sent again only with a key: the server then answers it as the first time.
        given = next((value for name, value in sent.items() if name.lower() == "idempotency-key"), None)
        key = given if given is not None else (idempotency_key if isinstance(idempotency_key, str) else None)
        if key is None and method == "POST" and idempotency_key is not False:
            key = str(uuid.uuid4())
        if key is not None and given is None:
            sent["Idempotency-Key"] = key
        return _Prepared(
            operation=operation,
            method=method,
            url=url,
            headers=sent,
            content=content,
            safe=method in _IDEMPOTENT or key is not None,
            max_retries=self._max_retries if max_retries is None else max_retries,
            timeout=timeout,
        )

    def _prepare_call(
        self,
        operation: str,
        method: str,
        path: str,
        params: Mapping[str, Any],
        query: Mapping[str, Any] | None,
        body: Any,
        options: Mapping[str, Any],
        flags: int,
    ) -> _Prepared:
        _check_options(options, operation)
        return self._prepare(
            operation,
            method,
            _fill_path(operation, path, params),
            query,
            body if flags & F_JSON else _MISSING,
            body if flags & F_MULTIPART and body is not None else None,
            options.get("idempotency_key"),
            options.get("headers"),
            options.get("max_retries"),
            options.get("timeout"),
        )

    def _check_pages(self, operation: str, flags: int) -> None:
        if not flags & F_PAGED or flags & F_NOT_A_LIST:
            raise ValueError(f"{operation} is not a paged list: call it once, it answers the whole list")

    def _build(self, http: httpx.Client | httpx.AsyncClient, prepared: _Prepared, token: str | None) -> httpx.Request:
        headers = dict(prepared.headers)
        if token:
            headers["Authorization"] = f"Bearer {token}"
        extra: dict[str, Any] = {} if prepared.timeout is None else {"timeout": prepared.timeout}
        return http.build_request(prepared.method, prepared.url, headers=headers, content=prepared.content, **extra)

    def _observe(self, prepared: _Prepared, response: httpx.Response, attempt: int) -> RateLimit | None:
        rate = RateLimit.from_headers(response.headers)
        if rate is not None:
            self._rate_limit = rate
        if self._on_response is not None:
            self._on_response(
                ResponseInfo(
                    prepared.operation, prepared.method, prepared.url, response.status_code, attempt, response.headers
                )
            )
        return rate

    @staticmethod
    def _read(response: httpx.Response) -> Any:
        """A successful answer: JSON, ``None``, or a ``File``. Raises
        ``ValueError`` when the JSON is broken."""
        status = response.status_code
        if status in (204, 205) or response.headers.get("content-length") == "0":
            return None
        content_type = response.headers.get("content-type") or ""
        if not content_type or _is_json(content_type):
            if not response.content:
                return None
            if not content_type:
                try:
                    return _json.loads(response.content)
                except ValueError:
                    return response.text
            return _json.loads(response.content)
        return File.from_response(response)

    @staticmethod
    def _error(operation: str, response: httpx.Response, rate: RateLimit | None) -> InfinovaeError:
        text = response.text
        body: dict[str, Any] | str | None = text or None
        if text:
            try:
                parsed = _json.loads(text)
            except ValueError:
                pass  # Not JSON: a proxy's page.
            else:
                if isinstance(parsed, dict):
                    body = parsed
        return InfinovaeError.from_answer(
            operation,
            response.status_code,
            body,
            response.headers.get("x-request-id") or None,
            retry_after_seconds(response.headers.get("retry-after")),
            rate,
        )

    def _wait_before_retry(
        self, prepared: _Prepared, status: int, error: InfinovaeError, attempt: int, backoff: float
    ) -> float | None:
        # A 429 is refused before anything runs: always safe to send again.
        retryable = status == 429 or (status == 503 and prepared.safe)
        if retryable and attempt < prepared.max_retries:
            wait = float(error.retry_after) if error.retry_after is not None else backoff
            if wait <= self._max_retry_after_seconds:
                return wait
        return None

    @staticmethod
    def _backoff(attempt: int) -> float:
        return float(min(_MAX_DELAY, _BASE_DELAY * 2.0**attempt) * (0.75 + random.random() * 0.5))  # noqa: S311


class Infinovae(_Base, Facade):
    """The Infinovae API client::

        infinovae = Infinovae(base_url="https://erp.example.com", token=os.environ["INFINOVAE_TOKEN"])
        page = infinovae.invoice.list({"status": "validated"})

    Use it as a context manager, or call ``close()``, to release its
    connections. ``AsyncInfinovae`` is the same with ``await``.
    """

    def __init__(
        self,
        base_url: str,
        token: Token = None,
        *,
        timeout: float = 60.0,
        max_retries: int = 2,
        max_retry_after_seconds: float = 60,
        headers: Mapping[str, str] | None = None,
        on_response: Callable[[ResponseInfo], None] | None = None,
        http_client: httpx.Client | None = None,
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        """
        :param base_url: The installation's address, as ``https://erp.example.com``; ``/api/v1`` is added unless there.
        :param token: An API token, ``inv_…`` (Settings › API), or a function giving one, asked on every call.
        :param timeout: Each attempt's timeout in seconds, for the HTTP client this library builds. Default 60.
        :param max_retries: Retries after a 429, a 503 or a network failure. Default 2; 0 for none.
        :param max_retry_after_seconds: The longest ``Retry-After`` waited for; longer, the exception is raised.
        :param headers: Headers sent with every call.
        :param on_response: Called on every answer, retries included, to log or measure.
        :param http_client: An ``httpx.Client`` of your own (a proxy, certificates), with its own timeout.
            It is not closed by ``close()``.
        :param sleep: How to wait, in seconds (tests). Default: ``time.sleep``.
        """
        super().__init__(
            base_url,
            timeout=timeout,
            max_retries=max_retries,
            max_retry_after_seconds=max_retry_after_seconds,
            headers=headers,
            on_response=on_response,
        )
        self._token = token
        self._http_owned = http_client is None
        self._http = http_client or httpx.Client(timeout=httpx.Timeout(timeout, connect=min(timeout, 10.0)))
        self._sleep = sleep or time.sleep

    if not TYPE_CHECKING:

        def __getattr__(self, name: str) -> Any:
            if name.startswith("_"):
                raise AttributeError(name)
            return self._namespace(name, "")

    def close(self) -> None:
        """Releases the connections (not those of an ``http_client`` given)."""
        if self._http_owned:
            self._http.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None, traceback: TracebackType | None
    ) -> None:
        self.close()

    def request(
        self,
        method: str,
        path: str,
        *,
        query: Mapping[str, Any] | None = None,
        json: Any = _MISSING,
        multipart: Mapping[str, Any] | None = None,
        idempotency_key: str | Literal[False] | None = None,
        headers: Mapping[str, str] | None = None,
        max_retries: int | None = None,
        timeout: float | None = None,
    ) -> Any:
        """Any call, by method and path under ``/api/v1``: for an operation the
        facade does not cover. Answers the decoded JSON, ``None``, or a ``File``."""
        method = method.upper()
        path = path if path.startswith("/") else f"/{path}"
        return self._send(
            self._prepare(
                f"{method} {path}", method, path, query, json, multipart, idempotency_key, headers, max_retries, timeout
            )
        )

    def _call(
        self,
        operation: str,
        method: str,
        path: str,
        params: Mapping[str, Any],
        query: Mapping[str, Any] | None,
        body: Any,
        options: Mapping[str, Any],
        flags: int,
    ) -> Any:
        """Runs one operation with the generated method's arguments (internal)."""
        return self._send(self._prepare_call(operation, method, path, params, query, body, options, flags))

    def _pages(
        self,
        operation: str,
        method: str,
        path: str,
        params: Mapping[str, Any],
        query: Mapping[str, Any] | None,
        options: Mapping[str, Any],
        flags: int,
    ) -> Pager[Any]:
        """The items of a paged list, page after page (internal: the generated pagers)."""
        self._check_pages(operation, flags)
        _check_options(options, operation)
        _fill_path(operation, path, params)  # a missing parameter fails now, not when iterated
        start = dict(query or {})

        def walk() -> Iterator[Any]:
            page = int(start.get("page") or 1)
            while True:
                prepared = self._prepare_call(
                    operation, method, path, params, {**start, "page": page}, None, options, 0
                )
                items, more = _next_page(self._send(prepared), page)
                yield from items
                if not more:
                    return
                page += 1

        return Pager(walk)

    def _resolve_token(self) -> str | None:
        return self._token() if callable(self._token) else self._token

    def _send(self, prepared: _Prepared) -> Any:
        token = self._resolve_token()
        attempt = 0
        while True:
            backoff = self._backoff(attempt)
            request = self._build(self._http, prepared, token)
            try:
                response = self._http.send(request)
            except httpx.TransportError as failure:
                # No answer: sent again only if the server may receive it twice.
                if prepared.safe and attempt < prepared.max_retries:
                    self._sleep(backoff)
                    attempt += 1
                    continue
                raise InfinovaeConnectionError(
                    prepared.operation, isinstance(failure, httpx.TimeoutException), failure
                ) from failure

            rate = self._observe(prepared, response, attempt)
            if response.is_success:
                try:
                    return self._read(response)
                except ValueError as broken:
                    # The body is not what it says.
                    if prepared.safe and attempt < prepared.max_retries:
                        self._sleep(backoff)
                        attempt += 1
                        continue
                    raise InfinovaeConnectionError(
                        prepared.operation, False, broken, " (the answer is not valid JSON)"
                    ) from broken

            error = self._error(prepared.operation, response, rate)
            wait = self._wait_before_retry(prepared, response.status_code, error, attempt, backoff)
            if wait is None:
                raise error
            self._sleep(wait)
            attempt += 1


class AsyncInfinovae(_Base, AsyncFacade):
    """The Infinovae API client, asynchronous (asyncio or trio)::

        async with AsyncInfinovae(base_url="https://erp.example.com", token=token) as infinovae:
            page = await infinovae.invoice.list({"status": "validated"})

    Use it as an async context manager, or call ``aclose()``, to release its
    connections.
    """

    def __init__(
        self,
        base_url: str,
        token: AsyncToken = None,
        *,
        timeout: float = 60.0,
        max_retries: int = 2,
        max_retry_after_seconds: float = 60,
        headers: Mapping[str, str] | None = None,
        on_response: Callable[[ResponseInfo], None] | None = None,
        http_client: httpx.AsyncClient | None = None,
        sleep: Callable[[float], Awaitable[None]] | None = None,
    ) -> None:
        """The options of ``Infinovae``; ``token`` may be an async function,
        ``http_client`` an ``httpx.AsyncClient`` and ``sleep`` a coroutine function."""
        super().__init__(
            base_url,
            timeout=timeout,
            max_retries=max_retries,
            max_retry_after_seconds=max_retry_after_seconds,
            headers=headers,
            on_response=on_response,
        )
        self._token = token
        self._http_owned = http_client is None
        self._http = http_client or httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=min(timeout, 10.0)))
        self._sleep = sleep or anyio.sleep

    if not TYPE_CHECKING:

        def __getattr__(self, name: str) -> Any:
            if name.startswith("_"):
                raise AttributeError(name)
            return self._namespace(name, "Async")

    async def aclose(self) -> None:
        """Releases the connections (not those of an ``http_client`` given)."""
        if self._http_owned:
            await self._http.aclose()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self, kind: type[BaseException] | None, error: BaseException | None, traceback: TracebackType | None
    ) -> None:
        await self.aclose()

    async def request(
        self,
        method: str,
        path: str,
        *,
        query: Mapping[str, Any] | None = None,
        json: Any = _MISSING,
        multipart: Mapping[str, Any] | None = None,
        idempotency_key: str | Literal[False] | None = None,
        headers: Mapping[str, str] | None = None,
        max_retries: int | None = None,
        timeout: float | None = None,
    ) -> Any:
        """Any call, by method and path under ``/api/v1``: for an operation the
        facade does not cover. Answers the decoded JSON, ``None``, or a ``File``."""
        method = method.upper()
        path = path if path.startswith("/") else f"/{path}"
        return await self._send(
            self._prepare(
                f"{method} {path}", method, path, query, json, multipart, idempotency_key, headers, max_retries, timeout
            )
        )

    async def _call(
        self,
        operation: str,
        method: str,
        path: str,
        params: Mapping[str, Any],
        query: Mapping[str, Any] | None,
        body: Any,
        options: Mapping[str, Any],
        flags: int,
    ) -> Any:
        """Runs one operation with the generated method's arguments (internal)."""
        return await self._send(self._prepare_call(operation, method, path, params, query, body, options, flags))

    def _pages(
        self,
        operation: str,
        method: str,
        path: str,
        params: Mapping[str, Any],
        query: Mapping[str, Any] | None,
        options: Mapping[str, Any],
        flags: int,
    ) -> AsyncPager[Any]:
        """The items of a paged list, page after page (internal: the generated pagers)."""
        self._check_pages(operation, flags)
        _check_options(options, operation)
        _fill_path(operation, path, params)  # a missing parameter fails now, not when iterated
        start = dict(query or {})

        async def walk() -> AsyncIterator[Any]:
            page = int(start.get("page") or 1)
            while True:
                prepared = self._prepare_call(
                    operation, method, path, params, {**start, "page": page}, None, options, 0
                )
                items, more = _next_page(await self._send(prepared), page)
                for item in items:
                    yield item
                if not more:
                    return
                page += 1

        return AsyncPager(walk)

    async def _resolve_token(self) -> str | None:
        token = self._token() if callable(self._token) else self._token
        if inspect.isawaitable(token):
            token = await token
        return token

    async def _send(self, prepared: _Prepared) -> Any:
        token = await self._resolve_token()
        attempt = 0
        while True:
            backoff = self._backoff(attempt)
            request = self._build(self._http, prepared, token)
            try:
                response = await self._http.send(request)
            except httpx.TransportError as failure:
                # No answer: sent again only if the server may receive it twice.
                if prepared.safe and attempt < prepared.max_retries:
                    await self._sleep(backoff)
                    attempt += 1
                    continue
                raise InfinovaeConnectionError(
                    prepared.operation, isinstance(failure, httpx.TimeoutException), failure
                ) from failure

            rate = self._observe(prepared, response, attempt)
            if response.is_success:
                try:
                    return self._read(response)
                except ValueError as broken:
                    # The body is not what it says.
                    if prepared.safe and attempt < prepared.max_retries:
                        await self._sleep(backoff)
                        attempt += 1
                        continue
                    raise InfinovaeConnectionError(
                        prepared.operation, False, broken, " (the answer is not valid JSON)"
                    ) from broken

            error = self._error(prepared.operation, response, rate)
            wait = self._wait_before_retry(prepared, response.status_code, error, attempt, backoff)
            if wait is None:
                raise error
            await self._sleep(wait)
            attempt += 1

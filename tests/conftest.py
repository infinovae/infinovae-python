"""The mock HTTP layer (respx) and the clients the tests use."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from typing import Any
from urllib.parse import parse_qs

import httpx
import pytest
import respx

from infinovae import AsyncInfinovae, Infinovae

BASE = "https://erp.example.com"


class Mock:
    """Answers given in order; the last one again for any further call.
    An exception given is raised instead of answering."""

    def __init__(self, router: respx.MockRouter) -> None:
        self.router = router
        self.replies: list[httpx.Response | Exception] = [httpx.Response(200, json={"data": []})]
        self.waits: list[float] = []
        router.route().mock(side_effect=self._answer)

    def reply(self, *replies: httpx.Response | Exception) -> None:
        self.replies = list(replies)

    def _answer(self, request: httpx.Request) -> httpx.Response:
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, Exception):
            raise reply
        return reply

    @property
    def requests(self) -> list[httpx.Request]:
        return [call.request for call in self.router.calls]

    @property
    def last(self) -> httpx.Request:
        return self.router.calls.last.request

    def reset(self) -> None:
        self.router.calls.clear()
        self.waits.clear()

    def client(self, **options: Any) -> Infinovae:
        """A client recording its waits instead of sleeping."""
        options.setdefault("base_url", f"{BASE}/")
        options.setdefault("token", "inv_secret")
        return Infinovae(sleep=self.waits.append, **options)

    def async_client(self, **options: Any) -> AsyncInfinovae:
        """An asynchronous client recording its waits instead of sleeping."""
        options.setdefault("base_url", f"{BASE}/")
        options.setdefault("token", "inv_secret")

        async def sleep(seconds: float) -> None:
            self.waits.append(seconds)

        return AsyncInfinovae(sleep=sleep, **options)


@pytest.fixture
def mock() -> Iterator[Mock]:
    with respx.mock(assert_all_called=False) as router:
        yield Mock(router)


def json_answer(body: Any, status: int = 200, headers: dict[str, str] | None = None) -> httpx.Response:
    return httpx.Response(
        status,
        headers={"content-type": "application/json; charset=utf-8", **(headers or {})},
        content=json.dumps(body).encode(),
    )


def problem(
    status: int, code: str, extra: dict[str, Any] | None = None, headers: dict[str, str] | None = None
) -> httpx.Response:
    return httpx.Response(
        status,
        headers={"content-type": "application/problem+json; charset=utf-8", **(headers or {})},
        content=json.dumps(
            {"type": "about:blank", "title": code, "status": status, "code": code, **(extra or {})}
        ).encode(),
    )


def query_of(request: httpx.Request) -> dict[str, str]:
    return {name: values[-1] for name, values in parse_qs(request.url.query.decode()).items()}


def page(n: int, items: int, total: int, limit: int = 2, at_least: bool = False) -> httpx.Response:
    data = [{"id": f"i{(n - 1) * limit + i + 1}"} for i in range(items)]
    meta: dict[str, Any] = {"total": total, "page": n, "limit": limit}
    if at_least:
        meta["atLeast"] = True
    return json_answer({"data": data, "meta": meta})


Factory = Callable[..., Any]

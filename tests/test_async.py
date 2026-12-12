"""The asynchronous client: the same behaviour as the synchronous one, awaited."""

from __future__ import annotations

import io
import json
import re
import socket
import time

import httpx
import pytest

from infinovae import (
    AsyncInfinovae,
    AsyncPager,
    File,
    InfinovaeConnectionError,
    NotFoundError,
    RateLimit,
    RateLimitError,
    ServerError,
    ValidationError,
)

from .conftest import Mock, json_answer, page, problem, query_of

INVOICE = {"id": "inv1", "ref": "FA2612-0001", "version": 3}


async def test_sends_the_token_the_query_and_the_body(mock: Mock) -> None:
    mock.reply(json_answer({"data": INVOICE}))
    async with mock.async_client() as client:
        await client.invoice.list({"status": "validated", "late": True})
        assert str(mock.last.url) == "https://erp.example.com/api/v1/invoices?status=validated&late=true"
        assert mock.last.headers["authorization"] == "Bearer inv_secret"
        answer = await client.invoice.validate("a/b", {"version": 3})
    assert answer["data"]["ref"] == "FA2612-0001"
    assert mock.last.url.raw_path == b"/api/v1/invoices/a%2Fb/validate"
    assert json.loads(mock.last.content) == {"version": 3}
    assert re.match(r"^[0-9a-f-]{36}$", mock.last.headers["idempotency-key"])


async def test_asks_a_token_function_sync_or_async(mock: Mock) -> None:
    async def token() -> str:
        return "inv_async"

    await mock.async_client(token=token).health.get()
    assert mock.last.headers["authorization"] == "Bearer inv_async"
    await mock.async_client(token=lambda: "inv_sync").health.get()
    assert mock.last.headers["authorization"] == "Bearer inv_sync"


async def test_waits_on_a_429_and_keeps_the_key_on_a_503(mock: Mock) -> None:
    mock.reply(
        problem(429, "api.rate_limited", headers={"retry-after": "2"}),
        problem(503, "server.unavailable"),
        json_answer({"data": INVOICE}, headers={"x-ratelimit-limit": "60", "x-ratelimit-remaining": "58"}),
    )
    client = mock.async_client()
    await client.invoice.validate("inv1", {"version": 3})
    first, second, third = mock.requests
    assert first.headers["idempotency-key"] == second.headers["idempotency-key"] == third.headers["idempotency-key"]
    assert mock.waits[0] == 2.0
    assert 0.75 <= mock.waits[1] <= 1.25
    assert client.rate_limit == RateLimit(60, 58, 0)


async def test_does_not_retry_a_503_on_a_patch_nor_wait_past_the_ceiling(mock: Mock) -> None:
    mock.reply(problem(503, "server.unavailable"))
    with pytest.raises(ServerError):
        await mock.async_client().agenda.update("e1", {"version": 1})
    assert len(mock.requests) == 1

    mock.reset()
    mock.reply(problem(429, "api.rate_limited", headers={"retry-after": "120"}))
    with pytest.raises(RateLimitError) as caught:
        await mock.async_client(max_retry_after_seconds=60).health.get()
    assert caught.value.retry_after == 120
    assert mock.waits == []


async def test_retries_a_network_failure_then_gives_up(mock: Mock) -> None:
    mock.reply(httpx.ConnectError("refused"), json_answer({"data": []}))
    assert dict(await mock.async_client().health.get()) == {"data": []}

    mock.reply(httpx.ReadTimeout("slow"))
    with pytest.raises(InfinovaeConnectionError) as caught:
        await mock.async_client(max_retries=1).health.get()
    assert caught.value.timed_out


async def test_raises_typed_errors(mock: Mock) -> None:
    mock.reply(problem(404, "invoice.not_found"))
    with pytest.raises(NotFoundError):
        await mock.async_client().invoice.get("x")
    mock.reply(problem(400, "request.validation_failed", {"errors": [{"path": "/a", "code": "c", "message": "m"}]}))
    with pytest.raises(ValidationError) as caught:
        await mock.async_client().invoice.validate("x", {"version": 1})
    assert caught.value.errors[0].code == "c"


async def test_walks_pages(mock: Mock) -> None:
    mock.reply(page(1, 2, 3), page(2, 1, 3))
    pager = mock.async_client().invoice.list_all({"status": "draft"})
    assert isinstance(pager, AsyncPager)
    assert mock.requests == []
    ids = [item["id"] async for item in pager]
    assert ids == ["i1", "i2", "i3"]
    assert [query_of(r)["page"] for r in mock.requests] == ["1", "2"]
    mock.reply(page(1, 1, 1))
    assert len(await pager.to_list()) == 1


async def test_refuses_to_page_a_list_marked_x_list_false(mock: Mock) -> None:
    client = mock.async_client()
    with pytest.raises(ValueError, match="not a paged list"):
        client._pages("thirdparty.customers.export.get", "GET", "/customers/export", {}, None, {}, 24)


async def test_sends_and_answers_files(mock: Mock) -> None:
    mock.reply(json_answer({"data": {"id": "a1"}}, 201))
    client = mock.async_client()
    await client.invoice.attachments.create("inv1", {"file": io.BytesIO(b"%PDF")}, query={"role": "file"})
    assert b"\r\n\r\n%PDF\r\n" in mock.last.content
    mock.reply(httpx.Response(200, headers={"content-type": "application/pdf"}, content=b"%PDF"))
    file = await client.quote.pdf.get("q1")
    assert isinstance(file, File)
    assert file.content == b"%PDF"


async def test_calls_an_operation_that_is_also_a_namespace_and_raw_requests(mock: Mock) -> None:
    client = mock.async_client()
    await client.invoice.deposits("inv1", {"version": 1})
    assert mock.last.url.path == "/api/v1/invoices/inv1/deposits"
    await client.realestate.results._2044.get({"year": 2026, "owner": "o1"})
    assert mock.last.url.path == "/api/v1/realestate/results/2044"
    mock.reply(httpx.Response(204))
    assert await client.request("DELETE", "/alerts/destinations/d1") is None
    assert client.invoice is client.invoice


async def test_the_http_client_it_builds_times_out() -> None:
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen()
    host, port = server.getsockname()
    started = time.monotonic()
    try:
        async with AsyncInfinovae(f"http://{host}:{port}", timeout=0.3, max_retries=0) as client:
            with pytest.raises(InfinovaeConnectionError) as caught:
                await client.health.get()
            assert caught.value.timed_out
    finally:
        server.close()
    assert time.monotonic() - started < 5


async def test_leaves_a_given_http_client_open(mock: Mock) -> None:
    given = httpx.AsyncClient()
    async with mock.async_client(http_client=given) as client:
        await client.health.get()
    assert not given.is_closed
    await given.aclose()

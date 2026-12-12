"""The synchronous client: requests, idempotency, retries, errors, pages, files."""

from __future__ import annotations

import io
import json
import re
import socket
import time
from email.utils import formatdate
from pathlib import Path
from typing import Any

import httpx
import pytest

from infinovae import (
    AuthenticationError,
    ConflictError,
    File,
    Infinovae,
    InfinovaeConnectionError,
    InfinovaeError,
    NotFoundError,
    PermissionDeniedError,
    RateLimit,
    RateLimitError,
    ResponseInfo,
    ServerError,
    Upload,
    ValidationError,
    __version__,
    retry_after_seconds,
)

from .conftest import Mock, json_answer, page, problem, query_of

INVOICE = {"id": "inv1", "ref": "FA2612-0001", "version": 3}
UUID4 = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")


# --- requests ---------------------------------------------------------------


def test_sends_the_token_adds_api_v1_and_serialises_the_query(mock: Mock) -> None:
    mock.reply(json_answer({"data": [], "meta": {"total": 0, "page": 1, "limit": 50}}))
    answer: Any = mock.client().invoice.list({"status": "validated", "late": True, "page": 2})
    assert answer == {"data": [], "meta": {"total": 0, "page": 1, "limit": 50}}
    request = mock.last
    assert str(request.url) == "https://erp.example.com/api/v1/invoices?status=validated&late=true&page=2"
    assert request.method == "GET"
    assert request.headers["authorization"] == "Bearer inv_secret"
    assert "idempotency-key" not in request.headers
    assert request.headers["user-agent"] == f"infinovae-python/{__version__}"


def test_keeps_a_base_url_that_already_ends_with_api_v1(mock: Mock) -> None:
    assert mock.client(base_url="https://erp.example.com/api/v1/").base_url == "https://erp.example.com/api/v1"
    assert mock.client(base_url="https://erp.example.com").base_url == "https://erp.example.com/api/v1"
    with pytest.raises(ValueError, match="base_url is required"):
        mock.client(base_url=" ")


def test_puts_path_parameters_in_the_path_encoded_and_the_body_as_json(mock: Mock) -> None:
    mock.reply(json_answer({"data": INVOICE}))
    answer = mock.client().invoice.validate("a/b c", {"version": 3})
    assert answer["data"]["ref"] == "FA2612-0001"
    request = mock.last
    assert str(request.url) == "https://erp.example.com/api/v1/invoices/a%2Fb%20c/validate"
    assert request.method == "POST"
    assert request.headers["content-type"] == "application/json"
    assert json.loads(request.content) == {"version": 3}


def test_sends_an_empty_body_as_an_object_and_dates_in_iso_8601(mock: Mock) -> None:
    from datetime import datetime, timedelta, timezone

    client = mock.client()
    client.request("POST", "/things", json={})
    assert mock.last.content == b"{}"
    paris = timezone(timedelta(hours=1))
    client.request(
        "POST",
        "/things",
        json={"at": datetime(2026, 12, 12, 11, 0, tzinfo=paris)},
        query={"from": datetime(2026, 12, 1, tzinfo=timezone.utc), "tags": ["a", "b"], "filter": {"x": 1}},
    )
    assert mock.last.content == b'{"at":"2026-12-12T10:00:00.000Z"}'
    assert mock.last.url.query.decode() == "from=2026-12-01T00%3A00%3A00.000Z&tags=a&tags=b&filter=%7B%22x%22%3A1%7D"


def test_refuses_a_decimal_in_a_json_body(mock: Mock) -> None:
    from decimal import Decimal

    with pytest.raises(TypeError, match="minor units"):
        mock.client().request("POST", "/things", json={"amount": Decimal("1.5")})


def test_refuses_a_missing_path_parameter(mock: Mock) -> None:
    with pytest.raises(ValueError, match='path parameter "id" is missing'):
        mock.client().invoice.validate("", {"version": 1})


def test_refuses_an_unknown_option(mock: Mock) -> None:
    with pytest.raises(TypeError, match='unknown option "timeout_ms"'):
        mock.client().health.get(timeout_ms=5)  # type: ignore[call-arg]


def test_takes_the_query_of_an_operation_with_a_body_as_a_keyword(mock: Mock) -> None:
    mock.reply(json_answer({"data": {}}, 201))
    mock.client().invoice.attachments.create(
        "inv1", {"file": Upload.from_bytes(b"x", "x.txt")}, query={"role": "image"}
    )
    assert str(mock.last.url) == "https://erp.example.com/api/v1/invoices/inv1/attachments?role=image"


def test_asks_a_token_function_on_each_call(mock: Mock) -> None:
    count = iter(range(1, 10))
    client = mock.client(token=lambda: f"inv_{next(count)}")
    client.health.get()
    client.health.get()
    assert [r.headers["authorization"] for r in mock.requests] == ["Bearer inv_1", "Bearer inv_2"]


def test_sends_no_authorization_without_a_token(mock: Mock) -> None:
    mock.client(token=None).health.get()
    assert "authorization" not in mock.last.headers


def test_answers_none_on_204(mock: Mock) -> None:
    mock.reply(httpx.Response(204))
    client = mock.client()
    client.alerts.destinations.delete("d1")  # typed as returning None
    assert client.request("DELETE", "/alerts/destinations/d1") is None


def test_makes_raw_requests(mock: Mock) -> None:
    mock.reply(json_answer({"ok": True}))
    answer = mock.client().request("post", "custom/thing", json={"a": 1}, query={"x": [1, 2], "skipped": None})
    assert answer == {"ok": True}
    assert str(mock.last.url) == "https://erp.example.com/api/v1/custom/thing?x=1&x=2"
    assert UUID4.match(mock.last.headers["idempotency-key"])


def test_sends_the_clients_and_the_calls_headers(mock: Mock) -> None:
    mock.client(headers={"X-App": "shop"}).health.get(headers={"X-Trace": "t1"})
    assert mock.last.headers["x-app"] == "shop"
    assert mock.last.headers["x-trace"] == "t1"


def test_reports_every_answer(mock: Mock) -> None:
    mock.reply(problem(503, "server.unavailable", headers={"retry-after": "0"}), json_answer({"data": []}))
    seen: list[ResponseInfo] = []
    mock.client(on_response=seen.append).health.get()
    assert [(i.operation, i.status, i.attempt) for i in seen] == [("health.get", 503, 0), ("health.get", 200, 1)]


def test_is_a_context_manager_that_leaves_a_given_http_client_open(mock: Mock) -> None:
    with mock.client() as client:
        client.health.get()
    assert client._http.is_closed
    given = httpx.Client()
    with mock.client(http_client=given) as client:
        client.health.get()
    assert not given.is_closed
    given.close()


# --- idempotency ------------------------------------------------------------


def test_gives_a_post_a_key_of_its_own_kept_across_retries(mock: Mock) -> None:
    mock.reply(problem(503, "server.unavailable", headers={"retry-after": "0"}), json_answer({"data": INVOICE}))
    mock.client().invoice.validate("inv1", {"version": 3})
    first, second = mock.requests
    key = first.headers["idempotency-key"]
    assert re.match(r"^[A-Za-z0-9_-]{8,100}$", key)
    assert UUID4.match(key)
    assert second.headers["idempotency-key"] == key


def test_sends_the_key_given_or_none_when_told_so(mock: Mock) -> None:
    mock.reply(json_answer({"data": INVOICE}))
    client = mock.client()
    client.invoice.validate("inv1", {"version": 3}, idempotency_key="my-key-123")
    client.invoice.validate("inv1", {"version": 3}, idempotency_key=False)
    client.invoice.validate("inv1", {"version": 3}, headers={"idempotency-key": "from-header-1"})
    first, second, third = mock.requests
    assert first.headers["idempotency-key"] == "my-key-123"
    assert "idempotency-key" not in second.headers
    assert third.headers["idempotency-key"] == "from-header-1"


def test_adds_none_to_a_put_or_a_patch_unless_given(mock: Mock) -> None:
    client = mock.client()
    client.invoice.categories.update("inv1", {"categories": []})
    client.agenda.update("e1", {"version": 1})
    client.agenda.update("e1", {"version": 1}, idempotency_key="patch-key-1")
    put, patch, keyed = mock.requests
    assert put.method == "PUT"
    assert "idempotency-key" not in put.headers
    assert patch.method == "PATCH"
    assert "idempotency-key" not in patch.headers
    assert keyed.headers["idempotency-key"] == "patch-key-1"


# --- retries ----------------------------------------------------------------


def test_waits_as_long_as_retry_after_says_on_a_429(mock: Mock) -> None:
    mock.reply(
        problem(
            429,
            "api.rate_limited",
            {"detail": "60"},
            {"retry-after": "2", "x-ratelimit-limit": "60", "x-ratelimit-remaining": "0", "x-ratelimit-reset": "2"},
        ),
        json_answer(
            {"data": []}, headers={"x-ratelimit-limit": "60", "x-ratelimit-remaining": "59", "x-ratelimit-reset": "60"}
        ),
    )
    client = mock.client()
    client.health.get()
    assert len(mock.requests) == 2
    assert mock.waits == [2.0]
    assert client.rate_limit == RateLimit(60, 59, 60)


def test_retries_a_429_even_on_a_patch(mock: Mock) -> None:
    # It was refused before anything ran.
    mock.reply(problem(429, "api.rate_limited", headers={"retry-after": "0"}), json_answer({"data": {}}))
    mock.client().agenda.update("e1", {"version": 1})
    assert len(mock.requests) == 2


def test_retries_a_503_on_a_get_with_backoff_not_on_a_patch_without_a_key(mock: Mock) -> None:
    mock.reply(problem(503, "server.unavailable"), json_answer({"data": []}))
    mock.client().health.get()
    assert len(mock.requests) == 2
    assert len(mock.waits) == 1
    assert 0.375 <= mock.waits[0] <= 0.625

    mock.reset()
    mock.reply(problem(503, "server.unavailable"))
    with pytest.raises(ServerError) as caught:
        mock.client().agenda.update("e1", {"version": 1})
    assert caught.value.status == 503
    assert len(mock.requests) == 1


def test_doubles_the_backoff(mock: Mock) -> None:
    mock.reply(problem(503, "server.unavailable"))
    with pytest.raises(ServerError):
        mock.client(max_retries=3).health.get()
    assert len(mock.requests) == 4
    for wait, base in zip(mock.waits, [0.5, 1.0, 2.0], strict=True):
        assert base * 0.75 <= wait <= base * 1.25


def test_retries_a_network_failure_when_the_request_may_be_sent_twice(mock: Mock) -> None:
    mock.reply(httpx.ConnectError("connection refused"), json_answer({"data": INVOICE}))
    mock.client().invoice.validate("inv1", {"version": 3}, max_retries=1)
    assert len(mock.requests) == 2

    mock.reset()
    mock.reply(httpx.ConnectError("connection refused"))
    with pytest.raises(InfinovaeConnectionError) as caught:
        mock.client().invoice.validate("inv1", {"version": 3}, idempotency_key=False)
    assert not caught.value.timed_out
    assert caught.value.operation == "invoice.validate"
    assert isinstance(caught.value.__cause__, httpx.ConnectError)
    assert len(mock.requests) == 1


def test_gives_up_after_max_retries_and_raises_the_last_refusal(mock: Mock) -> None:
    mock.reply(problem(429, "api.rate_limited", {"detail": "60"}, {"retry-after": "0"}))
    with pytest.raises(RateLimitError) as caught:
        mock.client(max_retries=2).health.get()
    assert caught.value.is_rate_limited()
    assert caught.value.retry_after == 0
    assert caught.value.detail == "60"
    assert len(mock.requests) == 3


def test_does_not_wait_longer_than_max_retry_after_seconds(mock: Mock) -> None:
    mock.reply(problem(429, "api.rate_limited", headers={"retry-after": "3600"}))
    with pytest.raises(RateLimitError) as caught:
        mock.client().health.get()
    assert caught.value.retry_after == 3600
    assert len(mock.requests) == 1
    assert mock.waits == []


def test_tells_a_timeout_then_retries_a_get(mock: Mock) -> None:
    mock.reply(httpx.ReadTimeout("timed out"), json_answer({"data": []}))
    assert dict(mock.client().health.get()) == {"data": []}
    assert len(mock.requests) == 2

    mock.reset()
    mock.reply(httpx.ConnectTimeout("timed out"))
    with pytest.raises(InfinovaeConnectionError, match="timed out") as caught:
        mock.client(max_retries=0).health.get()
    assert caught.value.timed_out


def test_reads_retry_after_as_seconds_or_as_a_date() -> None:
    assert retry_after_seconds("5") == 5
    assert retry_after_seconds("1.5") == 2
    assert retry_after_seconds(formatdate(10, usegmt=True), now=0) == 10
    assert retry_after_seconds("soon") is None
    assert retry_after_seconds("") is None
    assert retry_after_seconds(None) is None


def test_retries_an_answer_that_is_not_the_json_it_says(mock: Mock) -> None:
    broken = httpx.Response(200, headers={"content-type": "application/json"}, content=b'{"data": [')
    mock.reply(broken, json_answer({"data": []}))
    assert dict(mock.client().health.get()) == {"data": []}

    mock.reply(broken)
    with pytest.raises(InfinovaeConnectionError, match="not valid JSON"):
        mock.client(max_retries=0).health.get()


# --- errors -----------------------------------------------------------------


def test_parses_a_problem_document_with_field_errors(mock: Mock) -> None:
    mock.reply(
        problem(
            400,
            "request.validation_failed",
            {"errors": [{"path": "/version", "code": "required", "message": "must have required property version"}]},
            {"x-request-id": "req-1"},
        )
    )
    with pytest.raises(ValidationError) as caught:
        mock.client().invoice.validate("inv1", {"version": 3})
    error = caught.value
    assert error.status == 400
    assert error.code == "request.validation_failed"
    assert error.is_validation()
    assert error.errors[0].path == "/version"
    assert error.request_id == "req-1"
    assert error.operation == "invoice.validate"
    assert "400 request.validation_failed" in str(error)
    assert isinstance(error.body, dict)


@pytest.mark.parametrize(
    ("status", "code", "helper", "kind"),
    [
        (404, "invoice.not_found", "is_not_found", NotFoundError),
        (409, "conflict.stale_version", "is_conflict", ConflictError),
        (403, "auth.forbidden", "is_forbidden", PermissionDeniedError),
        (401, "api.token_expired", "is_unauthorized", AuthenticationError),
    ],
)
def test_tells_not_found_conflict_forbidden_and_unauthorized_apart(
    mock: Mock, status: int, code: str, helper: str, kind: type[InfinovaeError]
) -> None:
    mock.reply(problem(status, code, {"detail": "invoice:read"}))
    with pytest.raises(InfinovaeError) as caught:
        mock.client().invoice.get("x")
    error = caught.value
    assert isinstance(error, kind)
    assert error.code == code
    assert getattr(error, helper)()
    assert not error.is_validation()
    assert error.detail == "invoice:read"


def test_copes_with_a_refusal_that_is_not_a_problem_document(mock: Mock) -> None:
    mock.reply(httpx.Response(502, headers={"content-type": "text/html"}, content=b"<html>Bad gateway</html>"))
    with pytest.raises(ServerError) as caught:
        mock.client(max_retries=0).health.get()
    assert caught.value.status == 502
    assert caught.value.code == "http.502"
    assert caught.value.body == "<html>Bad gateway</html>"


# --- pagination -------------------------------------------------------------


def test_walks_every_page_and_stops_at_the_total(mock: Mock) -> None:
    mock.reply(page(1, 2, 5), page(2, 2, 5), page(3, 1, 5))
    ids = [item["id"] for item in mock.client().invoice.list_all({"status": "validated", "limit": 2})]
    assert ids == ["i1", "i2", "i3", "i4", "i5"]
    assert [query_of(r)["page"] for r in mock.requests] == ["1", "2", "3"]
    assert query_of(mock.requests[2])["status"] == "validated"


def test_starts_at_the_page_given(mock: Mock) -> None:
    mock.reply(page(3, 1, 5))
    assert len(mock.client().invoice.list_all({"page": 3}).to_list()) == 1
    assert query_of(mock.last)["page"] == "3"


def test_does_not_ask_past_an_exact_total(mock: Mock) -> None:
    mock.reply(page(1, 2, 4), page(2, 2, 4))
    assert len(mock.client().invoice.list_all().to_list()) == 4
    assert len(mock.requests) == 2


def test_goes_on_while_the_total_is_only_a_lower_bound(mock: Mock) -> None:
    mock.reply(page(1, 2, 2, 2, True), page(2, 2, 2, 2, True), page(3, 0, 2, 2, True))
    assert len(mock.client().invoice.list_all().to_list()) == 4
    assert len(mock.requests) == 3


def test_fetches_nothing_until_iterated_and_starts_again_each_time(mock: Mock) -> None:
    mock.reply(page(1, 1, 1))
    pager = mock.client().thirdparty.customers.list_all({"search": "sarl"})
    assert mock.requests == []
    assert len(pager.to_list()) == 1
    assert len(list(pager)) == 1
    assert len(mock.requests) == 2


def test_refuses_to_page_a_list_marked_x_list_false(mock: Mock) -> None:
    client = mock.client()
    for operation, path, flags in (
        ("thirdparty.customers.export.get", "/customers/export", 24),
        ("health.get", "/health", 0),
    ):
        with pytest.raises(ValueError, match="not a paged list"):
            client._pages(operation, "GET", path, {}, None, {}, flags)
    assert not hasattr(client.thirdparty.customers.export, "get_all")


# --- files ------------------------------------------------------------------


def test_sends_an_upload_as_multipart_with_file_names(mock: Mock, tmp_path: Path) -> None:
    mock.reply(json_answer({"data": {"id": "a1"}}, 201))
    client = mock.client()
    scan = tmp_path / "scan-1.pdf"
    scan.write_bytes(b"%PDF-1.7")
    client.invoice.attachments.create("inv1", {"file": Upload.from_path(scan, "scan.pdf")})
    client.invoice.attachments.create("inv1", {"file": Upload.from_bytes(b"hello", "hello.txt", "text/plain")})
    client.invoice.attachments.create("inv1", {"file": scan})
    client.invoice.attachments.create("inv1", {"file": io.BytesIO(b"from a file object")})
    client.invoice.attachments.create("inv1", {"file": b"raw bytes"})
    with scan.open("rb") as opened:
        client.invoice.attachments.create("inv1", {"file": opened})
    parts = []
    for request in mock.requests:
        assert re.match(r"^multipart/form-data; boundary=infinovae-[0-9a-f]{24}$", request.headers["content-type"])
        parts.append(request.content)
    assert b'name="file"; filename="scan.pdf"\r\nContent-Type: application/pdf\r\n\r\n%PDF-1.7\r\n' in parts[0]
    assert b'filename="hello.txt"\r\nContent-Type: text/plain\r\n\r\nhello\r\n' in parts[1]
    assert b'filename="scan-1.pdf"\r\nContent-Type: application/pdf\r\n\r\n%PDF-1.7\r\n' in parts[2]
    assert b'filename="file"\r\nContent-Type: application/octet-stream\r\n\r\nfrom a file object\r\n' in parts[3]
    assert b'filename="file"\r\nContent-Type: application/octet-stream\r\n\r\nraw bytes\r\n' in parts[4]
    assert b'filename="scan-1.pdf"\r\nContent-Type: application/pdf\r\n\r\n%PDF-1.7\r\n' in parts[5]
    assert parts[0].endswith(b"--\r\n")


def test_sends_the_same_upload_again_on_a_retry(mock: Mock) -> None:
    mock.reply(
        problem(503, "server.unavailable", headers={"retry-after": "0"}), json_answer({"data": {"id": "a1"}}, 201)
    )
    mock.client().invoice.attachments.create("inv1", {"file": io.BytesIO(b"%PDF")})
    first, second = mock.requests
    assert first.content == second.content
    assert b"%PDF" in first.content
    assert first.headers["idempotency-key"] == second.headers["idempotency-key"]


def test_answers_a_file_with_its_name_type_and_content(mock: Mock, tmp_path: Path) -> None:
    mock.reply(
        httpx.Response(
            200,
            headers={
                "content-type": "application/pdf",
                "content-disposition": "attachment; filename=\"DEVIS.pdf\"; filename*=UTF-8''Devis%20%C3%A9t%C3%A9.pdf",
            },
            content=b"%PDF",
        )
    )
    file = mock.client().quote.pdf.get("q1")
    assert isinstance(file, File)
    assert file.filename == "Devis été.pdf"
    assert file.content_type == "application/pdf"
    assert file.size == 4
    assert file.content == b"%PDF"
    assert file.save_to(tmp_path / "x.pdf") == 4
    assert (tmp_path / "x.pdf").read_bytes() == b"%PDF"


def test_answers_a_csv_export_as_a_file_too(mock: Mock) -> None:
    mock.reply(
        httpx.Response(
            200,
            headers={
                "content-type": "text/csv; charset=utf-8",
                "content-disposition": "attachment; filename=export.csv",
            },
            content="a;b\né;2\n".encode(),
        )
    )
    file = mock.client().request("GET", "/customers/export")
    assert isinstance(file, File)
    assert file.filename == "export.csv"
    assert file.text() == "a;b\né;2\n"


# --- names --------------------------------------------------------------------


def test_calls_an_operation_that_is_also_a_namespace(mock: Mock) -> None:
    # `invoice.deposits` is an operation, and `invoice.deposits.*` operations too.
    client = mock.client()
    client.invoice.deposits("inv1", {"version": 1})
    assert mock.last.method == "POST"
    assert mock.last.url.path == "/api/v1/invoices/inv1/deposits"
    assert callable(client.invoice.deposits)


def test_names_a_segment_that_starts_with_a_digit_and_a_keyword(mock: Mock) -> None:
    client = mock.client()
    client.realestate.results._2044.get({"year": 2026, "owner": "o1"})
    assert mock.last.url.path == "/api/v1/realestate/results/2044"
    assert hasattr(client.agenda, "import_")


def test_builds_a_namespace_once_and_knows_no_other(mock: Mock) -> None:
    client = mock.client()
    assert client.invoice is client.invoice
    assert client.invoice.lines is client.invoice.lines
    assert "invoice" in dir(client)
    with pytest.raises(AttributeError, match="nothing"):
        client.nothing  # type: ignore[attr-defined]  # noqa: B018


# --- the HTTP client --------------------------------------------------------


def test_the_http_client_it_builds_times_out() -> None:
    # A server that accepts the connection and never answers.
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen()
    host, port = server.getsockname()
    client = Infinovae(f"http://{host}:{port}", timeout=0.3, max_retries=0)
    started = time.monotonic()
    try:
        with pytest.raises(InfinovaeConnectionError) as caught:
            client.health.get()
        assert caught.value.timed_out
    finally:
        client.close()
        server.close()
    assert time.monotonic() - started < 5


def test_a_call_takes_its_own_timeout() -> None:
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen()
    host, port = server.getsockname()
    client = Infinovae(f"http://{host}:{port}", timeout=30, max_retries=0)
    started = time.monotonic()
    try:
        with pytest.raises(InfinovaeConnectionError):
            client.health.get(timeout=0.3)
    finally:
        client.close()
        server.close()
    assert time.monotonic() - started < 5


def test_builds_an_httpx_client_with_its_timeout() -> None:
    client = Infinovae("https://erp.example.com", timeout=12.5)
    timeout: Any = client._http.timeout
    assert timeout.read == 12.5
    assert timeout.connect == 10.0
    client.close()

"""Against a running Infinovae, read-only: set INFINOVAE_URL and INFINOVAE_TOKEN
(a read-only token of a test installation). Skipped otherwise. Nothing is
created, changed or deleted."""

from __future__ import annotations

import os
import re
from collections.abc import Iterator

import pytest

from infinovae import AsyncInfinovae, Infinovae, NotFoundError

URL = os.environ.get("INFINOVAE_URL")
TOKEN = os.environ.get("INFINOVAE_TOKEN")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not URL or not TOKEN, reason="set INFINOVAE_URL and INFINOVAE_TOKEN (read-only) to run against an installation"
    ),
]


@pytest.fixture
def client() -> Iterator[Infinovae]:
    assert URL
    assert TOKEN
    with Infinovae(URL, TOKEN) as infinovae:
        yield infinovae


def test_answers_the_health_check(client: Infinovae) -> None:
    assert client.health.get()["status"] == "ok"


def test_lists_customers_and_tells_the_token_rate(client: Infinovae) -> None:
    page = client.thirdparty.customers.list({"limit": 5})
    assert len(page["data"]) <= 5
    assert page["meta"]["page"] == 1
    assert client.rate_limit is not None
    assert client.rate_limit.limit > 0


def test_pages_through_invoices(client: Infinovae) -> None:
    for seen, invoice in enumerate(client.invoice.list_all({"limit": 2}), start=1):
        assert invoice["id"]
        if seen >= 5:
            break


def test_refuses_an_unknown_record_with_a_problem_document(client: Infinovae) -> None:
    with pytest.raises(NotFoundError) as caught:
        client.invoice.get("000000000000000000000000")
    assert caught.value.is_not_found()
    assert re.search(r"not_found$", caught.value.code)


async def test_answers_asynchronously() -> None:
    assert URL
    assert TOKEN
    async with AsyncInfinovae(URL, TOKEN) as infinovae:
        page = await infinovae.thirdparty.customers.list({"limit": 1})
    assert page["meta"]["page"] == 1

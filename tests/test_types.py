"""Type-level checks of the facade: what mypy, pyright and the IDEs see.

Checked by mypy (``mypy`` reads ``tests/``): ``assert_type`` fails when a
type is not the one expected, and each ``type: ignore[...]`` must silence a
real error (``warn_unused_ignores``). The functions are never called; the one
test below only imports the module.
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any, Literal

from typing_extensions import assert_type

from infinovae import AsyncInfinovae, AsyncPager, File, Infinovae, Pager, Upload
from infinovae._generated.agenda import AgendaImportColumnsApi
from infinovae._generated.invoice import InvoiceApi, InvoiceLinesApi
from infinovae.types import Customer, Invoice


def checks(client: Infinovae) -> None:
    assert_type(client.invoice, InvoiceApi)
    assert_type(client.invoice.lines, InvoiceLinesApi)

    page = client.invoice.list({"status": "validated", "page": 2})
    assert_type(page["meta"]["total"], int)
    assert_type(page["data"][0]["ref"], str)
    assert_type(page["data"][0], Invoice)

    validated = client.invoice.validate("id", {"version": 3})
    assert_type(validated["data"]["id"], str)
    assert_type(validated["data"]["status"], Literal["draft", "validated", "paid", "abandoned", "replaced"])

    client.invoice.validate("id", {})  # type: ignore[typeddict-item]
    client.invoice.list({"nope": True})  # type: ignore[arg-type]
    client.invoice.list(timeout_ms=5)  # type: ignore[call-arg]
    client.nothing  # type: ignore[attr-defined]  # noqa: B018

    customer = client.thirdparty.customers.get("c1")["data"]
    assert_type(customer, Customer)
    assert_type(customer["name"], str)

    trashed = client.invoice.attachments.delete("inv1", "a1")
    assert_type(trashed["data"]["trashed"], bool)
    assert_type(trashed["data"]["purgeAt"], str | None)

    customers = client.thirdparty.customers.list_all({"search": "sarl"})
    assert_type(customers, Pager[Customer])
    for one in customers:
        assert_type(one["name"], str)

    assert_type(client.quote.pdf.get("id"), File)
    assert_type(client.request("GET", "/anything"), Any)
    assert_type(client.alerts.destinations.delete("id"), None)

    client.invoice.attachments.create("id", {"file": Upload.from_bytes(b"x", "a.pdf")})
    client.invoice.attachments.create("id", {"file": b"x"})
    client.invoice.attachments.create("id", {"file": Path("scan.pdf")})
    client.invoice.attachments.create("id", {"file": io.BytesIO(b"x")}, query={"role": "image"})

    # A sub-resource, a segment starting with a digit, a keyword, a callable namespace.
    client.thirdparty.contacts.list({"search": "x"})
    client.twofactor.users._2fa.get("user")
    assert_type(client.agenda.import_.columns, AgendaImportColumnsApi)
    client.invoice.deposits("inv1", {"version": 1})


async def async_checks(client: AsyncInfinovae) -> None:
    validated = await client.invoice.validate("id", {"version": 3})
    assert_type(validated["data"]["ref"], str)
    assert_type(client.invoice.list_all(), AsyncPager[Invoice])
    async for invoice in client.invoice.list_all({"status": "draft"}):
        assert_type(invoice["ref"], str)
    assert_type(await client.quote.pdf.get("id"), File)
    client.invoice.validate("id", {"version": 3})  # type: ignore[unused-coroutine]


def test_is_checked_by_mypy() -> None:
    assert callable(checks)
    assert callable(async_checks)

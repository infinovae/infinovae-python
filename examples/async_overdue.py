"""With asyncio: lists the late invoices, then reads their customers concurrently.

INFINOVAE_URL=https://erp.example.com INFINOVAE_TOKEN=inv_… python examples/async_overdue.py
"""

from __future__ import annotations

import asyncio
import os

from infinovae import AsyncInfinovae, Money, Scale


async def main() -> None:
    async with AsyncInfinovae(os.environ["INFINOVAE_URL"], os.environ["INFINOVAE_TOKEN"]) as infinovae:
        late = [invoice async for invoice in infinovae.invoice.list_all({"status": "validated", "late": True})]
        print(f"{len(late)} late invoices")

        # A few calls at a time: the token has a rate (429s are waited for and retried).
        limit = asyncio.Semaphore(4)

        async def customer_name(customer_id: str) -> str:
            async with limit:
                return (await infinovae.thirdparty.customers.get(customer_id))["data"]["name"]

        ids = sorted({invoice["customer"] for invoice in late})
        names = dict(zip(ids, await asyncio.gather(*(customer_name(i) for i in ids)), strict=True))
        for invoice in late:
            remaining = Money.from_minor(invoice["remaining"], Scale.AMOUNT)
            print(f"{invoice['ref']}  {names[invoice['customer']]}: {remaining} {invoice['currency']} due")


if __name__ == "__main__":
    asyncio.run(main())

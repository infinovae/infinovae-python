"""Lists customers: one page, then every one.

INFINOVAE_URL=https://erp.example.com INFINOVAE_TOKEN=inv_… python examples/list_customers.py
"""

from __future__ import annotations

import os

from infinovae import Infinovae

with Infinovae(os.environ["INFINOVAE_URL"], os.environ["INFINOVAE_TOKEN"]) as infinovae:
    # One page: `data` and `meta` (total, page, limit).
    page = infinovae.thirdparty.customers.list({"limit": 20, "sort": "name"})
    print(f"{page['meta']['total']} customers; the first {len(page['data'])}:")
    for customer in page["data"]:
        print(f"- {customer['name']}")

    # Every customer, page after page, fetched as the loop goes.
    count = 0
    for customer in infinovae.thirdparty.customers.list_all({"search": "sarl"}):
        print(customer["name"])
        count += 1
    print(f'{count} matching "sarl"')

    rate = infinovae.rate_limit
    if rate:
        print(f"rate: {rate.remaining} of {rate.limit} calls left this minute")

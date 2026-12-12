"""Creates a customer, then a quote for it with one line, and validates it.

    INFINOVAE_URL=https://erp.example.com INFINOVAE_TOKEN=inv_… python examples/customer_quote.py

Writes to the installation: use a test one.
"""

from __future__ import annotations

import os
import sys

from infinovae import ConflictError, Infinovae, InfinovaeError, Money, Scale, to_minor

with Infinovae(os.environ["INFINOVAE_URL"], os.environ["INFINOVAE_TOKEN"]) as infinovae:
    try:
        # Every POST carries an Idempotency-Key of its own: retried after a lost
        # answer, it is not created twice.
        customer = infinovae.thirdparty.customers.create(
            {
                "name": "Atelier Dupont",
                "type": "company",
                "isCustomer": True,
                "emails": ["contact@atelier-dupont.example"],
            }
        )["data"]

        quote = infinovae.quote.create(
            {
                "customer": customer["id"],
                "lines": [
                    {
                        "kind": "item",
                        "label": "Website design",
                        # Quantities at scale 3, unit prices at scale 5: integers, never floats.
                        "quantity": to_minor("2", Scale.QUANTITY),
                        "unitPrice": to_minor("450.00", Scale.UNIT_PRICE),
                        "vatRate": "FR-2000",
                    }
                ],
            }
        )["data"]
        print(f"quote {quote['ref']} created")

        # Validation needs the version read, so a change made meanwhile is not overwritten.
        validated = infinovae.quote.validate(quote["id"], {"version": quote["version"]})["data"]
        print(f"quote {validated['ref']} is {validated['status']}")
        # Amounts at scale 2, in minor units: 108000 is 1,080.00.
        gross = Money.from_minor(validated["totals"]["gross"], Scale.AMOUNT)
        try:
            print("total incl. tax:", gross.format("fr-FR", validated["currency"]))
        except RuntimeError:  # Babel is not installed: pip install "infinovae[format]"
            print("total incl. tax:", gross, validated["currency"])
    except ConflictError as error:
        sys.exit(f"the record changed meanwhile, or is in the wrong state: {error.code}")
    except InfinovaeError as error:
        print(f"refused: {error.status} {error.code} {error.detail or ''}", file=sys.stderr)
        for field in error.errors:
            print(f"  {field.path}: {field.code}", file=sys.stderr)
        sys.exit(1)

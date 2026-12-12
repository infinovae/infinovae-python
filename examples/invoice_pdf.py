"""Creates an invoice, issues it (validation gives it its number) and saves its PDF.

    INFINOVAE_URL=https://erp.example.com INFINOVAE_TOKEN=inv_… CUSTOMER_ID=… python examples/invoice_pdf.py

Writes to the installation, and a validated invoice cannot be deleted: use a test one.
"""

from __future__ import annotations

import os
from pathlib import Path

from infinovae import Infinovae, Scale, to_minor

with Infinovae(os.environ["INFINOVAE_URL"], os.environ["INFINOVAE_TOKEN"]) as infinovae:
    draft = infinovae.invoice.create(
        {
            "customer": os.environ["CUSTOMER_ID"],
            "lines": [
                {
                    "kind": "item",
                    "label": "Maintenance, December",
                    "quantity": to_minor("1", Scale.QUANTITY),
                    "unitPrice": to_minor("120", Scale.UNIT_PRICE),
                    "vatRate": "FR-2000",
                }
            ],
        }
    )["data"]

    invoice = infinovae.invoice.validate(draft["id"], {"version": draft["version"]})["data"]
    print(f"invoice {invoice['ref']} issued")

    # A file: its name from Content-Disposition.
    pdf = infinovae.invoice.pdf.get(invoice["id"])
    # The name comes from the server: never use it as a path as it is.
    name = Path(pdf.filename or f"{invoice['ref']}.pdf").name
    written = pdf.save_to(Path(__file__).parent / name)
    print(f"saved {name} ({pdf.content_type}, {written} bytes)")

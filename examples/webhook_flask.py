"""Receives Infinovae's webhook deliveries with Flask.

INFINOVAE_WEBHOOK_SECRET=… flask --app examples/webhook_flask.py run --port 8080
"""

from __future__ import annotations

import os

from flask import Flask, request

from infinovae import WebhookVerificationError, verify_webhook

app = Flask(__name__)
SECRET = os.environ.get("INFINOVAE_WEBHOOK_SECRET", "")
processed: set[str] = set()  # in a database in real life, kept a few days


@app.post("/infinovae/webhook")
def webhook() -> tuple[str, int]:
    try:
        # get_data(): the raw body, byte for byte: the signature is on these exact bytes.
        event = verify_webhook(request.get_data(), request.headers, SECRET)
    except WebhookVerificationError as error:
        app.logger.warning("refused delivery: %s", error.code)
        return "", 401
    # The same delivery may come twice (a lost answer): process it once.
    if event.delivery not in processed:
        processed.add(event.delivery)
        # Answer fast: hand anything long to a queue (Celery, RQ…).
        app.logger.info("%s in entity %s: %s", event.event, event.payload["entity"], event.data)
    return "", 200

"""Receives Infinovae's webhook deliveries with FastAPI.

INFINOVAE_WEBHOOK_SECRET=… uvicorn examples.webhook_fastapi:app --port 8080
"""

from __future__ import annotations

import logging
import os

from fastapi import BackgroundTasks, FastAPI, Request, Response

from infinovae import WebhookEvent, WebhookVerificationError, verify_webhook

app = FastAPI()
SECRET = os.environ.get("INFINOVAE_WEBHOOK_SECRET", "")
processed: set[str] = set()  # in a database in real life, kept a few days
log = logging.getLogger("infinovae.webhook")


def handle(event: WebhookEvent) -> None:
    log.info("%s in entity %s: %s", event.event, event.payload["entity"], event.data)


@app.post("/infinovae/webhook")
async def webhook(request: Request, tasks: BackgroundTasks) -> Response:
    try:
        # await request.body(): the raw bytes, not the parsed JSON.
        event = verify_webhook(await request.body(), request.headers, SECRET)
    except WebhookVerificationError:
        return Response(status_code=401)
    if event.delivery not in processed:  # the same delivery may come twice
        processed.add(event.delivery)
        tasks.add_task(handle, event)  # after the answer: answer fast
    return Response(status_code=200)

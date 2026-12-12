"""Receives Infinovae's webhook deliveries with Python's own HTTP server.

    INFINOVAE_WEBHOOK_SECRET=… python examples/webhook_plain.py

For a test, or behind a reverse proxy doing TLS: in production, prefer a
real server (Flask, FastAPI…).
"""

from __future__ import annotations

import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from infinovae import WebhookVerificationError, verify_webhook

SECRET = os.environ.get("INFINOVAE_WEBHOOK_SECRET", "")
processed: set[str] = set()  # in a database in real life, kept a few days


class Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        if self.path != "/infinovae/webhook":
            self.send_response(404)
            self.end_headers()
            return
        # The raw body, byte for byte: the signature is on these exact bytes.
        raw = self.rfile.read(int(self.headers.get("content-length") or 0))
        try:
            event = verify_webhook(raw, self.headers, SECRET)
        except WebhookVerificationError:
            self.send_response(401)
            self.end_headers()
            return
        self.send_response(200)
        self.end_headers()
        # The same delivery may come twice (a lost answer): process it once.
        if event.delivery in processed:
            return
        processed.add(event.delivery)
        print(f"{event.event} in entity {event.payload['entity']}: {event.data}")


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 8080), Handler).serve_forever()

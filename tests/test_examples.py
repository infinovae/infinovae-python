"""The webhook receivers of examples/, given a signed delivery and a forged one."""

from __future__ import annotations

import importlib.util
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import ModuleType

import httpx
import pytest

from infinovae import sign_webhook

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
SECRET = "whsec_example"
BODY = b'{"id":"d1","event":"invoice.validated","entity":"e1","data":{"id":"inv1"},"record":null}'


def load(name: str, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.setenv("INFINOVAE_WEBHOOK_SECRET", SECRET)
    spec = importlib.util.spec_from_file_location(f"example_{name}", EXAMPLES / f"{name}.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def headers(signature: str | None = None) -> dict[str, str]:
    timestamp = str(int(time.time()))
    return {
        "content-type": "application/json",
        "x-infinovae-event": "invoice.validated",
        "x-infinovae-delivery": "d1",
        "x-infinovae-timestamp": timestamp,
        "x-infinovae-signature": signature or sign_webhook(SECRET, timestamp, BODY),
    }


FORGED = "v1=" + "0" * 64


def test_flask(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("flask")
    app = load("webhook_flask", monkeypatch).app
    client = app.test_client()
    assert client.post("/infinovae/webhook", data=BODY, headers=headers()).status_code == 200
    assert client.post("/infinovae/webhook", data=BODY, headers=headers(FORGED)).status_code == 401


def test_fastapi(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    module = load("webhook_fastapi", monkeypatch)
    with TestClient(module.app) as client:
        assert client.post("/infinovae/webhook", content=BODY, headers=headers()).status_code == 200
        assert client.post("/infinovae/webhook", content=BODY, headers=headers(FORGED)).status_code == 401
    assert module.processed == {"d1"}


def test_plain_http_server(monkeypatch: pytest.MonkeyPatch) -> None:
    module = load("webhook_plain", monkeypatch)
    server = ThreadingHTTPServer(("127.0.0.1", 0), module.Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}/infinovae/webhook"
        assert httpx.post(url, content=BODY, headers=headers()).status_code == 200
        assert httpx.post(url, content=BODY, headers=headers(FORGED)).status_code == 401
    finally:
        server.shutdown()
        server.server_close()
    assert module.processed == {"d1"}

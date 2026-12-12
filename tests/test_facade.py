"""The generated namespaces: every operation reachable, called under its route,
with its pager where it has one; and the generated code is what the
generator writes from the contract next door."""

from __future__ import annotations

import filecmp
import inspect
import json
import keyword
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest

import infinovae
from infinovae import AsyncInfinovae, AsyncPager, Infinovae, Pager, _client
from infinovae._generated import CONTRACT_VERSION
from infinovae._generated import _operations as operations
from infinovae._generated._facade import NAMESPACES

ROOT = Path(__file__).resolve().parent.parent


def contract_path() -> Path:
    """The contract next door, when there is one."""
    return Path(
        os.environ.get("INFINOVAE_CONTRACT") or ROOT.parent / "infinovae/packages/contracts/openapi.public.json"
    )


def snake(name: str) -> str:
    text = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", name)
    return re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", text).lower()


def py_name(segment: str) -> str:
    """An operationId segment as a Python name, as scripts/generate.py writes it."""
    name = snake(segment)
    if name[0].isdigit():
        name = f"_{name}"
    return f"{name}_" if keyword.iskeyword(name) else name


def reach(client: Any, operation: str) -> tuple[Any, str]:
    """The object holding an operation's method, and the method's name.
    An operation that is also a namespace is the namespace itself, called."""
    *segments, last = [py_name(s) for s in operation.split(".")]
    node = client
    for segment in segments:
        node = getattr(node, segment)
    child = getattr(node, last)
    if not inspect.ismethod(child):
        return child, "__call__"
    return node, last


def recorder() -> tuple[list[httpx.Request], httpx.MockTransport]:
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, headers={"content-type": "application/json"}, content=b'{"data": []}')

    return seen, httpx.MockTransport(answer)


def arguments(method: Any, path: str, operation: str, flags: int) -> tuple[list[Any], dict[str, Any], str]:
    """The arguments to call a generated method with, and the path expected."""
    names = re.findall(r"\{([^}]+)\}", path)
    expected = path
    args: list[Any] = []
    for i, name in enumerate(names):
        args.append(f"v{i}")
        expected = expected.replace("{" + name + "}", f"v{i}")
    kwargs: dict[str, Any] = {}
    parameters = list(inspect.signature(method).parameters.values())
    assert [p.kind for p in parameters[: len(names)]] == [inspect.Parameter.POSITIONAL_OR_KEYWORD] * len(names), (
        operation
    )
    rest = parameters[len(names) :]
    assert rest[-1].kind is inspect.Parameter.VAR_KEYWORD, operation
    for parameter in rest[:-1]:
        if parameter.name == "body":
            args.append({})
        elif parameter.name == "query":
            if parameter.kind is inspect.Parameter.KEYWORD_ONLY:
                kwargs["query"] = {}
            else:
                args.append({})
        else:
            pytest.fail(f"{operation}: unexpected parameter {parameter.name}")
    has_body = bool(flags & (operations.F_JSON | operations.F_MULTIPART))
    assert (rest[0].name == "body") == has_body, operation
    assert any(p.name == "query" for p in rest) == bool(flags & operations.F_QUERY), operation
    return args, kwargs, expected


def test_is_generated_from_the_contract_of_this_version() -> None:
    assert infinovae.__version__ == CONTRACT_VERSION
    assert re.match(r"^\d+\.\d+\.\d+$", CONTRACT_VERSION)
    assert infinovae.CONTRACT_VERSION == CONTRACT_VERSION


def test_has_the_same_flags_as_the_client() -> None:
    for flag in ("F_JSON", "F_MULTIPART", "F_PAGED", "F_NOT_A_LIST", "F_QUERY"):
        assert getattr(operations, flag) == getattr(_client, flag), flag


def test_reaches_and_calls_every_operation_under_its_route() -> None:
    assert len(operations.OPERATIONS) > 4000
    seen, transport = recorder()
    client = Infinovae("https://erp.example.com", http_client=httpx.Client(transport=transport))
    routes = set()
    for operation, (method, path, flags) in operations.OPERATIONS.items():
        routes.add(f"{method} {path}")
        node, name = reach(client, operation)
        bound = getattr(node, name)
        args, kwargs, expected = arguments(bound, path, operation, flags)
        bound(*args, **kwargs)
        request = seen[-1]
        assert request.method == method, operation
        assert request.url.raw_path.decode().split("?")[0] == f"/api/v1{expected}", operation
        assert ("idempotency-key" in request.headers) == (method == "POST"), operation
    assert len(seen) == len(operations.OPERATIONS)
    assert len(routes) == len(operations.OPERATIONS), "two operations share a route"


async def test_reaches_and_calls_every_operation_asynchronously() -> None:
    seen: list[httpx.Request] = []

    async def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, headers={"content-type": "application/json"}, content=b'{"data": []}')

    client = AsyncInfinovae(
        "https://erp.example.com", http_client=httpx.AsyncClient(transport=httpx.MockTransport(answer))
    )
    for operation, (method, path, flags) in operations.OPERATIONS.items():
        node, name = reach(client, operation)
        bound = getattr(node, name)
        assert inspect.iscoroutinefunction(bound), operation
        args, kwargs, expected = arguments(bound, path, operation, flags)
        await bound(*args, **kwargs)
        request = seen[-1]
        assert request.method == method, operation
        assert request.url.raw_path.decode().split("?")[0] == f"/api/v1{expected}", operation
        assert ("idempotency-key" in request.headers) == (method == "POST"), operation
    assert len(seen) == len(operations.OPERATIONS)


def test_puts_a_pager_beside_every_paged_list_and_none_beside_the_others() -> None:
    client = Infinovae("https://erp.example.com")
    aclient = AsyncInfinovae("https://erp.example.com")
    pagers = 0
    for operation, (_, _, flags) in operations.OPERATIONS.items():
        *segments, last = operation.split(".")
        parent: Any = client
        aparent: Any = aclient
        for segment in segments:
            parent = getattr(parent, py_name(segment))
            aparent = getattr(aparent, py_name(segment))
        base = snake(last)
        pager = f"_{base}_all" if base[0].isdigit() else f"{base}_all"
        if flags & operations.F_PAGED:
            assert not flags & operations.F_NOT_A_LIST, operation
            assert inspect.signature(getattr(parent, pager)).return_annotation.startswith("Pager["), operation
            assert inspect.signature(getattr(aparent, pager)).return_annotation.startswith("AsyncPager["), operation
            pagers += 1
        elif f"{'.'.join(segments)}.{last}All" not in operations.OPERATIONS:
            assert not hasattr(parent, pager), f"{operation}: {pager} beside a list that is not paged"
    assert pagers > 100
    assert isinstance(client.invoice.list_all(), Pager)
    assert isinstance(aclient.invoice.list_all(), AsyncPager)


def test_has_namespaces_that_do_not_shadow_the_clients() -> None:
    assert len(NAMESPACES) > 100
    for kind in (Infinovae, AsyncInfinovae):
        own = {name for name in dir(kind) if not name.startswith("__")} - set(NAMESPACES)
        assert not own & set(NAMESPACES), kind
        public = {name for name in own if not name.startswith("_")}
        generator = (ROOT / "scripts/generate.py").read_text()
        reserved = set(re.findall(r'^    "(\w+)",$', generator.split("RESERVED_TOP = {")[1].split("}")[0], re.M))
        assert public <= reserved, f"add {sorted(public - reserved)} to RESERVED_TOP in scripts/generate.py"


def test_takes_python_keywords_and_builtins_as_names() -> None:
    client = Infinovae("https://erp.example.com")
    words: dict[str, list[str]] = {}
    for operation in operations.OPERATIONS:
        for segment in operation.split("."):
            if (
                keyword.iskeyword(segment)
                or keyword.issoftkeyword(segment)
                or segment in ("list", "print", "set", "open", "next")
            ):
                words.setdefault(segment, []).append(operation)
    assert {"list", "import", "print"} <= set(words)
    for word, ids in words.items():
        name = py_name(word)
        assert name == (f"{word}_" if keyword.iskeyword(word) else word)
        node, _ = reach(client, ids[0])
        assert node is not None


def contract() -> dict[str, Any]:
    path = contract_path()
    if not path.is_file():
        pytest.skip(f"no contract at {path}")
    document: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return document


def test_matches_the_public_contract() -> None:
    document = contract()
    published = {
        operation["operationId"]: f"{method.upper()} {route}"
        for route, item in document["paths"].items()
        for method, operation in item.items()
        if isinstance(operation, dict) and "operationId" in operation
    }
    generated = {operation: f"{method} {path}" for operation, (method, path, _) in operations.OPERATIONS.items()}
    if document["info"]["version"] == CONTRACT_VERSION:
        assert dict(sorted(published.items())) == generated
    else:
        # A newer contract: nothing generated may have disappeared or moved.
        for operation, route in generated.items():
            assert published.get(operation) == route, operation


def test_is_the_generators_output_unchanged(tmp_path: Path) -> None:
    document = contract()
    if document["info"]["version"] != CONTRACT_VERSION:
        pytest.skip(f"the contract next door is {document['info']['version']}, the code {CONTRACT_VERSION}")
    out = tmp_path / "generated"
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts/generate.py"), str(contract_path()), str(out)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    committed = ROOT / "src/infinovae/_generated"
    names = sorted(p.name for p in committed.glob("*.py"))
    assert names == sorted(p.name for p in out.glob("*.py")), "files added or removed: run scripts/generate.py"
    _, mismatch, errors = filecmp.cmpfiles(committed, out, names, shallow=False)
    assert not mismatch and not errors, f"{mismatch or errors} differ: run scripts/generate.py, never edit by hand"

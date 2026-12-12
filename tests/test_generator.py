"""scripts/generate.py on small contracts: what it writes, and what it refuses."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent


def generate(
    tmp_path: Path, paths: dict[str, Any], schemas: dict[str, Any] | None = None, out: Path | None = None
) -> tuple[int, str]:
    contract = tmp_path / "contract.json"
    contract.write_text(
        json.dumps(
            {
                "openapi": "3.0.3",
                "info": {"title": "Test", "version": "9.8.7"},
                "paths": paths,
                "components": {"schemas": schemas or {}},
            }
        )
    )
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts/generate.py"), str(contract), str(out or tmp_path / "out")],
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode, result.stdout + result.stderr


def op(operation_id: str, tag: str = "thing") -> dict[str, Any]:
    return {"operationId": operation_id, "tags": [tag], "responses": {"204": {"description": "Done"}}}


def paged(operation_id: str) -> dict[str, Any]:
    operation = op(operation_id)
    operation["parameters"] = [{"in": "query", "name": "page", "schema": {"type": "integer"}}]
    operation["responses"] = {
        "200": {
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "properties": {
                            "data": {"type": "array", "items": {"type": "string"}},
                            "meta": {
                                "type": "object",
                                "properties": {
                                    "total": {"type": "integer"},
                                    "page": {"type": "integer"},
                                    "limit": {"type": "integer"},
                                },
                            },
                        },
                    }
                }
            }
        }
    }
    return operation


def test_writes_keywords_digits_and_callable_namespaces_as_valid_python(tmp_path: Path) -> None:
    body = {
        "required": True,
        "content": {
            "application/json": {
                "schema": {
                    "type": "object",
                    "required": ["from"],
                    "properties": {"from": {"type": "string"}, "list": {"type": "array", "items": {"type": "string"}}},
                }
            }
        },
    }
    status, output = generate(
        tmp_path,
        {
            "/things": {"get": paged("thing.list"), "post": op("thing.new")},
            "/things/print": {"post": op("thing.print")},
            "/things/class": {"post": {**op("thing.class"), "requestBody": body}},
            "/things/import": {"post": op("thing.import")},
            "/things/import/preview": {"post": op("thing.import.preview")},
            "/things/2044": {"get": op("thing.results.2044.get")},
            "/things/2fa": {"get": op("thing.2fa.get")},
            "/things/{self}/{attachmentId}": {"delete": op("thing.deleteAll")},
        },
    )
    assert status == 0, output
    assert "1 modules, 9 operations, 1 namespaces" in output
    out = tmp_path / "out"
    assert sorted(p.name for p in out.glob("*.py")) == [
        "__init__.py",
        "_facade.py",
        "_operations.py",
        "_schemas.py",
        "thing.py",
    ]
    for file in out.glob("*.py"):
        compile(file.read_text(encoding="utf-8"), str(file), "exec")
    thing = (out / "thing.py").read_text(encoding="utf-8")
    for method in ("list", "list_all", "new", "print", "class_", "delete_all"):
        assert f"    def {method}(self" in thing, method
        assert f"    async def {method}(self" in thing or method == "list_all", method
    assert "    def import_(self) -> ThingImportApi:" in thing
    assert "    def __call__(self, **options: Unpack[RequestOptions]) -> None:" in thing
    assert "    def _2044(self) -> ThingResults2044Api:" in thing
    assert "    def _2fa(self) -> Thing2faApi:" in thing
    assert "def delete_all(self, self_: PathParam, attachment_id: PathParam" in thing
    assert '{"self": self_, "attachmentId": attachment_id}' in thing
    # A key Python cannot take as a class attribute: the functional syntax.
    assert 'ThingClassBody = TypedDict(\n    "ThingClassBody",\n    {\n        "from": "str",' in thing


def test_refuses_a_duplicate_operation_id(tmp_path: Path) -> None:
    status, output = generate(tmp_path, {"/a": {"get": op("thing.get")}, "/b": {"get": op("thing.get")}})
    assert status == 1
    assert "duplicate operationId thing.get" in output


def test_refuses_a_namespace_that_would_shadow_the_client(tmp_path: Path) -> None:
    status, output = generate(tmp_path, {"/a": {"get": op("request.get", "request")}})
    assert status == 1
    assert '"request" cannot be a namespace of the client' in output


def test_refuses_two_names_that_become_the_same_in_snake_case(tmp_path: Path) -> None:
    status, output = generate(tmp_path, {"/a": {"get": op("thing.getAll")}, "/b": {"get": op("thing.getALL")}})
    assert status == 1
    assert 'both become "get_all"' in output


def test_refuses_a_pager_that_collides(tmp_path: Path) -> None:
    status, output = generate(tmp_path, {"/a": {"get": paged("thing.list")}, "/b": {"get": op("thing.listAll")}})
    assert status == 1
    assert 'its pager "list_all" collides' in output


def test_refuses_two_classes_of_the_same_name(tmp_path: Path) -> None:
    status, output = generate(
        tmp_path, {"/a": {"get": op("thing.lineItems.get")}, "/b": {"get": op("thing.line.items.get")}}
    )
    assert status == 1
    assert "two classes named ThingLineItemsApi" in output


@pytest.mark.parametrize(
    ("paths", "message"),
    [
        (
            {"/a": {"get": op("thing.get", "one")}, "/b": {"post": op("thing.create", "two")}},
            "spans modules one and two",
        ),
        ({"/a": {"get": op("thing")}}, "needs a verb"),
        ({"/a": {"get": op("thing.get-it")}}, "is not a name Python can take"),
        ({"/a": {"get": {"tags": ["thing"], "responses": {}}}}, "no operationId"),
        ({"/a": {"get": op("thing.get")}, "/b": {"get": op("thing._c")}}, "is not a name Python can take"),
    ],
)
def test_refuses_what_it_cannot_name(tmp_path: Path, paths: dict[str, Any], message: str) -> None:
    status, output = generate(tmp_path, paths)
    assert status == 1
    assert message in output


def test_refuses_a_schema_named_like_a_type(tmp_path: Path) -> None:
    operation = op("thing.get")
    operation["responses"] = {
        "200": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/list"}}}}
    }
    status, output = generate(tmp_path, {"/a": {"get": operation}}, {"list": {"type": "object"}})
    assert status == 1
    assert "would collide with a type" in output


def test_writes_cycles_between_schemas(tmp_path: Path) -> None:
    operation = op("thing.get")
    operation["responses"] = {
        "200": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/Node"}}}}
    }
    status, output = generate(
        tmp_path,
        {"/a": {"get": operation}},
        {
            "Node": {
                "type": "object",
                "properties": {"children": {"type": "array", "items": {"$ref": "#/components/schemas/Node"}}},
            }
        },
    )
    assert status == 0, output
    assert (
        "class Node(TypedDict, total=False):\n    children: list[Node]\n" in (tmp_path / "out/_schemas.py").read_text()
    )


def test_refuses_to_empty_a_directory_of_something_else(tmp_path: Path) -> None:
    out = tmp_path / "precious"
    out.mkdir()
    (out / "keep.txt").write_text("mine")
    status, output = generate(tmp_path, {"/a": {"get": op("thing.get")}}, out=out)
    assert status == 1
    assert "refusing to empty it" in output
    assert (out / "keep.txt").exists()

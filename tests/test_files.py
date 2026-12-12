"""Content-Disposition, multipart bodies and uploads."""

from __future__ import annotations

import io
from datetime import date
from pathlib import Path

import pytest

from infinovae import File, Upload
from infinovae._files import Multipart


def test_reads_content_disposition() -> None:
    assert File.filename_of('attachment; filename="FA2612-0001.pdf"') == "FA2612-0001.pdf"
    assert File.filename_of("attachment; filename=export.csv") == "export.csv"
    assert File.filename_of("attachment; filename=\"x.pdf\"; filename*=UTF-8''%C3%A9t%C3%A9.pdf") == "été.pdf"
    assert File.filename_of("attachment; filename*=ISO-8859-1''%E9t%E9.pdf") == "été.pdf"
    assert File.filename_of('attachment; filename="a \\"b\\".pdf"') == 'a "b".pdf'
    assert File.filename_of("attachment; filename=\"plain.pdf\"; filename*=UTF-8''%E9.pdf") == "plain.pdf"
    assert File.filename_of("inline") is None
    assert File.filename_of(None) is None


def test_puts_files_as_files_and_the_rest_as_text() -> None:
    form = Multipart(
        {
            "file": Upload.from_bytes(b"abc", "a.txt"),
            "description": "Scan",
            "tags": ["a", "b"],
            "meta": {"x": 1},
            "count": 2,
            "public": False,
            "day": date(2026, 12, 12),
            "skipped": None,
        }
    )
    body = form.body()
    boundary = form.boundary

    def part(name: str, value: str) -> bytes:
        return f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()

    assert (
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="a.txt"\r\n'
        "Content-Type: text/plain\r\n\r\nabc\r\n".encode()
    ) in body
    assert part("description", "Scan") in body
    assert part("tags", "a") + part("tags", "b") in body
    assert part("meta", '{"x":1}') in body
    assert part("count", "2") in body
    assert part("public", "false") in body
    assert part("day", "2026-12-12") in body
    assert b"skipped" not in body
    assert body.endswith(f"--{boundary}--\r\n".encode())
    assert form.content_type == f"multipart/form-data; boundary={boundary}"


def test_quotes_names_as_browsers_do() -> None:
    body = Multipart({"file": Upload.from_bytes(b"x", 'a"b\r\n.pdf')}).body()
    assert b'filename="a%22b%0D%0A.pdf"' in body


def test_never_reads_a_plain_string_as_a_path() -> None:
    body = Multipart({"file": "/etc/passwd"}).body()
    assert b'name="file"\r\n\r\n/etc/passwd\r\n' in body
    assert b"root:" not in body


def test_takes_paths_bytes_and_file_objects(tmp_path: Path) -> None:
    scan = tmp_path / "scan.png"
    scan.write_bytes(b"\x89PNG")
    upload = Upload.of(scan)
    assert upload is not None
    assert (upload.filename, upload.content_type, upload.contents()) == ("scan.png", "image/png", b"\x89PNG")
    named = io.BytesIO(b"data")
    named.name = "/somewhere/report.csv"
    upload = Upload.of(named)
    assert upload is not None
    assert (upload.filename, upload.content_type) == ("report.csv", "text/csv")
    upload = Upload.of(bytearray(b"xy"))
    assert upload is not None
    assert (upload.filename, upload.contents()) == ("file", b"xy")
    assert Upload.of("text") is None
    assert Upload.of(12) is None


def test_refuses_a_file_it_cannot_read() -> None:
    with pytest.raises(ValueError, match="cannot read"):
        Upload.from_path("/no/such/file.pdf")

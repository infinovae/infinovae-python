"""Files both ways: what Infinovae answers (``File``) and what it is sent (``Upload``)."""

from __future__ import annotations

import json
import mimetypes
import os
import re
import secrets
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import IO, Any
from urllib.parse import unquote_to_bytes

import httpx

_TYPES = {
    "pdf": "application/pdf",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "webp": "image/webp",
    "svg": "image/svg+xml",
    "csv": "text/csv",
    "txt": "text/plain",
    "xml": "application/xml",
    "json": "application/json",
    "zip": "application/zip",
    "html": "text/html",
    "odt": "application/vnd.oasis.opendocument.text",
    "ods": "application/vnd.oasis.opendocument.spreadsheet",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "eml": "message/rfc822",
    "ics": "text/calendar",
    "vcf": "text/vcard",
    "p7s": "application/pkcs7-signature",
}


@dataclass(frozen=True)
class File:
    """A file Infinovae answered: a PDF, a CSV export, an attachment.

    ::

        pdf = client.invoice.pdf.get(invoice_id)
        pdf.save_to(Path("/tmp") / Path(pdf.filename or "invoice.pdf").name)
    """

    #: The bytes.
    content: bytes
    #: Its media type, as ``application/pdf``.
    content_type: str
    #: The name the server gave it (``Content-Disposition``), if any. Not a
    #: path: keep only its last part (``Path(name).name``) before writing.
    filename: str | None = None
    #: The underlying answer, headers included.
    response: httpx.Response | None = field(default=None, repr=False, compare=False)

    @staticmethod
    def from_response(response: httpx.Response) -> File:
        return File(
            content=response.content,
            content_type=response.headers.get("content-type") or "application/octet-stream",
            filename=File.filename_of(response.headers.get("content-disposition")),
            response=response,
        )

    @property
    def size(self) -> int:
        """Its size in bytes."""
        return len(self.content)

    def text(self, encoding: str | None = None) -> str:
        """The content as text: in the charset the server said, else UTF-8."""
        if encoding is None:
            match = re.search(r"charset=\"?([\w.-]+)", self.content_type, re.IGNORECASE)
            encoding = match.group(1) if match else "utf-8"
        return self.content.decode(encoding)

    def save_to(self, path: str | os.PathLike[str]) -> int:
        """Writes the content to a file; answers the bytes written."""
        return Path(path).write_bytes(self.content)

    @staticmethod
    def filename_of(header: str | None) -> str | None:
        """The file name a ``Content-Disposition`` header gives: ``filename*``
        (RFC 5987, UTF-8) first, then ``filename``."""
        if not header:
            return None
        match = re.search(r"filename\*\s*=\s*([^']*)'[^']*'([^;]+)", header, re.IGNORECASE)
        if match:
            raw = unquote_to_bytes(match.group(2).strip().strip('"'))
            charset = match.group(1).strip().lower() or "utf-8"
            try:
                return raw.decode("latin-1" if charset == "iso-8859-1" else "utf-8")
            except (UnicodeDecodeError, LookupError):
                pass  # Badly encoded: fall back on the plain name.
        match = re.search(r'filename\s*=\s*"((?:[^"\\]|\\.)*)"', header, re.IGNORECASE)
        if match:
            return re.sub(r"\\(.)", r"\1", match.group(1))
        match = re.search(r"filename\s*=\s*([^;\s]+)", header, re.IGNORECASE)
        if match:
            return match.group(1)
        return None


class Upload:
    """A file to send, with the name and type it is sent under::

        client.invoice.attachments.create(invoice_id, {"file": Upload.from_path("/scans/scan.pdf")})
        client.invoice.attachments.create(invoice_id, {"file": Upload.from_bytes(data, "scan.pdf")})

    A file field also takes bytes, a ``pathlib.Path`` or an open binary file
    as they are. A plain ``str`` is sent as text, never read as a path.
    """

    __slots__ = ("_source", "content_type", "filename")

    def __init__(self, source: bytes | Path | IO[bytes], filename: str, content_type: str) -> None:
        self._source = source
        self.filename = filename
        self.content_type = content_type

    def __repr__(self) -> str:
        return f"Upload(filename={self.filename!r}, content_type={self.content_type!r})"

    @staticmethod
    def from_path(path: str | os.PathLike[str], filename: str | None = None, content_type: str | None = None) -> Upload:
        """A file on disk, read when the request is sent."""
        file = Path(path)
        if not file.is_file() or not os.access(file, os.R_OK):
            raise ValueError(f"cannot read {file}")
        name = filename or file.name
        return Upload(file, name, content_type or _type_of(name))

    @staticmethod
    def from_bytes(
        content: bytes | bytearray | memoryview, filename: str = "file", content_type: str | None = None
    ) -> Upload:
        """Bytes held in memory."""
        return Upload(bytes(content), filename, content_type or _type_of(filename))

    @staticmethod
    def from_file(file: IO[bytes], filename: str | None = None, content_type: str | None = None) -> Upload:
        """An open binary file, read from where it stands when the request is sent."""
        if not hasattr(file, "read"):
            raise TypeError("Upload.from_file() takes an open binary file")
        given = getattr(file, "name", None)
        name = filename or (
            Path(given).name if isinstance(given, str) and given and not given.startswith("<") else "file"
        )
        return Upload(file, name, content_type or _type_of(name))

    @staticmethod
    def of(value: Any) -> Upload | None:
        """What a file field holds, as an upload; ``None`` for a value sent as text."""
        if isinstance(value, Upload):
            return value
        if isinstance(value, (bytes, bytearray, memoryview)):
            return Upload.from_bytes(value)
        if isinstance(value, os.PathLike):
            return Upload.from_path(value)
        if not isinstance(value, str) and hasattr(value, "read"):
            return Upload.from_file(value)
        return None

    def contents(self) -> bytes:
        """The bytes to send."""
        source = self._source
        if isinstance(source, bytes):
            return source
        if isinstance(source, Path):
            try:
                return source.read_bytes()
            except OSError as error:
                raise ValueError(f"cannot read {source}") from error
        data = source.read()
        return data.encode() if isinstance(data, str) else bytes(data)


def _type_of(filename: str) -> str:
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if extension in _TYPES:
        return _TYPES[extension]
    guessed, _ = mimetypes.guess_type(filename)
    return guessed or "application/octet-stream"


def iso_date(value: date) -> str:
    """A date as the API reads it: a datetime in ISO 8601, UTC, with
    milliseconds (a naive one is taken as local time); a date as ``YYYY-MM-DD``."""
    if isinstance(value, datetime):
        utc = value.astimezone(timezone.utc)
        return utc.strftime("%Y-%m-%dT%H:%M:%S.") + f"{utc.microsecond // 1000:03d}Z"
    return value.isoformat()


def as_text(value: Any) -> str:
    """A query or form value as text: ``true``/``false``, dates in ISO 8601,
    lists and objects as JSON."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, date):
        return iso_date(value)
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)
    return str(value)


class Multipart:
    """An upload's fields as a ``multipart/form-data`` body: files as files,
    the rest as text (``true``/``false``, numbers as written, lists repeated,
    objects as JSON). Built once: sent again as it is on a retry."""

    def __init__(self, fields: dict[str, Any]) -> None:
        self.boundary = "infinovae-" + secrets.token_hex(12)
        self._fields = fields

    @property
    def content_type(self) -> str:
        return f"multipart/form-data; boundary={self.boundary}"

    def body(self) -> bytes:
        parts = [self._part(str(name), value) for name, value in self._fields.items()]
        return b"".join(parts) + f"--{self.boundary}--\r\n".encode()

    def _part(self, name: str, value: Any) -> bytes:
        if value is None:
            return b""
        upload = Upload.of(value)
        if upload is not None:
            return (
                (
                    f'--{self.boundary}\r\nContent-Disposition: form-data; name="{_quote(name)}"; '
                    f'filename="{_quote(upload.filename)}"\r\nContent-Type: {upload.content_type}\r\n\r\n'
                ).encode()
                + upload.contents()
                + b"\r\n"
            )
        if isinstance(value, (list, tuple)):
            return b"".join(self._part(name, one) for one in value)
        return (
            f'--{self.boundary}\r\nContent-Disposition: form-data; name="{_quote(name)}"\r\n\r\n{as_text(value)}\r\n'
        ).encode()


def _quote(name: str) -> str:
    """A name in a header's quotes, as browsers write it."""
    return name.replace("\r", "%0D").replace("\n", "%0A").replace('"', "%22")

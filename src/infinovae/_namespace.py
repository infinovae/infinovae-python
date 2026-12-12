"""What the generated namespaces (``client.invoice``) are built on."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ._client import AsyncInfinovae, Infinovae


class SyncNamespace:
    """A namespace of ``Infinovae``: its methods run the operations on the client."""

    def __init__(self, client: Infinovae) -> None:
        self._c = client

    def __repr__(self) -> str:
        return f"<{type(self).__name__}>"


class AsyncNamespace:
    """A namespace of ``AsyncInfinovae``: its methods run the operations on the client."""

    def __init__(self, client: AsyncInfinovae) -> None:
        self._c = client

    def __repr__(self) -> str:
        return f"<{type(self).__name__}>"

"""The items of a paged list, page after page, fetched as you iterate."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable, Iterator
from typing import Generic, TypeVar

T = TypeVar("T")


class Pager(Generic[T]):
    """The items of a paged list, page after page, fetched as you iterate::

        for invoice in client.invoice.list_all({"status": "draft"}):
            ...

    Nothing is fetched until you iterate, and each loop starts again from the
    first page.
    """

    def __init__(self, walk: Callable[[], Iterator[T]]) -> None:
        self._walk = walk

    def __iter__(self) -> Iterator[T]:
        return self._walk()

    def to_list(self) -> list[T]:
        """Every item in a list. Mind long lists: prefer a ``for`` loop."""
        return list(self)


class AsyncPager(Generic[T]):
    """The items of a paged list, page after page, fetched as you iterate::

        async for invoice in client.invoice.list_all({"status": "draft"}):
            ...

    Nothing is fetched until you iterate, and each loop starts again from the
    first page.
    """

    def __init__(self, walk: Callable[[], AsyncIterator[T]]) -> None:
        self._walk = walk

    def __aiter__(self) -> AsyncIterator[T]:
        return self._walk()

    async def to_list(self) -> list[T]:
        """Every item in a list. Mind long lists: prefer an ``async for`` loop."""
        return [item async for item in self]

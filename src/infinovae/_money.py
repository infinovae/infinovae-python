"""Amounts as Infinovae keeps them: integers in minor units at a fixed scale.

Amounts 2, unit prices 5, quantities 3, rates 4 (``Scale``): an amount of
12.34 is ``1234``. The contract marks such fields ``x-money`` / ``x-quantity``
with their scale, and the generated documentation names them.

Nothing here goes through a float: decimal strings, integers and
``Decimal`` only, so ``0.1 + 0.2`` never turns into ``0.30000000000000004``.
A float is refused: pass the amount as a string.
"""

from __future__ import annotations

import re
from decimal import Decimal
from functools import total_ordering
from typing import Literal, TypeAlias, Union

#: More decimals than the scale holds: refused (the default: an amount
#: silently changed is a wrong invoice).
REJECT: Literal["reject"] = "reject"
#: More decimals than the scale holds: halves rounded away from zero, as Infinovae rounds.
HALF_AWAY: Literal["half-away"] = "half-away"

Rounding: TypeAlias = Literal["reject", "half-away"]
#: What an amount is read from: a decimal string, an integer of whole units, or a ``Decimal``.
DecimalLike: TypeAlias = Union[str, int, Decimal]

#: The largest integer the API reads exactly: it reads JSON numbers as
#: doubles, exact up to 2^53 - 1.
MAX_SAFE_INTEGER = 2**53 - 1

_DECIMAL = re.compile(r"([+-])?([0-9]*)(?:\.([0-9]*))?")
_SPACES = re.compile(r"[\s_  ]")


class Scale:
    """The scales Infinovae keeps numbers at: an amount of 12.34 is ``1234`` at scale 2."""

    AMOUNT = 2
    UNIT_PRICE = 5
    QUANTITY = 3
    RATE = 4


def _check_scale(scale: int) -> None:
    if isinstance(scale, bool) or not isinstance(scale, int) or not 0 <= scale <= 18:
        raise ValueError(f"scale must be an integer from 0 to 18, not {scale!r}")


def _refuse_float(value: object) -> None:
    if isinstance(value, float):
        raise TypeError(f"{value!r} is a float: pass the amount as a string, as '123.45' (floats are not exact)")
    if isinstance(value, bool):
        raise TypeError(f"{value!r} is not an amount")


def _divide_rounded(value: int, divisor: int) -> int:
    """Halves away from zero, as Infinovae rounds."""
    quotient, remainder = divmod(abs(value), divisor)
    if remainder * 2 >= divisor:
        quotient += 1
    return -quotient if value < 0 else quotient


def _integer(minor: int | str) -> int:
    _refuse_float(minor)
    if isinstance(minor, int):
        return minor
    if not isinstance(minor, str) or not re.fullmatch(r"[+-]?[0-9]+", minor.strip()):
        raise ValueError(f"{minor!r} is not an integer amount in minor units")
    return int(minor.strip())


def _parse(value: DecimalLike, scale: int, rounding: Rounding) -> int:
    _check_scale(scale)
    if rounding not in (REJECT, HALF_AWAY):
        raise ValueError(f"rounding must be REJECT or HALF_AWAY, not {rounding!r}")
    _refuse_float(value)
    if isinstance(value, int):
        return value * int(10**scale)
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError(f"{value!r} is not an amount")
        text = format(value, "f")
    elif isinstance(value, str):
        text = _SPACES.sub("", value.strip())
    else:
        raise TypeError(f"{value!r} is not an amount: pass a string, an integer or a Decimal")
    match = _DECIMAL.fullmatch(text)
    if not match or (match.group(2) == "" and (match.group(3) or "") == ""):
        raise ValueError(f'"{value}" is not a decimal amount (use a dot: "123.45")')
    negative = match.group(1) == "-"
    whole = match.group(2) or "0"
    decimals = match.group(3) or ""
    if len(decimals) > scale:
        extra = decimals[scale:]
        if rounding == REJECT and re.search("[1-9]", extra):
            raise ValueError(f'"{value}" has more than {scale} decimals')
        minor = _divide_rounded(int(whole + decimals), 10 ** (len(decimals) - scale))
    else:
        minor = int(whole + decimals.ljust(scale, "0"))
    return -minor if negative else minor


def _format(minor: int, scale: int) -> str:
    digits = str(abs(minor)).rjust(scale + 1, "0")
    whole = digits[:-scale] if scale else digits
    decimals = f".{digits[-scale:]}" if scale else ""
    return f"{'-' if minor < 0 else ''}{whole}{decimals}"


def _safe(minor: int, shown: object) -> int:
    if abs(minor) > MAX_SAFE_INTEGER:
        raise ValueError(f'"{shown}" is too large: the API reads integers exactly up to 2^53 - 1')
    return minor


def to_minor(value: DecimalLike, scale: int, rounding: Rounding = REJECT) -> int:
    """A decimal amount in minor units, as the API takes it.

    ``to_minor("123.45", 2)`` is ``12345``. An integer is a number of whole
    units (``to_minor(12, 2)`` is ``1200``). Spaces and ``_`` are ignored
    (``"1 234.50"``); the decimal separator is a dot. More decimals than
    the scale holds raise, unless ``rounding=HALF_AWAY``.
    """
    return _safe(_parse(value, scale, rounding), value)


def from_minor(minor: int | str, scale: int) -> str:
    """An amount in minor units as a decimal string, as the API gives it.

    ``from_minor(12345, 2)`` is ``"123.45"``. Takes integers of any size,
    or their digits as a string.
    """
    _check_scale(scale)
    return _format(_integer(minor), scale)


@total_ordering
class Money:
    """An amount at a scale, kept exact.

    ::

        total = Money.from_minor(invoice["totals"]["gross"], Scale.AMOUNT)
        str(total + Money.parse("0.10", 2))  # exact
        total.format("fr-FR", "EUR")  # "1 234,50 €", with Babel installed
    """

    __slots__ = ("minor", "scale")

    minor: int
    scale: int

    def __init__(self, minor: int, scale: int) -> None:
        _check_scale(scale)
        _refuse_float(minor)
        if not isinstance(minor, int):
            raise TypeError(f"{minor!r} is not an integer amount in minor units")
        object.__setattr__(self, "minor", minor)
        object.__setattr__(self, "scale", scale)

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("Money is immutable")

    @classmethod
    def from_minor(cls, minor: int | str, scale: int) -> Money:
        """From the API's integer: ``Money.from_minor(12345, 2)`` is 123.45."""
        return cls(_integer(minor), scale)

    @classmethod
    def parse(cls, value: DecimalLike, scale: int, rounding: Rounding = REJECT) -> Money:
        """From a decimal: ``Money.parse("123.45", 2)``, ``Money.parse(Decimal("1.5"), 2)``.

        An integer is a number of whole units; a float is refused.
        """
        return cls(_parse(value, scale, rounding), scale)

    def to_minor(self) -> int:
        """The integer the API takes. Raises past what the API reads exactly (2^53 - 1)."""
        return _safe(self.minor, self)

    def to_decimal(self) -> Decimal:
        """As a ``Decimal``, exactly: ``Decimal("123.45")``."""
        return Decimal(str(self))

    def __str__(self) -> str:
        """``"123.45"``: a dot, every decimal of the scale, no grouping."""
        return _format(self.minor, self.scale)

    def __repr__(self) -> str:
        return f"Money({str(self)!r}, scale={self.scale})"

    def rescale(self, scale: int) -> Money:
        """To another scale; going down rounds halves away from zero."""
        _check_scale(scale)
        if scale >= self.scale:
            return Money(self.minor * 10 ** (scale - self.scale), scale)
        return Money(_divide_rounded(self.minor, 10 ** (self.scale - scale)), scale)

    def add(self, other: Money) -> Money:
        scale = max(self.scale, other.scale)
        return Money(self.rescale(scale).minor + other.rescale(scale).minor, scale)

    def subtract(self, other: Money) -> Money:
        return self.add(other.negate())

    def negate(self) -> Money:
        return Money(-self.minor, self.scale)

    def times(self, count: int) -> Money:
        """Multiplied by an integer (a count, not a quantity at a scale)."""
        _refuse_float(count)
        if not isinstance(count, int):
            raise TypeError(f"{count!r} is not an integer")
        return Money(self.minor * count, self.scale)

    def compare(self, other: Money) -> Literal[-1, 0, 1]:
        """-1, 0 or 1."""
        scale = max(self.scale, other.scale)
        a = self.rescale(scale).minor
        b = other.rescale(scale).minor
        return -1 if a < b else 1 if a > b else 0

    def equals(self, other: Money) -> bool:
        return self.compare(other) == 0

    def is_zero(self) -> bool:
        return self.minor == 0

    def is_negative(self) -> bool:
        return self.minor < 0

    def __add__(self, other: Money) -> Money:
        if not isinstance(other, Money):
            return NotImplemented
        return self.add(other)

    def __sub__(self, other: Money) -> Money:
        if not isinstance(other, Money):
            return NotImplemented
        return self.subtract(other)

    def __neg__(self) -> Money:
        return self.negate()

    def __mul__(self, count: int) -> Money:
        if isinstance(count, bool) or not isinstance(count, int):
            return NotImplemented
        return self.times(count)

    __rmul__ = __mul__

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Money):
            return NotImplemented
        return self.equals(other)

    def __lt__(self, other: Money) -> bool:
        if not isinstance(other, Money):
            return NotImplemented
        return self.compare(other) < 0

    def __hash__(self) -> int:
        return hash(self.to_decimal().normalize())

    def format(self, locale: str | None = None, currency: str | None = None) -> str:
        """For people to read, in their language: ``format("fr-FR", "EUR")`` gives ``1 234,50 €``.

        Needs Babel (``pip install "infinovae[format]"``). The digits are
        written from the exact decimal, never from a float; with a currency,
        the amount is rounded (halves away from zero) to the currency's
        decimals.
        """
        try:
            from babel import Locale, default_locale, numbers
        except ImportError as error:  # pragma: no cover - depends on the environment
            raise RuntimeError('Money.format() needs Babel: pip install "infinovae[format]"') from error
        where = Locale.parse((locale or default_locale() or "en_US").replace("-", "_"))
        if currency is not None:
            digits = numbers.get_currency_precision(currency)
            amount = self.rescale(digits)
            return numbers.format_currency(amount.to_decimal(), currency, locale=where)
        pattern = numbers.parse_pattern(where.decimal_formats[None].pattern)
        pattern.frac_prec = (self.scale, self.scale)
        return str(pattern.apply(self.to_decimal(), where))

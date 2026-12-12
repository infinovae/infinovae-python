"""Amounts in minor units, never through a float."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest

from infinovae import HALF_AWAY, Money, Scale, from_minor, to_minor


def test_converts_both_ways_without_floats() -> None:
    assert to_minor("123.45", 2) == 12345
    assert to_minor("0.1", 2) == 10
    assert to_minor("-0.05", 2) == -5
    assert to_minor("12", 2) == 1200
    assert to_minor(".5", 2) == 50
    assert to_minor("1 234.50", 2) == 123450
    assert to_minor("1 234.50", 2) == 123450
    assert to_minor(2, 3) == 2000
    assert to_minor(Decimal("123.45"), 2) == 12345
    assert to_minor(Decimal("1E+2"), 2) == 10000
    assert to_minor("0.0125", Scale.UNIT_PRICE) == 1250
    assert from_minor(12345, 2) == "123.45"
    assert from_minor(-5, 2) == "-0.05"
    assert from_minor(7, 0) == "7"
    assert from_minor("1250", 5) == "0.01250"
    assert from_minor("-0", 2) == "0.00"
    assert from_minor("123456789012345678901234567890", 2) == "1234567890123456789012345678.90"
    assert to_minor(str(2**53 - 1), 0) == 2**53 - 1


def test_refuses_decimals_the_scale_cannot_hold_unless_asked_to_round() -> None:
    assert to_minor("1.000", 2) == 100
    assert to_minor("1.005", 2, HALF_AWAY) == 101
    assert to_minor("1.004", 2, HALF_AWAY) == 100
    assert to_minor("1.0049999", 2, HALF_AWAY) == 100
    assert to_minor("-1.005", 2, HALF_AWAY) == -101
    assert to_minor("0.995", 2, HALF_AWAY) == 100
    with pytest.raises(ValueError, match="more than 2 decimals"):
        to_minor("1.005", 2)


@pytest.mark.parametrize("bad", ["", ".", "1,5", "abc", "1.2.3", "--1", "1e5", "0x10", "١٢"])
def test_refuses_what_is_not_an_amount(bad: str) -> None:
    with pytest.raises(ValueError):
        to_minor(bad, 2)


@pytest.mark.parametrize(
    "call",
    [
        lambda: to_minor(1.5, 2),  # type: ignore[arg-type]
        lambda: to_minor(True, 2),
        lambda: Money.parse(0.1, 2),  # type: ignore[arg-type]
        lambda: Money.from_minor(1.0, 2),  # type: ignore[arg-type]
        lambda: Money.parse("1", 2).times(1.5),  # type: ignore[arg-type]
        lambda: from_minor(1.0, 2),  # type: ignore[arg-type]
    ],
)
def test_refuses_floats(call: Callable[[], Any]) -> None:
    with pytest.raises(TypeError):
        call()


@pytest.mark.parametrize(
    "call",
    [
        lambda: to_minor("99999999999999999999", 2),
        lambda: to_minor("90071992547409.92", 2),
        lambda: Money.parse("90071992547409.92", 2).to_minor(),
        lambda: from_minor("1.5", 2),
        lambda: from_minor(1, -1),
        lambda: from_minor(1, 19),
        lambda: to_minor(Decimal("NaN"), 2),
        lambda: Money.parse("1", 2, "banker"),  # type: ignore[arg-type]
    ],
)
def test_refuses_what_is_out_of_range(call: Callable[[], Any]) -> None:
    with pytest.raises(ValueError):
        call()


def test_keeps_amounts_exact() -> None:
    price = Money.from_minor(12345, 2)
    assert str(price) == "123.45"
    assert repr(price) == "Money('123.45', scale=2)"
    assert price.to_minor() == 12345
    assert price.to_decimal() == Decimal("123.45")
    assert str(Money.parse("0.10", 2).add(Money.parse("0.20", 2))) == "0.30"
    assert str(Money.parse("0.10", 2) + Money.parse("0.20", 2)) == "0.30"
    assert str(Money.parse("10", 2).subtract(Money.parse("10.01", 2))) == "-0.01"
    assert str(Money.parse("10", 2) - Money.parse("10.01", 2)) == "-0.01"
    assert str(Money.parse("1.5", 2).times(3)) == "4.50"
    assert str(3 * Money.parse("1.5", 2)) == "4.50"
    assert str(-Money.parse("1.5", 2)) == "-1.50"
    assert str(Money.parse("1", 2).add(Money.parse("0.00001", 5))) == "1.00001"
    # Past what an int64 holds: still exact, but refused when sent.
    huge = Money.parse("123456789012345678901234567890.12", 2)
    assert str(huge + Money.parse("0.01", 2)) == "123456789012345678901234567890.13"
    with pytest.raises(AttributeError):
        price.minor = 1


def test_rescales_with_commercial_rounding() -> None:
    assert str(Money.parse("0.01250", 5).rescale(2)) == "0.01"
    assert str(Money.parse("0.01500", 5).rescale(2)) == "0.02"
    assert str(Money.parse("-0.01500", 5).rescale(2)) == "-0.02"
    assert Money.parse("2", 2).rescale(4).to_minor() == 20000


def test_compares() -> None:
    a = Money.parse("1.00", 2)
    assert a.equals(Money.parse("1", 4))
    assert a == Money.parse("1", 4)
    assert hash(a) == hash(Money.parse("1", 4))
    assert a.compare(Money.parse("1.01", 2)) == -1
    assert a.compare(Money.parse("0.99", 2)) == 1
    assert a < Money.parse("1.01", 2)
    assert a >= Money.parse("0.99", 3)
    assert Money.parse("-1", 2).is_negative()
    assert Money.from_minor(0, 2).is_zero()
    assert sorted([Money.parse("2", 2), Money.parse("1", 2)])[0] == Money.parse("1", 2)


def test_turns_into_its_decimal_string_in_a_request_body() -> None:
    from infinovae._client import _json_ready

    assert json.dumps(_json_ready({"price": Money.from_minor(12345, 2)})) == '{"price": "123.45"}'


def test_formats_for_people_exactly() -> None:
    pytest.importorskip("babel")
    spaces = re.compile(r"\s")
    assert Money.parse("1234.5", 2).format("en-US", "USD") == "$1,234.50"
    assert spaces.sub(" ", Money.parse("1234.5", 2).format("fr-FR", "EUR")) == "1 234,50 €"
    assert spaces.sub(" ", Money.parse("-1234.5", 2).format("fr_FR", "EUR")) == "-1 234,50 €"
    assert Money.parse("-0.5", 2).format("en-US", "USD") == "-$0.50"
    assert Money.parse("0.01250", 5).format("en-US") == "0.01250"
    # With a currency: rounded to its decimals, halves away from zero.
    assert Money.parse("0.01500", 5).format("en-US", "USD") == "$0.02"
    assert Money.parse("0.02500", 5).format("en-US", "USD") == "$0.03"
    assert Money.parse("1234.5", 2).format("en-US", "JPY") == "¥1,235"
    # Past what a float holds: still every digit.
    assert Money.parse("12345678901234567.89", 2).format("en-US") == "12,345,678,901,234,567.89"


import pytest
from decimal import Decimal

from app.core.currencies import (
    to_minor_units,
    from_minor_units,
    SUPPORTED_CURRENCIES,
)


def test_tnd_conversion():
    assert to_minor_units("12.500", "TND") == 12500


def test_usd_conversion():
    assert to_minor_units("12.50", "USD") == 1250


def test_eur_conversion():
    assert to_minor_units("12.50", "EUR") == 1250


def test_supported_currencies():
    assert SUPPORTED_CURRENCIES == ("TND", "USD", "EUR")


def test_jpy_is_rejected():
    with pytest.raises(ValueError, match="Unsupported currency"):
        to_minor_units("12", "JPY")


def test_tnd_rejects_excess_precision():
    with pytest.raises(ValueError):
        to_minor_units("12.5001", "TND")


def test_usd_rejects_excess_precision():
    with pytest.raises(ValueError):
        to_minor_units("12.501", "USD")


def test_eur_rejects_excess_precision():
    with pytest.raises(ValueError):
        to_minor_units("12.501", "EUR")


def test_conversion_back_to_major_units():
    assert from_minor_units(12500, "TND") == Decimal("12.500")
    assert from_minor_units(1250, "USD") == Decimal("12.50")
    assert from_minor_units(1250, "EUR") == Decimal("12.50")


def test_currency_is_case_insensitive():
    assert to_minor_units("12.50", "eur") == 1250


def test_boolean_is_not_a_valid_minor_unit_amount():
    with pytest.raises(ValueError):
        from_minor_units(True, "USD")


@pytest.mark.parametrize(
    ("currency", "amount", "expected"),
    [
        ("TND", "0.001", 1),
        ("USD", "0.01", 1),
        ("EUR", "0.01", 1),
    ],
)
def test_smallest_valid_amount(currency, amount, expected):
    assert to_minor_units(amount, currency) == expected


@pytest.mark.parametrize(
    ("currency", "amount", "expected"),
    [
        ("TND", "12.5000", 12500),
        ("USD", "12.500", 1250),
        ("EUR", "12.500", 1250),
    ],
)
def test_trailing_zeros_do_not_add_precision(currency, amount, expected):
    assert to_minor_units(amount, currency) == expected


@pytest.mark.parametrize(
    "amount",
    [
        "0",
        "0.000",
        "-1",
        "-0.001",
        "NaN",
        "Infinity",
        "-Infinity",
    ],
)
def test_invalid_non_positive_or_non_finite_amount(amount):
    with pytest.raises(ValueError):
        to_minor_units(amount, "USD")


@pytest.mark.parametrize(
    "amount",
    [
        12,
        12.50,
        Decimal("12.50"),
        True,
        None,
    ],
)
def test_invalid_amount_types(amount):
    with pytest.raises(ValueError):
        to_minor_units(amount, "USD")


@pytest.mark.parametrize(
    ("currency", "amount", "minor_units", "expected"),
    [
        ("  TND  ", "12.500", 12500, Decimal("12.500")),
        ("\tUSD\n", "12.50", 1250, Decimal("12.50")),
        ("  eur  ", "12.50", 1250, Decimal("12.50")),
    ],
)
def test_currency_with_surrounding_whitespace_is_accepted(
    currency, amount, minor_units, expected
):
    assert to_minor_units(amount, currency) == minor_units
    assert from_minor_units(minor_units, currency) == expected


@pytest.mark.parametrize("currency", [None, 123, True, Decimal("123")])
@pytest.mark.parametrize("conversion", [to_minor_units, from_minor_units])
def test_invalid_currency_types(conversion, currency):
    with pytest.raises(ValueError, match="Currency must be a string"):
        if conversion is to_minor_units:
            conversion("12.50", currency)
        else:
            conversion(1250, currency)


@pytest.mark.parametrize(
    "amount_minor_units",
    [
        1250.0,
        "1250",
        Decimal("1250"),
        None,
    ],
)
def test_invalid_minor_unit_types(amount_minor_units):
    with pytest.raises(ValueError):
        from_minor_units(amount_minor_units, "USD")


@pytest.mark.parametrize(
    ("currency", "expected"),
    [
        ("TND", Decimal("0.000")),
        ("USD", Decimal("0.00")),
        ("EUR", Decimal("0.00")),
    ],
)
def test_zero_minor_unit_conversion(currency, expected):
    assert from_minor_units(0, currency) == expected


@pytest.mark.parametrize(
    ("currency", "amount_minor_units", "expected"),
    [
        ("TND", -12500, Decimal("-12.500")),
        ("USD", -1250, Decimal("-12.50")),
        ("EUR", -1250, Decimal("-12.50")),
    ],
)
def test_negative_minor_units_are_accepted(currency, amount_minor_units, expected):
    assert from_minor_units(amount_minor_units, currency) == expected


def test_from_minor_units_rejects_unsupported_currency():
    with pytest.raises(ValueError, match="Unsupported currency"):
        from_minor_units(1250, "JPY")

"""Currency-safe monetary helpers using Decimal parsing and integer minor units.

Binary floating-point arithmetic is strictly prohibited for money.
Missing or unparseable values always remain ``None`` — never ``0``.
"""

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

SUPPORTED_CURRENCIES = frozenset({"EUR", "USD", "GBP"})
CURRENCY_MINOR_UNITS = {
    "EUR": 2,
    "USD": 2,
    "GBP": 2,
}


def normalize_currency(value: str | None, default: str = "EUR") -> str:
    if not isinstance(value, str):
        return default
    code = value.strip().upper()
    return code if code in SUPPORTED_CURRENCIES else default


def to_minor_units(value: object, currency: str = "EUR") -> int | None:
    """Parse a JSON price (str, int, Decimal, or float from JSON) into integer minor units.

    Returns ``None`` for ``None``, booleans, empty strings, NaN/Infinity,
    negative values, or malformed inputs.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        cleaned = value.strip()
        if not cleaned:
            return None
        raw = cleaned
    elif isinstance(value, (int, float, Decimal)):
        # Converting via str() avoids propagating binary float representation noise
        # from json.loads() into Decimal arithmetic.
        raw = str(value)
    else:
        return None

    try:
        amount = Decimal(raw)
    except InvalidOperation:
        return None

    if not amount.is_finite() or amount < 0:
        return None

    exponent = CURRENCY_MINOR_UNITS.get(normalize_currency(currency), 2)
    scale = Decimal(10) ** exponent
    quantized = (amount * scale).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return int(quantized)


def format_minor_units(amount_minor: int | None, currency: str = "EUR") -> str | None:
    """Format integer minor units as a fixed-decimal string (e.g. ``'26.01'``)."""
    if amount_minor is None:
        return None
    exponent = CURRENCY_MINOR_UNITS.get(normalize_currency(currency), 2)
    scale = Decimal(10) ** exponent
    return f"{(Decimal(amount_minor) / scale):.{exponent}f}"

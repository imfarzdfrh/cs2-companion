"""Currency-safe monetary helpers using Decimal parsing and integer minor units.

Rules enforced here (Phase 03.1.1 hardening):

- Binary floating-point arithmetic is never used for money. JSON payloads are
  parsed with ``parse_float=Decimal`` (see the provider adapter) and this
  module additionally converts any stray ``float`` through ``repr()`` so the
  shortest round-trip decimal — not the binary artefact — reaches ``Decimal``.
- Missing, unparseable, negative, non-finite or absurdly large values all
  return ``None``. They never become ``0`` and never raise: a hostile or
  broken provider payload must not turn into an unhandled exception.
- Values above :data:`MAX_MINOR_UNITS` are rejected instead of overflowing a
  ``BIGINT`` column or a downstream client's integer type.
"""

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from app.services.pricing.errors import MarketError

SUPPORTED_CURRENCIES = frozenset({"EUR", "USD", "GBP"})
CURRENCY_MINOR_UNITS = {
    "EUR": 2,
    "USD": 2,
    "GBP": 2,
}

# 10^15 minor units = 10 trillion major units. Orders of magnitude above the
# most expensive CS2 item ever listed, and comfortably inside BIGINT.
MAX_MINOR_UNITS = 10**15
# Guard for the pre-quantization Decimal, so exponent abuse (``1e400``) is
# rejected before any arithmetic is attempted.
_MAX_ABS_AMOUNT = Decimal(10) ** 13


def normalize_currency(value: str | None, default: str = "EUR") -> str:
    """Best-effort canonical currency code (internal/provider use only).

    Client input must go through :func:`parse_currency` instead, which
    rejects unsupported values rather than coercing them.
    """
    if not isinstance(value, str):
        return default
    code = value.strip().upper()
    return code if code in SUPPORTED_CURRENCIES else default


def parse_currency(
    value: str | None,
    *,
    allowed: frozenset[str] | set[str] | None = None,
    default: str = "EUR",
) -> str:
    """Strictly validate a client-supplied currency code.

    ``None``/empty means "use the default". Anything that is not a supported
    code, or that is supported but not enabled for this deployment, is
    rejected with a typed 400 — never silently coerced into another currency,
    because that would mislabel every price returned.
    """
    if value is None or (isinstance(value, str) and not value.strip()):
        return default
    if not isinstance(value, str):
        raise MarketError("unsupported_currency", "Currency must be a string.", status_code=400)
    code = value.strip().upper()
    if code not in SUPPORTED_CURRENCIES:
        raise MarketError(
            "unsupported_currency",
            f"Unsupported currency {code!r}. Supported: {', '.join(sorted(SUPPORTED_CURRENCIES))}.",
            status_code=400,
        )
    if allowed is not None and code not in allowed:
        raise MarketError(
            "unsupported_currency",
            f"Currency {code} is not enabled on this deployment "
            f"(enabled: {', '.join(sorted(allowed))}).",
            status_code=400,
        )
    return code


def to_minor_units(value: object, currency: str = "EUR") -> int | None:
    """Parse a JSON price into integer minor units, or ``None``.

    Accepts ``str``, ``int``, ``Decimal`` and (defensively) ``float``. Returns
    ``None`` for ``None``, booleans, empty strings, NaN/Infinity, negative
    values, malformed inputs and values above :data:`MAX_MINOR_UNITS`.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None
    elif isinstance(value, Decimal):
        if not value.is_finite():
            return None
        raw = str(value)
    elif isinstance(value, int):
        raw = str(value)
    elif isinstance(value, float):
        # repr() keeps the shortest round-trip decimal; str() is identical for
        # floats in CPython, but being explicit documents the intent.
        raw = repr(value)
    else:
        return None

    try:
        amount = Decimal(raw)
    except (InvalidOperation, ValueError, TypeError):
        return None

    if not amount.is_finite() or amount < 0:
        return None
    if amount > _MAX_ABS_AMOUNT:
        return None

    exponent = CURRENCY_MINOR_UNITS.get(normalize_currency(currency), 2)
    scale = Decimal(10) ** exponent
    try:
        quantized = (amount * scale).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, ArithmeticError):
        # Exponent/context abuse that survived the bound above.
        return None
    if quantized < 0 or quantized > MAX_MINOR_UNITS:
        return None
    return int(quantized)


def format_minor_units(amount_minor: int | None, currency: str = "EUR") -> str | None:
    """Format integer minor units as a fixed-decimal string (e.g. ``'26.01'``)."""
    if amount_minor is None or isinstance(amount_minor, bool) or not isinstance(amount_minor, int):
        return None
    if amount_minor < 0 or amount_minor > MAX_MINOR_UNITS:
        return None
    exponent = CURRENCY_MINOR_UNITS.get(normalize_currency(currency), 2)
    scale = Decimal(10) ** exponent
    return f"{(Decimal(amount_minor) / scale):.{exponent}f}"

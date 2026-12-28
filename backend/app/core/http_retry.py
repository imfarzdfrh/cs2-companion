"""Shared HTTP retry helpers for upstream providers.

One implementation of Retry-After parsing and retry pacing, used by the
FACEIT client and the Steam inventory reader. Keep this module provider-
agnostic and dependency-light: it must never know which provider calls it.
"""

from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

__all__ = ["parse_retry_after", "retry_delay"]


def parse_retry_after(raw):
    """Seconds from a Retry-After header (delta-seconds or HTTP-date).

    ``None`` when the header is absent or unreadable. The value is returned
    uncapped; the caller decides whether waiting it out is acceptable.
    """
    if raw is None:
        return None
    raw = raw.strip()
    try:
        return float(raw)
    except ValueError:
        pass
    try:
        moment = parsedate_to_datetime(raw)
    except (TypeError, ValueError):
        return None
    if moment is None:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return (moment - datetime.now(timezone.utc)).total_seconds()


def retry_delay(response, attempt, base=0.2):
    """Wait before the next retry attempt for ``response``.

    The provider's Retry-After when parseable, otherwise exponential backoff
    (``base`` * ``2**attempt``).
    """
    raw = response.headers.get("Retry-After")
    if raw:
        delay = parse_retry_after(raw)
        if delay is not None:
            return max(delay, 0.0)
    return base * 2**attempt

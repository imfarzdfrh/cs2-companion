"""Composite skin identity resolution without inferring missing attributes.

Marketplaces return Doppler phases, gems and other variants as a separate
``version`` field (e.g. ``"Black Pearl"``, ``"Phase 2"``). Using
``market_hash_name`` alone would collide distinct variants, so the canonical
identity is::

    {market_hash_name}                  (when no version is present)
    {market_hash_name}::{variant_slug}  (when a version is present)

Invariants (Phase 03.1.1 hardening):

- A generic quote is never silently assigned to a specific variant, and a
  variant quote is never assigned to a generic key.
- The ``::`` separator cannot be smuggled into either part of a key, because
  it would make ``skin_key`` ambiguous (``Weird::Name`` used to split into
  ``("Weird", "Name")``).
- A ``version`` that is present but unusable (non-string, empty, control
  characters, too long) makes the entry *invalid* instead of degrading to the
  generic key — degrading used to merge distinct variants into one key.
- Nothing is inferred: no wear, StatTrak/Souvenir or weapon value is invented
  when the provider did not state it.
"""

import re
from dataclasses import dataclass

KEY_SEPARATOR = "::"
# Longest market_hash_name observed on the Steam market is far below this;
# the bound keeps keys inside the documented API contract and DB column.
MAX_MARKET_HASH_NAME_LENGTH = 200
MAX_VARIANT_LENGTH = 80
MAX_SKIN_KEY_LENGTH = MAX_MARKET_HASH_NAME_LENGTH + len(KEY_SEPARATOR) + MAX_VARIANT_LENGTH

_EXTERIOR_RE = re.compile(
    r"\((Factory New|Minimal Wear|Field-Tested|Well-Worn|Battle-Scarred)\)\s*$"
)
_SLUG_RE = re.compile(r"[^a-z0-9]+")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
_VARIANT_ALLOWED_RE = re.compile(r"[A-Za-z0-9 .'+/&()-]+$")


class InvalidSkinIdentity(ValueError):
    """The provider sent an identity this engine refuses to canonicalize."""


def is_valid_market_hash_name(name: object) -> bool:
    if not isinstance(name, str):
        return False
    cleaned = name.strip()
    if not cleaned or len(cleaned) > MAX_MARKET_HASH_NAME_LENGTH:
        return False
    if KEY_SEPARATOR in cleaned or _CONTROL_RE.search(cleaned):
        return False
    return True


def is_valid_variant(version: object) -> bool:
    if not isinstance(version, str):
        return False
    cleaned = version.strip()
    if not cleaned or len(cleaned) > MAX_VARIANT_LENGTH:
        return False
    if KEY_SEPARATOR in cleaned or _CONTROL_RE.search(cleaned):
        return False
    return bool(_VARIANT_ALLOWED_RE.match(cleaned))


def slugify_variant(version: str | None) -> str | None:
    """Slug a variant name, or ``None`` when it is not usable as an identity."""
    if not is_valid_variant(version):
        return None
    slug = _SLUG_RE.sub("-", version.strip().lower()).strip("-")
    return slug or None


def make_skin_key(market_hash_name: str, version: str | None = None) -> str:
    """Build the stable composite skin key, validating both parts.

    Raises :class:`InvalidSkinIdentity` when either part cannot be
    canonicalized — callers handling provider payloads skip such entries
    rather than collapsing them onto another key.
    """
    if not is_valid_market_hash_name(market_hash_name):
        raise InvalidSkinIdentity("invalid market_hash_name")
    name = market_hash_name.strip()
    if version is None:
        return name
    slug = slugify_variant(version)
    if slug is None:
        raise InvalidSkinIdentity("invalid version")
    return f"{name}{KEY_SEPARATOR}{slug}"


def split_skin_key(skin_key: str) -> tuple[str, str | None]:
    """Split a composite skin key into ``(market_hash_name, variant_slug)``."""
    raw = skin_key.strip()
    if KEY_SEPARATOR in raw:
        name, slug = raw.split(KEY_SEPARATOR, 1)
        return name.strip(), slug.strip() or None
    return raw, None


def is_valid_skin_key(skin_key: object) -> bool:
    """A client-supplied key must be a well-formed composite key."""
    if not isinstance(skin_key, str):
        return False
    if len(skin_key) > MAX_SKIN_KEY_LENGTH or _CONTROL_RE.search(skin_key):
        return False
    name, slug = split_skin_key(skin_key)
    if not is_valid_market_hash_name(name):
        return False
    if slug is None:
        return skin_key.strip() == name
    # A slug is already normalized; re-slugging it must be idempotent.
    return slugify_variant(slug) == slug and f"{name}{KEY_SEPARATOR}{slug}" == skin_key.strip()


def is_doppler_family(market_hash_name: str) -> bool:
    """True for the finish families whose prices are phase-specific."""
    return "doppler" in market_hash_name.lower()


@dataclass(frozen=True)
class ParsedSkinIdentity:
    skin_key: str
    market_hash_name: str
    variant: str | None
    variant_slug: str | None
    is_stattrak: bool
    is_souvenir: bool
    exterior: str | None
    weapon: str | None


def parse_skin_identity(
    market_hash_name: str,
    version: str | None = None,
) -> ParsedSkinIdentity:
    """Extract only attributes explicitly present in the provider fields.

    Raises :class:`InvalidSkinIdentity` for names/versions that cannot be
    canonicalized (including a non-``None`` version that is not a usable
    string, which must not fall back to the generic key).
    """
    if not is_valid_market_hash_name(market_hash_name):
        raise InvalidSkinIdentity("invalid market_hash_name")
    if version is not None and not is_valid_variant(version):
        raise InvalidSkinIdentity("invalid version")

    name = market_hash_name.strip()
    variant = version.strip() if isinstance(version, str) and version.strip() else None
    variant_slug = slugify_variant(variant)
    is_stattrak = "StatTrak™" in name or name.startswith("StatTrak ")
    is_souvenir = name.startswith("Souvenir ")

    exterior_match = _EXTERIOR_RE.search(name)
    exterior = exterior_match.group(1) if exterior_match else None

    weapon: str | None = None
    if " | " in name:
        prefix = name.split(" | ", 1)[0]
        prefix = prefix.replace("★ ", "").replace("StatTrak™ ", "").replace("Souvenir ", "")
        weapon = prefix.strip() or None

    return ParsedSkinIdentity(
        skin_key=make_skin_key(name, variant),
        market_hash_name=name,
        variant=variant,
        variant_slug=variant_slug,
        is_stattrak=is_stattrak,
        is_souvenir=is_souvenir,
        exterior=exterior,
        weapon=weapon,
    )

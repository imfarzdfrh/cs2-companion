"""Composite skin identity resolution without inferring missing attributes.

Skinport (and several other marketplaces) return Doppler phases / gems as a
separate ``version`` field (e.g. ``"Black Pearl"``, ``"Phase 2"``). Using
``market_hash_name`` alone would collide distinct variants, so the canonical
identity is::

    {market_hash_name}                  (when version is absent)
    {market_hash_name}::{version_slug}  (when version is present)

A generic price (no variant) is NEVER silently assigned to a specific
Doppler phase.
"""

import re
from dataclasses import dataclass

_EXTERIOR_RE = re.compile(
    r"\((Factory New|Minimal Wear|Field-Tested|Well-Worn|Battle-Scarred)\)\s*$"
)
_SLUG_RE = re.compile(r"[^a-z0-9]+")


def slugify_variant(version: str | None) -> str | None:
    if not isinstance(version, str):
        return None
    cleaned = version.strip().lower()
    if not cleaned:
        return None
    slug = _SLUG_RE.sub("-", cleaned).strip("-")
    return slug or None


def make_skin_key(market_hash_name: str, version: str | None = None) -> str:
    """Build the stable composite skin key."""
    name = market_hash_name.strip()
    slug = slugify_variant(version)
    return f"{name}::{slug}" if slug else name


def split_skin_key(skin_key: str) -> tuple[str, str | None]:
    """Split a composite skin key into ``(market_hash_name, variant_slug)``."""
    raw = skin_key.strip()
    if "::" in raw:
        name, slug = raw.split("::", 1)
        return name.strip(), slug.strip() or None
    return raw, None


def is_doppler_family(market_hash_name: str) -> bool:
    lower = market_hash_name.lower()
    return "doppler" in lower or "gamma doppler" in lower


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
    """Extract only attributes explicitly present in ``market_hash_name`` / ``version``."""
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

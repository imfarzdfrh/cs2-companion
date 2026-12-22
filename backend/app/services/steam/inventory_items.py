"""Turn raw Steam inventory records into the public item contract.

Pure functions: no network and no guesses. A value Steam did not send stays
``None``, and an item of an unknown type becomes "other" instead of vanishing.
"""

import math
import re
from html.parser import HTMLParser
from urllib.parse import quote

from app.services.steam.inventory_client import identifier
from app.services.steam.schemas import (
    CategoryCount,
    InventoryItem,
    InventorySummary,
    InventoryTag,
    InventoryText,
)

IMAGE_URL = "https://community.fastly.steamstatic.com/economy/image/{token}/{size}"
MARKET_URL = "https://steamcommunity.com/market/listings/730/"
MAX_TEXT = 2000

# "Type" tag internal names. Those marked (live) were seen in real responses;
# the others come from Steam's item schema and market search links.
TYPE_CATEGORIES = {
    "CSGO_Type_Pistol": "weapon",  # live
    "CSGO_Type_SMG": "weapon",  # live
    "CSGO_Type_Rifle": "weapon",  # live
    "CSGO_Type_SniperRifle": "weapon",  # live
    "CSGO_Type_Shotgun": "weapon",
    "CSGO_Type_Machinegun": "weapon",
    "CSGO_Type_Equipment": "weapon",
    "CSGO_Type_Knife": "knife",
    "Type_Hands": "glove",
    "Type_CustomPlayer": "agent",
    "CSGO_Tool_Sticker": "sticker",
    "CSGO_Type_WeaponCase": "case",
    "CSGO_Tool_WeaponCase_KeyTag": "key",
    "CSGO_Type_MusicKit": "music_kit",  # live
    "CSGO_Type_Spray": "graffiti",  # live
    "CSGO_Tool_Keychain": "charm",
    "CSGO_Tool_Patch": "patch",
    "CSGO_Type_Collectible": "collectible",  # live
    "CSGO_Type_Tool": "tool",
    "CSGO_Tool_Name_TagTag": "tool",
    "CSGO_Type_Ticket": "pass",
}
# The English tag label, for internal names missing above.
LABEL_CATEGORIES = {
    "pistol": "weapon",
    "smg": "weapon",
    "rifle": "weapon",
    "sniper rifle": "weapon",
    "shotgun": "weapon",
    "machinegun": "weapon",
    "machine gun": "weapon",
    "equipment": "weapon",
    "knife": "knife",
    "gloves": "glove",
    "agent": "agent",
    "sticker": "sticker",
    "container": "case",
    "key": "key",
    "music kit": "music_kit",
    "graffiti": "graffiti",
    "charm": "charm",
    "patch": "patch",
    "collectible": "collectible",
    "tool": "tool",
    "tag": "tool",
    "gift": "tool",
    "pass": "pass",
}
RARITY_RANKS = {
    "Default": 0,
    "Common": 1,
    "Uncommon": 2,
    "Rare": 3,
    "Mythical": 4,
    "Legendary": 5,
    "Ancient": 6,
    "Contraband": 7,
}

_IMAGE_TOKEN = re.compile(r"[A-Za-z0-9_-]{1,2000}")
_HEX_COLOR = re.compile(r"[0-9A-Fa-f]{6}")
_PLACEHOLDER = re.compile(r"%propid:(\d+)%")
_INSPECT_LINK = re.compile(
    r"steam://(?:run|rungame)/730/\d*/\+csgo_econ_action_preview(?:%20| )[0-9A-Za-z]+"
)


class _PlainText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.hidden += 1
        elif tag in ("br", "p", "div", "li"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self.hidden:
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def _text(value):
    return value.strip()[:MAX_TEXT] or None if isinstance(value, str) else None


def _flag(value):
    return bool(value) if isinstance(value, int) and value in (0, 1) else None


def _color(value):
    if isinstance(value, str) and _HEX_COLOR.fullmatch(value.removeprefix("#")):
        return "#" + value.removeprefix("#").lower()
    return None


def _records(value):
    return [entry for entry in value if isinstance(entry, dict)] if isinstance(value, list) else []


def plain_text(value):
    """Visible text of a Steam description line, without any markup."""
    if not isinstance(value, str):
        return None
    parser = _PlainText()
    parser.feed(value)
    parser.close()
    lines = (" ".join(line.split()) for line in "".join(parser.parts).split("\n"))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()[:MAX_TEXT] or None


def classify(tags, item_type):
    """Category from Steam's "Type" tag, else from the item's type text."""
    tag = next((t for t in tags if t.category == "Type"), None)
    category = None
    if tag:
        category = TYPE_CATEGORIES.get(tag.internalName or "")
        category = category or LABEL_CATEGORIES.get((tag.name or "").lower())
    if not category and item_type:
        words = item_type.lower()
        category = next(
            (
                LABEL_CATEGORIES[label]
                for label in sorted(LABEL_CATEGORIES, key=len, reverse=True)
                if words == label or words.endswith(" " + label)
            ),
            None,
        )
    return category or "other"


def _tags(description):
    return [
        InventoryTag(
            category=category,
            categoryName=_text(tag.get("localized_category_name")),
            internalName=_text(tag.get("internal_name")),
            name=_text(tag.get("localized_tag_name")),
            color=_color(tag.get("color")),
        )
        for tag in _records(description.get("tags"))
        if (category := _text(tag.get("category")))
    ]


def _descriptions(description):
    # "fraudwarnings" is where Steam reports a custom name tag.
    warnings = description.get("fraudwarnings")
    lines = [{"value": line} for line in warnings] if isinstance(warnings, list) else []
    lines += _records(description.get("descriptions"))
    return [
        InventoryText(text=text, color=_color(line.get("color")))
        for line in lines
        if (text := plain_text(line.get("value")))
    ]


def _image(token, size):
    if isinstance(token, str) and _IMAGE_TOKEN.fullmatch(token):
        return IMAGE_URL.format(token=token, size=size)
    return None


def _properties(entries):
    values = {}
    for entry in _records(entries):
        for key in ("string_value", "int_value", "float_value"):
            if isinstance(entry.get(key), (str, int, float)):
                values.setdefault(str(entry.get("propertyid")), str(entry[key]))
    return values


def _number(value, kind):
    try:
        number = kind(value)
        return number if math.isfinite(number) else None
    except (TypeError, ValueError, OverflowError):
        return None


def inspect_link(description, steam_id, asset_id, properties):
    """The item's in-game preview link, or None if Steam left a value out."""
    actions = _records(description.get("actions")) + _records(description.get("market_actions"))
    for action in actions:
        link = action.get("link")
        if not isinstance(link, str) or "csgo_econ_action_preview" not in link:
            continue
        link = link.replace("%owner_steamid%", steam_id).replace("%assetid%", asset_id)
        link = _PLACEHOLDER.sub(lambda m: properties.get(m[1], m[0]), link)
        if _INSPECT_LINK.fullmatch(link):
            return link.replace(" ", "%20")
    return None


def _quantity(value):
    text = identifier(value)
    return max(1, int(text)) if text else 1


def build_item(steam_id, asset_id, asset, description, property_entries):
    item = InventoryItem(
        assetId=asset_id,
        classId=identifier(asset.get("classid")),
        instanceId=identifier(asset.get("instanceid")),
        quantity=_quantity(asset.get("amount")),
    )
    if description is None:
        return item

    tags = _tags(description)
    by_category = {tag.category: tag for tag in reversed(tags)}
    rarity = by_category.get("Rarity")
    quality = by_category.get("Quality")
    quality_name = (quality.internalName or "") if quality else ""
    exterior = by_category.get("Exterior")
    weapon = by_category.get("Weapon")
    properties = _properties(property_entries)

    item.name = _text(description.get("name")) or _text(description.get("market_name"))
    item.marketHashName = _text(description.get("market_hash_name"))
    item.itemType = _text(description.get("type"))
    item.category = classify(tags, item.itemType)
    if item.category == "case" and "capsule" in (item.name or "").lower():
        item.category = "capsule"
    item.weaponType = weapon.name if weapon else None
    item.imageUrl = _image(description.get("icon_url"), "360fx360f")
    item.imageUrlLarge = _image(
        description.get("icon_url_large") or description.get("icon_url"), "512fx512f"
    )
    if rarity:
        item.rarity = rarity.name
        item.rarityColor = rarity.color
        grade = (rarity.internalName or "").removeprefix("Rarity_").split("_")[0]
        item.rarityRank = RARITY_RANKS.get(grade)
    item.exterior = exterior.name if exterior else None
    if quality:
        # "strange", or "unusual_strange" for a knife with the star.
        item.statTrak = quality_name.endswith("strange")
        item.souvenir = quality_name == "tournament"
    item.tradable = _flag(description.get("tradable"))
    item.marketable = _flag(description.get("marketable"))
    item.descriptions = _descriptions(description)
    item.tags = tags
    if item.exterior:
        wear = _number(properties.get("2"), float)
        item.wearRating = wear if wear is not None and 0 <= wear <= 1 else None
    item.patternTemplate = _number(properties.get("1"), int)
    item.inspectLink = inspect_link(description, steam_id, asset_id, properties)
    if item.marketable and item.marketHashName:
        item.marketUrl = MARKET_URL + quote(item.marketHashName, safe="")
    return item


def build_items(steam_id, raw):
    items = []
    for asset_id, asset in raw.assets.items():
        key = (identifier(asset.get("classid")), identifier(asset.get("instanceid")))
        items.append(
            build_item(
                steam_id,
                asset_id,
                asset,
                raw.descriptions.get(key),
                raw.properties.get(asset_id),
            )
        )
    return items


def summarize(items):
    categories = {}
    for item in items:
        count = categories.setdefault(item.category, CategoryCount())
        count.assets += 1
        count.quantity += item.quantity
    return InventorySummary(
        uniqueAssets=len(items),
        totalQuantity=sum(item.quantity for item in items),
        undescribedAssets=sum(item.name is None for item in items),
        categories=categories,
    )

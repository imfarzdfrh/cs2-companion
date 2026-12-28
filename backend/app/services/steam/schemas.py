"""Typed contract of the authenticated Steam inventory endpoints.

A value Steam did not send is ``null``. Nothing here is estimated.
"""

from typing import Literal

from pydantic import BaseModel, Field

Category = Literal[
    "weapon",
    "knife",
    "glove",
    "agent",
    "sticker",
    "case",
    "capsule",
    "key",
    "music_kit",
    "graffiti",
    "charm",
    "patch",
    "collectible",
    "tool",
    "pass",
    "other",
]


class InventoryTag(BaseModel):
    category: str
    categoryName: str | None = None
    internalName: str | None = None
    name: str | None = None
    color: str | None = None


class InventoryText(BaseModel):
    """One plain-text description line. Steam's markup is already removed."""

    text: str
    color: str | None = None


class InventoryItem(BaseModel):
    assetId: str
    classId: str | None = None
    instanceId: str | None = None
    name: str | None = Field(None, description="Null when Steam sent no description")
    marketHashName: str | None = None
    itemType: str | None = None
    category: Category = "other"
    weaponType: str | None = None
    imageUrl: str | None = None
    imageUrlLarge: str | None = None
    rarity: str | None = None
    rarityColor: str | None = None
    rarityRank: int | None = Field(None, description="0 (lowest) to 7, for sorting")
    exterior: str | None = None
    statTrak: bool | None = None
    souvenir: bool | None = None
    tradable: bool | None = None
    marketable: bool | None = None
    quantity: int = Field(1, ge=1)
    descriptions: list[InventoryText] = []
    tags: list[InventoryTag] = []
    wearRating: float | None = Field(None, description="Only when Steam reports it")
    patternTemplate: int | None = Field(None, description="Only when Steam reports it")
    inspectLink: str | None = None
    marketUrl: str | None = None


class CategoryCount(BaseModel):
    assets: int = 0
    quantity: int = 0


class InventorySummary(BaseModel):
    uniqueAssets: int = Field(description="Number of distinct asset IDs")
    totalQuantity: int = Field(description="Sum of the quantities of those assets")
    undescribedAssets: int = Field(description="Assets Steam sent without metadata")
    categories: dict[Category, CategoryCount]


class InventoryProblem(BaseModel):
    code: str
    message: str
    retryAfter: int | None = None


class InventoryResponse(BaseModel):
    source: Literal["steam-community"] = "steam-community"
    steamId: str
    status: Literal["complete", "partial"] = Field(
        description="partial: retrieval stopped before Steam's last page"
    )
    partialReason: str | None = None
    truncated: bool = Field(
        False,
        description=(
            "True when this server capped a complete upstream inventory on "
            "purpose (item or page limit); the reported total is still Steam's"
        ),
    )
    stale: bool = Field(description="Cached data that is due for a refresh")
    syncedAt: str
    refreshAvailableIn: int = Field(description="Seconds until a refresh is accepted")
    reportedCount: int | None = Field(
        None, description="Steam's own total, including items it does not list"
    )
    hiddenCount: int = Field(
        0, description="Items Steam counts but does not list publicly"
    )
    lastError: InventoryProblem | None = Field(
        None, description="Why the latest refresh failed, when older data is returned"
    )
    summary: InventorySummary
    items: list[InventoryItem]


class InventoryErrorResponse(BaseModel):
    detail: str
    code: str
    retryAfter: int | None = None

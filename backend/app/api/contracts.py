from datetime import datetime
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class Preferences(BaseModel):
    model_config = ConfigDict(extra="forbid")
    theme: Literal["system", "dark", "light"] = "system"
    sync_alerts: bool = True


class Profile(BaseModel):
    id: int
    nickname: str
    avatar: str
    steamId: str
    faceitId: str | None
    csrf: str
    settings: Preferences


class SessionInfo(BaseModel):
    user: Profile | None = None


class Stats(BaseModel):
    source: Literal["faceit"] = "faceit"
    elo: int | None = None
    level: int | None = None
    kd: float | None = None
    winRate: float | None = None
    hs: float | None = None
    matches: int | None = None


class Match(BaseModel):
    id: str
    map: str | None = None
    result: Literal["Victory", "Defeat"] | None = None
    status: str | None = None
    date: int | None = None
    score: dict[str, int] | None = None


class MatchPage(BaseModel):
    items: list[Match]
    nextOffset: int | None = None


class PlayerLine(BaseModel):
    id: str
    nickname: str
    map: str | None = None
    kills: int | None = None
    deaths: int | None = None
    assists: int | None = None
    kd: float | None = None


class MatchDetail(Match):
    players: list[PlayerLine] = Field(default_factory=list)


class SnapshotOut(BaseModel):
    elo: int
    date: datetime


class Notice(BaseModel):
    id: int
    title: str
    read: bool
    date: datetime


class CatalogItem(BaseModel):
    id: str
    name: str
    weapon: str
    image: str

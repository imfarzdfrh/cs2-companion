from typing import Annotated, Any
from pydantic import BaseModel, ConfigDict, Field

# Strict provider validation: FACEIT returns JSON numbers for these fields.
# Strings, floats and bools are rejected (whole player response becomes a
# 502) instead of being silently coerced into plausible-looking stats.
StrictElo = Annotated[int, Field(strict=True, ge=0, le=100000)]
StrictSkillLevel = Annotated[int, Field(strict=True, ge=0, le=10)]


class Game(BaseModel):
    skill_level: StrictSkillLevel | None = None
    faceit_elo: StrictElo | None = None


class Player(BaseModel):
    player_id: str
    nickname: str = ""
    games: dict[str, Game] = Field(default_factory=dict)
    model_config = ConfigDict(extra="ignore")


class Statistics(BaseModel):
    lifetime: dict[str, Any] = Field(default_factory=dict)
    segments: list[dict] = Field(default_factory=list)


class HistoryItem(BaseModel):
    match_id: str
    finished_at: int | None = None
    status: str | None = None
    results: dict = Field(default_factory=dict)
    teams: dict = Field(default_factory=dict)


class History(BaseModel):
    items: list[HistoryItem] = Field(default_factory=list)

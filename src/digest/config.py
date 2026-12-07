"""Configuration models, loaded from the YAML files in config/."""

from __future__ import annotations

import re
from datetime import time
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator

Category = Literal["lab", "industry", "media", "adoption"]
CATEGORIES: tuple[str, ...] = ("lab", "industry", "media", "adoption")


class Profile(BaseModel):
    description: str
    interests: list[str] = Field(default_factory=list)
    language: str = "en"


class Source(BaseModel):
    id: str
    name: str
    category: Category
    type: Literal["rss", "html_index", "github_releases"]
    url: str | None = None
    repo: str | None = None
    enabled: bool = True
    include: list[str] = Field(default_factory=list)
    title_exclude: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    # RSS only: drop an entry when ALL of its categories are in this list.
    exclude_if_only_categories: list[str] = Field(default_factory=list)
    include_prereleases: bool = False

    @model_validator(mode="after")
    def _check(self) -> "Source":
        if self.type in ("rss", "html_index") and not self.url:
            raise ValueError(f"source {self.id}: `url` is required for type {self.type}")
        if self.type == "html_index" and not self.include:
            raise ValueError(f"source {self.id}: `include` patterns are required for html_index")
        if self.type == "github_releases" and not self.repo:
            raise ValueError(f"source {self.id}: `repo` is required for github_releases")
        for pattern in [*self.include, *self.title_exclude, *self.keywords]:
            re.compile(pattern)
        return self


class SignalConfig(BaseModel):
    category_weights: dict[str, float] = Field(
        default_factory=lambda: {"lab": 1.0, "industry": 1.0, "media": 0.8, "adoption": 1.0}
    )
    decay_per_week: float = 0.7
    diversity_bonus: float = 0.5
    scale: float = 2.0


class Weights(BaseModel):
    signal: float = 0.45
    importance: float = 0.45
    interest: float = 0.10


class Selection(BaseModel):
    deep_read: int = 20
    min_final_score: float = 0.35
    max_must_read: int = 3
    max_worth_knowing: int = 5
    max_frameworks: int = 3


class Models(BaseModel):
    fast: str = "claude-haiku-5-5"
    strong: str = "claude-sonnet-5-5"


class Limits(BaseModel):
    article_chars: int = 8000
    release_chars: int = 12000
    evidence_chars: int = 4000
    html_index_max_items: int = 30


class Scoring(BaseModel):
    window_days: int = 7
    history_weeks: int = 12
    signal: SignalConfig = Field(default_factory=SignalConfig)
    weights: Weights = Field(default_factory=Weights)
    selection: Selection = Field(default_factory=Selection)
    models: Models = Field(default_factory=Models)
    limits: Limits = Field(default_factory=Limits)


WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


class Delivery(BaseModel):
    method: Literal["smtp", "resend", "none"] = "smtp"
    timezone: str = "UTC"
    weekday: str = "friday"
    time: str = "18:45"
    window_hours: float = 24
    subject_prefix: str = "AI Weekly Digest"

    @field_validator("weekday")
    @classmethod
    def _weekday(cls, v: str) -> str:
        v = v.lower()
        if v not in WEEKDAYS:
            raise ValueError(f"weekday must be one of {WEEKDAYS}")
        return v

    @field_validator("time")
    @classmethod
    def _time(cls, v: str) -> str:
        time.fromisoformat(v)
        return v

    @property
    def weekday_index(self) -> int:
        return WEEKDAYS.index(self.weekday)

    @property
    def local_time(self) -> time:
        return time.fromisoformat(self.time)


class Config(BaseModel):
    profile: Profile
    sources: list[Source]
    scoring: Scoring
    delivery: Delivery

    @property
    def enabled_sources(self) -> list[Source]:
        return [s for s in self.sources if s.enabled]

    def source(self, source_id: str) -> Source | None:
        return next((s for s in self.sources if s.id == source_id), None)


def _read(path: Path) -> dict:
    with path.open(encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def load_config(config_dir: str | Path = "config") -> Config:
    d = Path(config_dir)
    sources = _read(d / "sources.yaml").get("sources", [])
    ids = [s.get("id") for s in sources]
    dupes = {i for i in ids if ids.count(i) > 1}
    if dupes:
        raise ValueError(f"duplicate source ids: {sorted(dupes)}")
    return Config(
        profile=Profile(**_read(d / "profile.yaml")),
        sources=[Source(**s) for s in sources],
        scoring=Scoring(**_read(d / "scoring.yaml")),
        delivery=Delivery(**_read(d / "delivery.yaml")),
    )

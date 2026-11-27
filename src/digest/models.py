"""Plain data types passed between pipeline stages."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class Article:
    """One post / newsletter issue / release collected from a source."""

    source_id: str
    source_name: str
    category: str
    title: str
    url: str
    published: datetime | None
    text: str
    links: list[str] = field(default_factory=list)
    kind: str = "post"  # "post" | "release"
    repo: str | None = None  # for releases


@dataclass
class Mention:
    """A concrete thing (paper, model, method, tool, course) an article discusses."""

    name: str
    type: str
    description: str
    source_id: str
    category: str
    article_url: str
    article_title: str
    date: str  # ISO date of the article
    url: str | None = None
    arxiv_id: str | None = None
    is_primary: bool = False  # the article itself is the primary announcement


@dataclass
class Evidence:
    """Result of verifying a story's primary URL."""

    url: str
    ok: bool
    title: str = ""
    text: str = ""
    kind: str = "page"  # "arxiv" | "page"
    reason: str = ""


@dataclass
class Candidate:
    """A story being considered for this week's digest."""

    story_id: str
    name: str
    type: str
    description: str
    sources: list[dict]
    signal: float
    importance: float = 0.0
    interest: float = 0.0
    is_technical: bool = True
    final: float = 0.0
    evidence: Evidence | None = None
    decision: str = ""  # must_read | worth_knowing | skip | below_threshold | unverified | ...
    reason: str = ""


@dataclass
class DigestItem:
    story_id: str
    section: str  # must_read | worth_knowing
    title: str
    url: str
    type: str
    tags: list[str]
    summary: str
    why: str = ""
    # Where it was discussed: [{"name", "title", "url", "date"}], newest first.
    discussed_in: list[dict] = field(default_factory=list)

    @property
    def host(self) -> str:
        from .http import display_host

        return display_host(self.url)


@dataclass
class FrameworkUpdate:
    name: str
    url: str
    versions: list[str]
    bullets: list[str]


@dataclass
class Digest:
    date: str
    period_start: str
    period_end: str
    headline: str
    items: list[DigestItem]
    frameworks: list[FrameworkUpdate]
    candidates: list[Candidate]
    stats: dict

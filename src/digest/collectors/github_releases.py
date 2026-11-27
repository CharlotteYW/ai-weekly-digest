"""GitHub releases of frameworks (adoption signal)."""

from __future__ import annotations

import re
from datetime import datetime

import httpx

from ..config import Source
from ..http import get, github_headers
from ..models import Article

_URL_RE = re.compile(r"https?://[^\s)\]>\"']+")


PER_PAGE = 30


def _published(rel: dict) -> datetime | None:
    value = rel.get("published_at")
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None


def collect(
    source: Source,
    client: httpx.Client,
    since: datetime,
    until: datetime,
    *,
    text_limit: int,
    info: dict | None = None,
) -> list[Article]:
    info = info if info is not None else {}
    url = f"https://api.github.com/repos/{source.repo}/releases?per_page={PER_PAGE}"
    resp = get(client, url, headers=github_headers())
    resp.raise_for_status()
    releases = resp.json()
    dates = [d for d in (_published(r) for r in releases) if d]
    info["oldest"] = min(dates) if dates else None
    info["truncated"] = len(releases) >= PER_PAGE and bool(dates) and min(dates) > since
    in_window = 0
    articles: list[Article] = []
    for rel in releases:
        if rel.get("draft"):
            continue
        published = _published(rel)
        if published is None or not (since <= published <= until):
            continue
        in_window += 1
        if rel.get("prerelease") and not source.include_prereleases:
            continue
        body = rel.get("body") or ""
        tag = rel.get("tag_name") or ""
        name = (rel.get("name") or "").strip()
        articles.append(
            Article(
                source_id=source.id,
                source_name=source.name,
                category=source.category,
                title=f"{source.repo} {tag}" + (f": {name}" if name and name != tag else ""),
                url=rel.get("html_url") or f"https://github.com/{source.repo}/releases/tag/{tag}",
                published=published,
                text=body[:text_limit],
                links=list(dict.fromkeys(_URL_RE.findall(body))),
                kind="release",
                repo=source.repo,
            )
        )
    info["in_window"] = in_window
    return articles

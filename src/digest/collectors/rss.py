"""RSS / Atom feeds."""

from __future__ import annotations

import calendar
import re
from datetime import datetime, timezone

import feedparser
import httpx

from ..config import Source
from ..http import extract_links, get, html_to_text
from ..models import Article


def _entry_date(entry) -> datetime | None:
    for key in ("published_parsed", "updated_parsed", "created_parsed"):
        value = entry.get(key)
        if value:
            return datetime.fromtimestamp(calendar.timegm(value), tz=timezone.utc)
    return None


def _entry_html(entry) -> str:
    content = entry.get("content")
    if content:
        return max((c.get("value", "") for c in content), key=len)
    return entry.get("summary", "") or entry.get("description", "")


def entry_categories(entry) -> list[str]:
    return [t.get("term", "").strip() for t in entry.get("tags", []) if t.get("term")]


def passes_category_filter(source: Source, categories: list[str]) -> bool:
    """Drop an entry only if it has categories and ALL of them are in the exclude list."""
    if not source.exclude_if_only_categories or not categories:
        return True
    excluded = {c.lower() for c in source.exclude_if_only_categories}
    return not all(c.lower() in excluded for c in categories)


def passes_filters(source: Source, title: str, text: str) -> bool:
    if any(re.search(p, title, re.IGNORECASE) for p in source.title_exclude):
        return False
    if source.keywords:
        haystack = f"{title}\n{text[:2000]}"
        return any(re.search(p, haystack, re.IGNORECASE) for p in source.keywords)
    return True


def collect(
    source: Source,
    client: httpx.Client,
    since: datetime,
    until: datetime,
    *,
    text_limit: int,
    info: dict | None = None,
) -> list[Article]:
    """`info` (optional) receives: in_window (before filters), oldest, truncated."""
    info = info if info is not None else {}
    resp = get(client, source.url)
    resp.raise_for_status()
    feed = feedparser.parse(resp.content)
    if feed.bozo and not feed.entries:
        raise ValueError(f"could not parse feed: {feed.bozo_exception}")

    dates = [d for d in (_entry_date(e) for e in feed.entries) if d]
    oldest = min(dates) if dates else None
    info["oldest"] = oldest
    # Every entry in the feed is newer than the window start: older items in the
    # window may have been cut off by the feed's length limit.
    info["truncated"] = bool(oldest and oldest > since)

    articles: list[Article] = []
    in_window = 0
    for entry in feed.entries:
        published = _entry_date(entry)
        if published is None or not (since <= published <= until):
            continue
        in_window += 1
        if not passes_category_filter(source, entry_categories(entry)):
            continue
        link = entry.get("link") or ""
        title = (entry.get("title") or "").strip()
        html = _entry_html(entry)
        text = html_to_text(html) if html else ""
        if not passes_filters(source, title, text):
            continue
        articles.append(
            Article(
                source_id=source.id,
                source_name=source.name,
                category=source.category,
                title=title,
                url=link,
                published=published,
                text=text[:text_limit],
                links=extract_links(html, link) if html else [],
            )
        )
    info["in_window"] = in_window
    return articles

"""Listing pages without a feed (e.g. anthropic.com/news).

New posts are links on the listing page that match the source's `include`
patterns and have not been seen before. Each new post is fetched to read its
title, date and text. On the very first run for a source, posts without a
readable date are recorded as seen but not emitted, so the first digest is not
flooded with the whole archive.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone

import httpx
from bs4 import BeautifulSoup

from ..config import Source
from ..http import extract_links, get, html_to_text, page_title
from ..models import Article
from .rss import passes_filters

log = logging.getLogger(__name__)


def _parse_dt(value: str) -> datetime | None:
    value = value.strip()
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        try:
            dt = datetime.strptime(value[:10], "%Y-%m-%d")
        except ValueError:
            return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def published_date(html: str) -> datetime | None:
    soup = BeautifulSoup(html, "html.parser")
    for attrs in (
        {"property": "article:published_time"},
        {"name": "article:published_time"},
        {"property": "og:published_time"},
        {"name": "date"},
        {"itemprop": "datePublished"},
    ):
        tag = soup.find("meta", attrs=attrs)
        if tag and tag.get("content"):
            dt = _parse_dt(tag["content"])
            if dt:
                return dt
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
        except (json.JSONDecodeError, TypeError):
            continue
        for obj in data if isinstance(data, list) else [data]:
            if isinstance(obj, dict) and obj.get("datePublished"):
                dt = _parse_dt(str(obj["datePublished"]))
                if dt:
                    return dt
    t = soup.find("time", attrs={"datetime": True})
    if t:
        return _parse_dt(t["datetime"])
    return None


def collect(
    source: Source,
    client: httpx.Client,
    since: datetime,
    until: datetime,
    *,
    seen: dict[str, list[str]],
    text_limit: int,
    max_items: int,
) -> list[Article]:
    resp = get(client, source.url)
    resp.raise_for_status()
    patterns = [re.compile(p) for p in source.include]
    links = [u.split("?")[0].rstrip("/") for u in extract_links(resp.text, str(resp.url))]
    candidates: list[str] = []
    for url in links:
        if url == source.url.rstrip("/"):
            continue
        if any(p.search(url) for p in patterns) and url not in candidates:
            candidates.append(url)
    candidates = candidates[:max_items]

    already = set(seen.get(source.id, []))
    first_run = source.id not in seen
    articles: list[Article] = []
    for url in candidates:
        if url in already:
            continue
        already.add(url)
        try:
            page = get(client, url)
            page.raise_for_status()
        except Exception as exc:  # noqa: BLE001 - one bad post must not kill the source
            log.warning("%s: could not fetch %s: %s", source.id, url, exc)
            continue
        published = published_date(page.text)
        if published is None:
            if first_run:
                continue  # baseline: unknown age, assume old
            published = until  # newly appeared since last run
        if not (since <= published <= until):
            continue
        title = page_title(page.text)
        text = html_to_text(page.text)
        if not passes_filters(source, title, text):
            continue
        articles.append(
            Article(
                source_id=source.id,
                source_name=source.name,
                category=source.category,
                title=title,
                url=url,
                published=published,
                text=text[:text_limit],
                links=extract_links(page.text, url),
            )
        )
    seen[source.id] = sorted(already)
    return articles

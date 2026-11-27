"""Collect articles from every enabled source."""

from __future__ import annotations

import logging
from datetime import datetime

import httpx

from ..config import Config, Source
from ..models import Article
from . import github_releases, html_index, rss

log = logging.getLogger(__name__)


def collect_source(
    source: Source,
    config: Config,
    client: httpx.Client,
    since: datetime,
    until: datetime,
    seen: dict[str, list[str]],
    info: dict | None = None,
) -> list[Article]:
    """`info` (optional) receives per-source details: in_window (before filters),
    oldest entry date, and whether the feed looks truncated."""
    limits = config.scoring.limits
    if source.type == "rss":
        return rss.collect(source, client, since, until, text_limit=limits.article_chars, info=info)
    if source.type == "html_index":
        return html_index.collect(
            source,
            client,
            since,
            until,
            seen=seen,
            text_limit=limits.article_chars,
            max_items=limits.html_index_max_items,
        )
    if source.type == "github_releases":
        return github_releases.collect(
            source, client, since, until, text_limit=limits.release_chars, info=info
        )
    raise ValueError(f"unknown source type {source.type}")


def truncation_warning(source: Source, info: dict) -> str | None:
    if not info.get("truncated"):
        return None
    oldest = info.get("oldest")
    when = f"{oldest:%Y-%m-%d}" if oldest else "?"
    return (
        f"{source.id}: the feed's oldest entry ({when}) is inside the time window, "
        "so older items may have been cut off by the feed's length limit"
    )


def collect_all(
    config: Config,
    client: httpx.Client,
    since: datetime,
    until: datetime,
    seen: dict[str, list[str]],
) -> tuple[list[Article], dict[str, str], dict[str, int], dict[str, str]]:
    """Returns (articles, errors, article count, warnings), the last three by source id."""
    articles: list[Article] = []
    errors: dict[str, str] = {}
    counts: dict[str, int] = {}
    warnings: dict[str, str] = {}
    for source in config.enabled_sources:
        info: dict = {}
        try:
            got = collect_source(source, config, client, since, until, seen, info)
        except Exception as exc:  # noqa: BLE001 - a broken source must not stop the run
            log.warning("source %s failed: %s", source.id, exc)
            errors[source.id] = f"{type(exc).__name__}: {exc}"
            continue
        counts[source.id] = len(got)
        articles.extend(got)
        warning = truncation_warning(source, info)
        if warning:
            warnings[source.id] = warning
            log.warning(warning)
        log.info("source %-22s %3d articles", source.id, len(got))
    return articles, errors, counts, warnings

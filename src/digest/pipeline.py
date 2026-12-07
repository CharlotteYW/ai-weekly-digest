"""Runs the whole weekly pipeline. See DESIGN.md §4."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from . import deliver, render
from .cluster import attach_mentions, llm_merge
from .collectors import collect_all
from .config import Config
from .extract import extract_mentions
from .llm import LLM
from .models import Candidate, Digest
from .releases import summarize_releases
from .schedule import digest_date, is_due
from .scoring import finalize, rate, signal_score
from .state import State
from .verify import verify_story
from .write import write_digest

log = logging.getLogger(__name__)


@dataclass
class RunResult:
    status: str  # "sent" | "built" | "skipped"
    message: str
    digest: Digest | None = None
    archive_path: Path | None = None
    html: str = ""


def run(
    config: Config,
    *,
    llm: LLM,
    client: httpx.Client,
    now_utc: datetime,
    state_dir: Path,
    digests_dir: Path,
    preview_dir: Path,
    dry_run: bool = False,
    force: bool = False,
    respect_schedule: bool = False,
) -> RunResult:
    cfg_d = config.delivery
    if respect_schedule and not is_due(cfg_d, now_utc):
        return RunResult("skipped", f"not due yet ({cfg_d.weekday} {cfg_d.time} {cfg_d.timezone})")

    day = digest_date(cfg_d, now_utc, scheduled=respect_schedule)
    archive_path = digests_dir / f"{day.isoformat()}.md"
    if archive_path.exists() and not force and not dry_run:
        return RunResult("skipped", f"{archive_path} already exists (use --force to rebuild)")

    if not dry_run and cfg_d.method != "none":
        missing = deliver.missing_settings(cfg_d)
        if missing:
            raise deliver.DeliveryError(f"email is not configured, missing secrets: {', '.join(missing)}")

    sc = config.scoring
    until = now_utc
    since = now_utc - timedelta(days=sc.window_days)
    state = State.load(state_dir)
    stats: dict = {"window": f"{since:%Y-%m-%d %H:%M} → {until:%Y-%m-%d %H:%M} UTC"}

    # ① collect
    articles, errors, counts, warnings = collect_all(config, client, since, until, state.seen_urls)
    stats["articles"] = len(articles)
    stats["articles_by_source"] = counts
    if errors:
        stats["source_errors"] = errors
    if warnings:
        stats["source_warnings"] = warnings
    releases = [a for a in articles if a.kind == "release"]

    # ② extract  ③ cluster
    mentions = extract_mentions(articles, config, llm)
    stats["mentions"] = len(mentions)
    touched = attach_mentions(state.stories, mentions)
    touched = llm_merge(state.stories, touched, config, llm)
    stats["stories_touched"] = len(touched)

    # ④ signal
    today = until.date()
    candidates: list[Candidate] = []
    already_sent = 0
    for sid in sorted(touched):
        story = state.stories[sid]
        if state.is_sent(story):
            already_sent += 1
            continue
        signal, breakdown = signal_score(story, today, config)
        candidates.append(
            Candidate(
                story_id=sid,
                name=story["name"],
                type=story["type"],
                description=story.get("description", ""),
                sources=breakdown,
                signal=signal,
            )
        )
    stats["already_sent_skipped"] = already_sent
    stats["candidates"] = len(candidates)

    # ⑤ rate  ⑥ score
    rate(candidates, config, llm)
    finalize(candidates, config)
    eligible: list[Candidate] = []
    for c in candidates:
        if not c.is_technical:
            c.decision = "non_technical"
        elif c.final < sc.selection.min_final_score:
            c.decision = "below_threshold"
        else:
            eligible.append(c)
    stats["eligible"] = len(eligible)

    # ⑦ verify: walk down the ranking until `deep_read` candidates are verified,
    # so unverifiable ones don't use up the strong model's reading slots.
    verified: list[Candidate] = []
    max_attempts = 2 * sc.selection.deep_read
    attempts = 0
    for c in eligible:
        if len(verified) >= sc.selection.deep_read or attempts >= max_attempts:
            c.decision = "not_read"
            continue
        attempts += 1
        c.evidence = verify_story(state.stories[c.story_id], client, config)
        if c.evidence.ok:
            verified.append(c)
        else:
            c.decision, c.reason = "unverified", c.evidence.reason
    stats["verified"] = len(verified)
    stats["verify_attempts"] = attempts

    # ⑧ write
    headline, items = write_digest(verified, config, llm) if verified else ("", [])
    frameworks = summarize_releases(releases, config, llm)
    stats["items"] = len(items)
    stats["frameworks"] = len(frameworks)
    stats["llm_usage"] = {m: dict(u) for m, u in llm.usage.items()}

    tz = ZoneInfo(cfg_d.timezone)
    digest = Digest(
        date=day.isoformat(),
        period_start=since.astimezone(tz).date().isoformat(),
        period_end=day.isoformat(),
        headline=headline,
        items=items,
        frameworks=frameworks,
        candidates=candidates,
        stats=stats,
    )
    lang = config.profile.language
    html = render.render_html(digest, lang)
    text = render.render_text(digest, lang)
    archive = render.render_archive(digest, lang)
    subject = render.subject(cfg_d.subject_prefix, digest)

    if dry_run:
        preview_dir.mkdir(parents=True, exist_ok=True)
        (preview_dir / f"{day}.html").write_text(html, encoding="utf-8")
        (preview_dir / f"{day}.md").write_text(archive, encoding="utf-8")
        return RunResult("built", f"dry run: preview written to {preview_dir}/", digest, preview_dir / f"{day}.md", html)

    # ⑨ dedup bookkeeping  ⑩ deliver
    deliver.send(cfg_d, subject, html, text)
    for item in items:
        state.mark_sent(state.stories[item.story_id], item.url, day)
    stats["pruned_stories"] = state.prune(today, sc.history_weeks)
    state.save(state_dir)
    digests_dir.mkdir(parents=True, exist_ok=True)
    archive_path.write_text(archive, encoding="utf-8")
    status = "sent" if cfg_d.method != "none" else "built"
    return RunResult(status, f"{len(items)} items, {len(frameworks)} framework updates", digest, archive_path, html)

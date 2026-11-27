"""Stage ⑧: the strong model applies the absolute bar and writes the digest."""

from __future__ import annotations

import logging

from .config import Config
from .http import clean_url
from .llm import LLM
from .models import Candidate, DigestItem

log = logging.getLogger(__name__)

LANGUAGE_HINTS = {
    "en": "English",
    "zh": "Simplified Chinese, keeping technical terms (model, method, paper, library names, "
    "and established jargon such as 'KV cache' or 'reranker') in English",
}


def language_instruction(code: str) -> str:
    return LANGUAGE_HINTS.get(code, f"the language with code '{code}'")


SYSTEM = """You are the editor of a weekly digest for an ML engineer. The digest tells them which
frontier methods, models, papers, tools and courses the AI/ML industry is seriously discussing,
so they can design better ML systems and are never the last to hear about something important.

You receive pre-ranked candidates. For each you get: how many independent sources discussed it
(across weeks), model ratings, and EVIDENCE fetched from its primary page. Decide for each one:
- "must_read": a top development of the week the reader should spend time on (at most {max_must}).
- "worth_knowing": worth a line (at most {max_worth}).
- "skip": everything else.

The bar is ABSOLUTE, not relative: ask "if the reader only read a handful of things this week,
does this deserve a place?" A quiet week may have very few items, or none. Never pad.
Prefer things with broad, cross-source discussion; prefer methods and models over product news;
skip funding, IPOs, policy, partnerships and marketing.

Verification: set matches_evidence=false if the evidence page is not actually about this item
(wrong paper, unrelated page, error page). Such items are dropped. For courses, the official
course page existing is enough.

Write in {language}. Use ONLY facts supported by the evidence or the source titles; never invent
numbers, authors or claims. Do not include URLs in the text.
- title: short display title (official name).
- summary: must_read → 2–3 sentences (what it is + core idea/method);
           worth_knowing → 1 sentence.
- why: must_read only → 1 sentence on why it matters for building/designing ML systems.
- tags: 1–3 short topic tags (e.g. "agents", "recsys", "inference", "training", "fraud").
- headline: ONE sentence summarizing the week; if nothing clears the bar, say the week was quiet."""

SCHEMA = {
    "type": "object",
    "properties": {
        "headline": {"type": "string"},
        "decisions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "section": {"type": "string", "enum": ["must_read", "worth_knowing", "skip"]},
                    "matches_evidence": {"type": "boolean"},
                    "title": {"type": "string"},
                    "summary": {"type": "string"},
                    "why": {"type": "string"},
                    "tags": {"type": "array", "items": {"type": "string"}},
                    "reason": {"type": "string", "description": "short reason, especially for skips"},
                },
                "required": ["id", "section", "matches_evidence", "title", "summary", "why", "tags", "reason"],
            },
        },
    },
    "required": ["headline", "decisions"],
}


def _render_candidate(c: Candidate) -> str:
    srcs = "\n".join(
        f"    - {s['date']} {s['source_id']} ({s['category']}): {s['article_title']}" for s in c.sources[:8]
    )
    ev = c.evidence
    assert ev is not None
    return (
        f'<candidate id="{c.story_id}">\n'
        f"type: {c.type}\nname: {c.name}\ndescription: {c.description}\n"
        f"independent sources: {len(c.sources)} | signal={c.signal:.2f} importance={c.importance:.0f} "
        f"interest={c.interest:.0f}\ndiscussed in:\n{srcs}\n"
        f"EVIDENCE ({ev.kind}) title: {ev.title}\n{ev.text}\n</candidate>"
    )


def discussed_in(c: Candidate, primary_url: str, config: Config, limit: int = 4) -> list[dict]:
    """The articles that discussed this item (one per source, newest first),
    leaving out the primary page itself."""
    out: list[dict] = []
    for s in c.sources:  # already one entry per source, newest first
        url = clean_url(s.get("article_url") or "")
        if not url or url.rstrip("/") == primary_url.rstrip("/"):
            continue
        source = config.source(s["source_id"])
        out.append(
            {
                "name": source.name if source else s["source_id"],
                "title": s.get("article_title") or "",
                "url": url,
                "date": s.get("date") or "",
            }
        )
    return out[:limit]


def write_digest(candidates: list[Candidate], config: Config, llm: LLM) -> tuple[str, list[DigestItem]]:
    sel = config.scoring.selection
    if not candidates:
        return "", []
    system = SYSTEM.format(
        max_must=sel.max_must_read,
        max_worth=sel.max_worth_knowing,
        language=language_instruction(config.profile.language),
    )
    prompt = (
        f"Reader: {config.profile.description.strip()}\n"
        f"Interests (soft preference only): {'; '.join(config.profile.interests)}\n\n"
        + "\n\n".join(_render_candidate(c) for c in candidates)
    )
    result = llm.structured(
        model=config.scoring.models.strong,
        system=system,
        prompt=prompt,
        tool_name="report_digest",
        schema=SCHEMA,
        max_tokens=8000,
    )

    by_id = {c.story_id: c for c in candidates}
    items: list[DigestItem] = []
    counts = {"must_read": 0, "worth_knowing": 0}
    limits = {"must_read": sel.max_must_read, "worth_knowing": sel.max_worth_knowing}
    decided: set[str] = set()
    # walk decisions in score order so caps keep the best-ranked ones
    decisions = sorted(
        (d for d in result.get("decisions", []) if d.get("id") in by_id),
        key=lambda d: by_id[d["id"]].final,
        reverse=True,
    )
    for d in decisions:
        c = by_id[d["id"]]
        if c.story_id in decided:
            continue
        decided.add(c.story_id)
        section = str(d.get("section") or "skip").strip().lower()
        c.reason = d.get("reason", "")
        if not d.get("matches_evidence", False):
            c.decision, c.reason = "unverified", c.reason or "evidence does not match"
            continue
        if section not in counts:
            c.decision = "skip"
            continue
        if counts[section] >= limits[section]:
            if section == "must_read" and counts["worth_knowing"] < limits["worth_knowing"]:
                section = "worth_knowing"
            else:
                c.decision, c.reason = "skip", "section full"
                continue
        counts[section] += 1
        c.decision = section
        url = clean_url(c.evidence.url)
        items.append(
            DigestItem(
                story_id=c.story_id,
                section=section,
                title=(d.get("title") or c.name).strip(),
                url=url,
                type=c.type,
                tags=[t for t in d.get("tags", [])][:3],
                summary=(d.get("summary") or "").strip(),
                why=(d.get("why") or "").strip() if section == "must_read" else "",
                discussed_in=discussed_in(c, url, config),
            )
        )
    for c in candidates:
        if c.story_id not in decided:
            c.decision, c.reason = "skip", "no decision returned"
    order = {"must_read": 0, "worth_knowing": 1}
    items.sort(key=lambda i: (order[i.section], -by_id[i.story_id].final))
    return (result.get("headline") or "").strip(), items

"""Stages ④–⑥: cross-source signal, LLM rating, final score."""

from __future__ import annotations

import logging
import math
from datetime import date

from .config import Config
from .llm import LLM
from .models import Candidate

log = logging.getLogger(__name__)


def signal_score(story: dict, today: date, config: Config) -> tuple[float, list[dict]]:
    """Returns (signal in 0..1, per-source breakdown). Each source counts once."""
    sc = config.scoring.signal
    latest: dict[str, dict] = {}
    for m in story["mentions"]:
        if not m.get("date"):
            continue
        cur = latest.get(m["source_id"])
        if cur is None or m["date"] > cur["date"]:
            latest[m["source_id"]] = m
    raw = 0.0
    categories: set[str] = set()
    breakdown: list[dict] = []
    for source_id, m in latest.items():
        weeks = max(0, (today - date.fromisoformat(m["date"])).days // 7)
        if weeks > config.scoring.history_weeks:
            continue
        w = sc.category_weights.get(m["category"], 1.0) * (sc.decay_per_week ** weeks)
        raw += w
        categories.add(m["category"])
        breakdown.append(
            {
                "source_id": source_id,
                "category": m["category"],
                "date": m["date"],
                "article_title": m["article_title"],
                "article_url": m["article_url"],
                "weight": round(w, 3),
            }
        )
    if categories:
        raw *= 1 + sc.diversity_bonus * (len(categories) - 1)
    breakdown.sort(key=lambda b: b["date"], reverse=True)
    return 1 - math.exp(-raw / sc.scale), breakdown


RATE_SYSTEM = """You help an ML engineer decide which AI/ML developments are worth their time.
Rate each item:
- importance (0-10): how likely it is to change how practitioners build or design ML/AI systems:
  frontier models, new methods, architectures, training/inference techniques, influential papers,
  widely adopted tools, landmark courses. Incremental or niche items score low.
- interest (0-10): match with the reader's interests (a soft preference only).
- is_technical: false for funding, IPOs, partnerships, policy, pricing, hiring, marketing or
  generic product news that carries no new method or model.
Judge only from the information given; do not invent facts."""

RATE_SCHEMA = {
    "type": "object",
    "properties": {
        "ratings": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "importance": {"type": "number"},
                    "interest": {"type": "number"},
                    "is_technical": {"type": "boolean"},
                },
                "required": ["id", "importance", "interest", "is_technical"],
            },
        }
    },
    "required": ["ratings"],
}


def _clamp(x, lo=0.0, hi=10.0) -> float:
    try:
        return max(lo, min(hi, float(x)))
    except (TypeError, ValueError):
        return 0.0


def rate(candidates: list[Candidate], config: Config, llm: LLM, batch_size: int = 40) -> None:
    profile = config.profile
    header = f"Reader: {profile.description.strip()}\nInterests: {'; '.join(profile.interests)}\n\nItems:\n"
    for start in range(0, len(candidates), batch_size):
        batch = candidates[start : start + batch_size]
        lines = []
        for c in batch:
            where = "; ".join(f"{s['source_id']} ({s['category']}): {s['article_title']}" for s in c.sources[:6])
            lines.append(f"- id={c.story_id} | {c.type} | {c.name} | {c.description[:300]} | discussed in: {where}")
        try:
            result = llm.structured(
                model=config.scoring.models.fast,
                system=RATE_SYSTEM,
                prompt=header + "\n".join(lines),
                tool_name="report_ratings",
                schema=RATE_SCHEMA,
                max_tokens=4000,
            )
        except Exception as exc:  # noqa: BLE001
            log.warning("rating failed for %d candidates: %s", len(batch), exc)
            continue
        by_id = {r.get("id"): r for r in result.get("ratings", [])}
        for c in batch:
            r = by_id.get(c.story_id)
            if r:
                c.importance = _clamp(r.get("importance"))
                c.interest = _clamp(r.get("interest"))
                c.is_technical = bool(r.get("is_technical", True))


def finalize(candidates: list[Candidate], config: Config) -> None:
    w = config.scoring.weights
    for c in candidates:
        c.final = round(w.signal * c.signal + w.importance * c.importance / 10 + w.interest * c.interest / 10, 4)
    candidates.sort(key=lambda c: c.final, reverse=True)

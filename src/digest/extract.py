"""Stage ②: list the concrete things each article discusses."""

from __future__ import annotations

import logging
import re

from .config import Config
from .llm import LLM
from .models import Article, Mention

log = logging.getLogger(__name__)

ITEM_TYPES = ["paper", "model", "method", "tool", "course"]
ARXIV_RE = re.compile(r"arxiv\.org/(?:abs|pdf|html)/(\d{4}\.\d{4,5})(?:v\d+)?", re.IGNORECASE)
ARXIV_ID_RE = re.compile(r"^\d{4}\.\d{4,5}$")
MAX_LINKS = 80
BATCH_CHARS = 45_000

SYSTEM = """You read posts from AI labs, engineering blogs, newsletters and framework release notes.
For each article, list the SPECIFIC, NAMED technical things it substantively discusses:
- paper: a research paper or technical report
- model: a specific model or model family release
- method: a named technique / architecture / algorithm (e.g. "speculative decoding", "HSTU")
- tool: a named library, framework, protocol, benchmark or open-source system
- course: a named course or lecture series

Rules:
- Only things the article actually discusses, not links in passing (navigation, "related posts", ads).
- Skip generic topics ("LLMs", "AI agents", "fraud detection"), companies, people, funding,
  IPOs, policy, pricing and opinion pieces without a concrete artifact.
- For release notes, list only significant NEW features, newly supported models and new methods;
  ignore bug fixes and minor changes.
- At most 8 items per article; fewer is fine; zero is fine.
- `name`: the canonical name (paper title, model name, method name). Keep it short.
- `link`: index of the article's LINKS entry that points to the thing itself, -1 if the article
  itself is the thing's announcement/primary page, or null if neither.
- `is_primary`: true only if this article is the official announcement/primary source of the thing.
- `arxiv_id`: only if an arXiv id (like 2501.01234) is explicitly present, otherwise null."""

SCHEMA = {
    "type": "object",
    "properties": {
        "articles": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "index": {"type": "integer"},
                    "items": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "name": {"type": "string"},
                                "type": {"type": "string", "enum": ITEM_TYPES},
                                "description": {"type": "string", "description": "one sentence"},
                                "link": {"type": ["integer", "null"]},
                                "is_primary": {"type": "boolean"},
                                "arxiv_id": {"type": ["string", "null"]},
                            },
                            "required": ["name", "type", "description", "link", "is_primary", "arxiv_id"],
                        },
                    },
                },
                "required": ["index", "items"],
            },
        }
    },
    "required": ["articles"],
}


def _render(index: int, a: Article) -> str:
    links = "\n".join(f"[{i}] {u}" for i, u in enumerate(a.links[:MAX_LINKS]))
    return (
        f'<article index="{index}" source="{a.source_name}" category="{a.category}" kind="{a.kind}">\n'
        f"TITLE: {a.title}\nURL: {a.url}\n\n{a.text}\n\nLINKS:\n{links or '(none)'}\n</article>"
    )


def _batches(articles: list[Article]) -> list[list[tuple[int, Article]]]:
    batches: list[list[tuple[int, Article]]] = []
    current: list[tuple[int, Article]] = []
    size = 0
    for i, a in enumerate(articles):
        n = len(a.text) + 120 * min(len(a.links), MAX_LINKS) + 500
        if current and size + n > BATCH_CHARS:
            batches.append(current)
            current, size = [], 0
        current.append((i, a))
        size += n
    if current:
        batches.append(current)
    return batches


def arxiv_id_from_url(url: str | None) -> str | None:
    if not url:
        return None
    m = ARXIV_RE.search(url)
    return m.group(1) if m else None


def extract_mentions(articles: list[Article], config: Config, llm: LLM) -> list[Mention]:
    mentions: list[Mention] = []
    for batch in _batches(articles):
        prompt = "\n\n".join(_render(i, a) for i, a in batch)
        try:
            result = llm.structured(
                model=config.scoring.models.fast,
                system=SYSTEM,
                prompt=prompt,
                tool_name="report_items",
                schema=SCHEMA,
                max_tokens=8000,
            )
        except Exception as exc:  # noqa: BLE001 - skip one failed batch, keep the run going
            log.warning("extraction failed for a batch of %d articles: %s", len(batch), exc)
            continue
        by_index = {i: a for i, a in batch}
        for entry in result.get("articles") or []:
            if not isinstance(entry, dict):
                continue
            article = by_index.get(_as_int(entry.get("index")))
            if article is None:
                continue
            items = [it for it in (entry.get("items") or []) if isinstance(it, dict) and it.get("name")]
            for item in items[:8]:
                mentions.append(_to_mention(item, article))
    log.info("extracted %d mentions from %d articles", len(mentions), len(articles))
    return mentions


def _as_int(value) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        return int(value.strip())
    return None


def _to_mention(item: dict, a: Article) -> Mention:
    link = _as_int(item.get("link"))
    url: str | None = None
    if link == -1:
        url = a.url
    elif isinstance(link, int) and 0 <= link < min(len(a.links), MAX_LINKS):
        url = a.links[link]
    arxiv_id = item.get("arxiv_id")
    if not (isinstance(arxiv_id, str) and ARXIV_ID_RE.match(arxiv_id.strip())):
        arxiv_id = None
    arxiv_id = arxiv_id_from_url(url) or (arxiv_id.strip() if arxiv_id else None)
    raw_type = str(item.get("type") or "").strip().lower()
    item_type = raw_type if raw_type in ITEM_TYPES else "method"
    return Mention(
        name=str(item.get("name", "")).strip()[:200],
        type=item_type,
        description=str(item.get("description", "")).strip()[:400],
        source_id=a.source_id,
        category=a.category,
        article_url=a.url,
        article_title=a.title,
        date=(a.published.date().isoformat() if a.published else ""),
        url=url,
        arxiv_id=arxiv_id,
        is_primary=bool(item.get("is_primary")) and link == -1,
    )

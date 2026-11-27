"""Framework updates: short summaries of new features / models in this week's releases."""

from __future__ import annotations

import logging
from collections import defaultdict

from .config import Config
from .llm import LLM
from .models import Article, FrameworkUpdate
from .write import language_instruction

log = logging.getLogger(__name__)

SYSTEM = """You summarize framework release notes for an ML engineer.
For each framework, list at most 3 bullets covering ONLY significant new features, newly supported
models, new methods/optimizations, or notable breaking changes. Ignore bug fixes, docs, CI, minor
refactors and small tweaks. If a framework's releases contain nothing significant, set notable=false
and give no bullets. Each bullet is one short line. Write in {language}. Do not invent anything."""

SCHEMA = {
    "type": "object",
    "properties": {
        "frameworks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "notable": {"type": "boolean"},
                    "bullets": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["id", "notable", "bullets"],
            },
        }
    },
    "required": ["frameworks"],
}


def summarize_releases(releases: list[Article], config: Config, llm: LLM) -> list[FrameworkUpdate]:
    if not releases:
        return []
    by_source: dict[str, list[Article]] = defaultdict(list)
    for r in releases:
        by_source[r.source_id].append(r)
    per_fw = max(3000, config.scoring.limits.release_chars // max(1, len(by_source)))
    blocks = []
    for sid, rels in by_source.items():
        body = "\n\n".join(f"## {r.title}\n{r.text}" for r in rels)
        blocks.append(f'<framework id="{sid}" name="{rels[0].source_name}">\n{body[:per_fw]}\n</framework>')
    try:
        result = llm.structured(
            model=config.scoring.models.fast,
            system=SYSTEM.format(language=language_instruction(config.profile.language)),
            prompt="\n\n".join(blocks),
            tool_name="report_frameworks",
            schema=SCHEMA,
            max_tokens=3000,
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("release summary failed: %s", exc)
        return []

    updates: list[FrameworkUpdate] = []
    for fw in result.get("frameworks", []):
        rels = by_source.get(fw.get("id"))
        bullets = [b.strip() for b in fw.get("bullets", []) if b.strip()][:3]
        if not rels or not fw.get("notable") or not bullets:
            continue
        rels.sort(key=lambda r: r.published, reverse=True)
        updates.append(
            FrameworkUpdate(
                name=rels[0].source_name.replace(" releases", ""),
                url=rels[0].url,
                versions=[r.title.split(" ", 1)[1].split(":")[0] if " " in r.title else r.title for r in rels],
                bullets=bullets,
            )
        )
    return updates[: config.scoring.selection.max_frameworks]

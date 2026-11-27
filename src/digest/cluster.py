"""Stage ③: merge mentions of the same thing into stories, across sources and weeks."""

from __future__ import annotations

import hashlib
import logging
import re
from collections import Counter, defaultdict
from dataclasses import asdict
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .config import Config
from .extract import arxiv_id_from_url
from .llm import LLM
from .models import Mention

log = logging.getLogger(__name__)

_TRACKING = re.compile(r"^(utm_|ref$|ref_src$|source$|s$|fbclid$|gclid$|mc_)")
_GITHUB_RE = re.compile(r"^github\.com/([^/]+)/([^/]+)")


def normalize_url(url: str) -> str:
    parts = urlsplit(url.strip())
    host = parts.netloc.lower().removeprefix("www.")
    path = re.sub(r"/+$", "", parts.path) or ""
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query) if not _TRACKING.match(k.lower())])
    return urlunsplit(("https", host, path, query, ""))


def normalize_name(name: str) -> str:
    name = name.lower().replace("&", " and ")
    name = re.sub(r"[^\w\s.+-]", " ", name)
    return " ".join(name.split())


def url_keys(url: str) -> list[str]:
    keys: list[str] = []
    arxiv = arxiv_id_from_url(url)
    if arxiv:
        return [f"arxiv:{arxiv}"]
    norm = normalize_url(url)
    bare = norm.removeprefix("https://")
    m = _GITHUB_RE.match(bare)
    if m:
        keys.append(f"gh:{m.group(1).lower()}/{m.group(2).lower().removesuffix('.git')}")
    else:
        keys.append(f"url:{norm}")
    return keys


def mention_keys(m: Mention, url_is_unique: bool) -> list[str]:
    keys: list[str] = []
    if m.arxiv_id:
        keys.append(f"arxiv:{m.arxiv_id}")
    if m.url and url_is_unique:
        keys.extend(url_keys(m.url))
    name = normalize_name(m.name)
    if len(name) >= 3:
        keys.append(f"name:{name}")
    return list(dict.fromkeys(keys))


class _UnionFind:
    def __init__(self) -> None:
        self.parent: dict[str, str] = {}

    def find(self, x: str) -> str:
        self.parent.setdefault(x, x)
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            # keep existing stories ("S:") as roots so their ids survive
            if ra.startswith("S:") and not rb.startswith("S:"):
                self.parent[rb] = ra
            elif rb.startswith("S:") and not ra.startswith("S:"):
                self.parent[ra] = rb
            else:
                self.parent[max(ra, rb)] = min(ra, rb)


def _new_id(seed: str) -> str:
    return "s_" + hashlib.sha1(seed.encode()).hexdigest()[:12]


def _mention_dict(m: Mention) -> dict:
    d = asdict(m)
    return {k: d[k] for k in ("name", "type", "description", "source_id", "category",
                              "article_url", "article_title", "date", "url", "is_primary")}


def _summarize(story: dict) -> None:
    """Recompute name/type/description/urls/dates from the story's mentions."""
    ms = story["mentions"]
    primary = [m for m in ms if m.get("is_primary")]
    names = Counter(m["name"] for m in ms if m["name"])
    story["name"] = (primary[0]["name"] if primary else names.most_common(1)[0][0]) if ms else story.get("name", "")
    story["type"] = Counter(m["type"] for m in ms).most_common(1)[0][0] if ms else story.get("type", "method")
    descs = [m["description"] for m in (primary or ms) if m.get("description")]
    story["description"] = max(descs, key=len) if descs else story.get("description", "")
    story["urls"] = sorted({m["url"] for m in ms if m.get("url")})
    story["primary_urls"] = sorted({m["article_url"] for m in primary})
    dates = sorted(m["date"] for m in ms if m.get("date"))
    if dates:
        story["first_seen"] = min(story.get("first_seen") or dates[0], dates[0])
        story["last_seen"] = max(story.get("last_seen") or dates[-1], dates[-1])


def _merge_into(target: dict, other: dict) -> None:
    target["keys"] = sorted(set(target["keys"]) | set(other["keys"]))
    seen = {(m["source_id"], m["article_url"], m["name"]) for m in target["mentions"]}
    for m in other["mentions"]:
        k = (m["source_id"], m["article_url"], m["name"])
        if k not in seen:
            seen.add(k)
            target["mentions"].append(m)
    if other.get("first_seen") and (not target.get("first_seen") or other["first_seen"] < target["first_seen"]):
        target["first_seen"] = other["first_seen"]


def attach_mentions(stories: dict[str, dict], mentions: list[Mention]) -> set[str]:
    """Deterministic clustering by shared keys. Mutates `stories`; returns ids touched."""
    url_counts = Counter((m.article_url, m.url) for m in mentions if m.url)
    uf = _UnionFind()
    key_owner: dict[str, str] = {}

    def add(node: str, keys: list[str]) -> None:
        uf.find(node)
        for k in keys:
            if k in key_owner:
                uf.union(node, key_owner[k])
            else:
                key_owner[k] = node

    for sid, story in stories.items():
        add(f"S:{sid}", story["keys"])
    mention_keys_list = []
    for i, m in enumerate(mentions):
        keys = mention_keys(m, url_counts[(m.article_url, m.url)] == 1 if m.url else False)
        mention_keys_list.append(keys)
        add(f"M:{i}", keys)

    groups: dict[str, list[str]] = defaultdict(list)
    for node in list(uf.parent):
        groups[uf.find(node)].append(node)

    touched: set[str] = set()
    for root, nodes in groups.items():
        m_idx = [int(n[2:]) for n in nodes if n.startswith("M:")]
        if not m_idx:
            continue
        s_ids = sorted(n[2:] for n in nodes if n.startswith("S:"))
        if s_ids:
            target = stories[s_ids[0]]
            for other_id in s_ids[1:]:
                _merge_into(target, stories.pop(other_id))
        else:
            first = mentions[m_idx[0]]
            seed = (mention_keys_list[m_idx[0]] or [first.name])[0] + "|" + first.date
            target = {"id": _new_id(seed), "keys": [], "mentions": []}
            stories[target["id"]] = target
        incoming = {
            "keys": sorted({k for i in m_idx for k in mention_keys_list[i]}),
            "mentions": [_mention_dict(mentions[i]) for i in m_idx],
        }
        _merge_into(target, incoming)
        _summarize(target)
        touched.add(target["id"])
    return touched


MERGE_SYSTEM = """You deduplicate a list of AI/ML items (papers, models, methods, tools, courses).
Group ids that refer to the SAME underlying thing, e.g. a model and its technical report, a method
and the paper that introduced it, two spellings of one name, a library and its new release.
Do NOT group things that are merely related (two different models from one lab, a method and a
different method building on it). Only output groups with 2 or more ids. If unsure, don't group."""

MERGE_SCHEMA = {
    "type": "object",
    "properties": {
        "groups": {"type": "array", "items": {"type": "array", "items": {"type": "string"}}}
    },
    "required": ["groups"],
}


def llm_merge(stories: dict[str, dict], touched: set[str], config: Config, llm: LLM, limit: int = 450) -> set[str]:
    """Ask the model which stories are the same thing. Returns the updated touched set."""
    if not touched:
        return touched
    others = sorted(
        (s for sid, s in stories.items() if sid not in touched),
        key=lambda s: s.get("last_seen") or "",
        reverse=True,
    )[: max(0, limit - len(touched))]
    listed = [stories[sid] for sid in sorted(touched)] + others
    lines = [
        f"{s['id']} | {s['type']} | {s['name']} | {(s.get('description') or '')[:140]}" for s in listed
    ]
    try:
        result = llm.structured(
            model=config.scoring.models.fast,
            system=MERGE_SYSTEM,
            prompt="id | type | name | description\n" + "\n".join(lines),
            tool_name="report_groups",
            schema=MERGE_SCHEMA,
            max_tokens=4000,
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("LLM merge failed, keeping deterministic clusters: %s", exc)
        return touched

    merged = 0
    for group in result.get("groups", []):
        ids = [i for i in dict.fromkeys(group) if i in stories]
        if len(ids) < 2 or not any(i in touched for i in ids):
            continue
        # keep the oldest story as the survivor so history stays attached
        ids.sort(key=lambda i: (stories[i].get("first_seen") or "9999", i))
        target = stories[ids[0]]
        for other in ids[1:]:
            _merge_into(target, stories.pop(other))
            touched.discard(other)
            merged += 1
        _summarize(target)
        touched.add(target["id"])
    log.info("LLM merge combined %d stories", merged)
    return touched

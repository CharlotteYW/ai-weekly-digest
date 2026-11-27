"""Stage ⑦: resolve a primary URL for a story and confirm it is reachable."""

from __future__ import annotations

import difflib
import logging
import re
import time
import xml.etree.ElementTree as ET
from urllib.parse import quote, urlsplit

import httpx

from .config import Config
from .http import get, html_to_text, page_title
from .models import Evidence

log = logging.getLogger(__name__)

ATOM = "{http://www.w3.org/2005/Atom}"
ARXIV_API = "https://export.arxiv.org/api/query"

# Retellings, not primary sources.
SECONDARY_HOSTS = {
    "latent.space", "importai.substack.com", "jack-clark.net", "simonwillison.net",
    "interconnects.ai", "news.ycombinator.com", "twitter.com", "x.com", "reddit.com",
    "linkedin.com", "youtube.com", "youtu.be", "medium.com", "substack.com",
    "t.co", "bit.ly", "lnkd.in",
}
# Primary even though the article is hosted on a blog platform.
PRIMARY_BLOG_PREFIXES = ("medium.com/pinterest-engineering", "medium.com/netflix-techblog")


def is_primary_url(url: str) -> bool:
    parts = urlsplit(url)
    host = parts.netloc.lower().removeprefix("www.")
    if f"{host}{parts.path}".startswith(PRIMARY_BLOG_PREFIXES):
        return True
    if host in SECONDARY_HOSTS or any(host.endswith("." + h) for h in SECONDARY_HOSTS):
        return False
    return bool(host)


def _parse_arxiv(xml_text: str) -> list[dict]:
    root = ET.fromstring(xml_text)
    out = []
    for entry in root.findall(f"{ATOM}entry"):
        title = " ".join((entry.findtext(f"{ATOM}title") or "").split())
        if not title or title.lower() == "error":
            continue
        out.append(
            {
                "id": (entry.findtext(f"{ATOM}id") or "").rsplit("/", 1)[-1],
                "title": title,
                "summary": " ".join((entry.findtext(f"{ATOM}summary") or "").split()),
                "published": (entry.findtext(f"{ATOM}published") or "")[:10],
                "authors": [a.findtext(f"{ATOM}name") or "" for a in entry.findall(f"{ATOM}author")],
            }
        )
    return out


_last_arxiv_call = 0.0


def _arxiv_get(client: httpx.Client, url: str) -> httpx.Response:
    """arXiv asks API users to wait ~3 seconds between requests."""
    global _last_arxiv_call
    wait = 3.0 - (time.monotonic() - _last_arxiv_call)
    if wait > 0 and ARXIV_THROTTLE:
        time.sleep(wait)
    _last_arxiv_call = time.monotonic()
    return get(client, url)


ARXIV_THROTTLE = True


def arxiv_lookup(client: httpx.Client, arxiv_id: str) -> dict | None:
    resp = _arxiv_get(client, f"{ARXIV_API}?id_list={arxiv_id}")
    if resp.status_code != 200:
        return None
    entries = _parse_arxiv(resp.text)
    return entries[0] if entries else None


def arxiv_search_title(client: httpx.Client, title: str) -> dict | None:
    clean = re.sub(r"[^\w\s-]", " ", title).strip()
    if len(clean) < 10:
        return None
    resp = _arxiv_get(client, f'{ARXIV_API}?search_query=ti:%22{quote(clean)}%22&max_results=3')
    if resp.status_code != 200:
        return None
    best, best_ratio = None, 0.0
    for e in _parse_arxiv(resp.text):
        ratio = difflib.SequenceMatcher(None, e["title"].lower(), title.lower()).ratio()
        if ratio > best_ratio:
            best, best_ratio = e, ratio
    return best if best_ratio >= 0.85 else None


def _arxiv_evidence(entry: dict, limit: int) -> Evidence:
    arxiv_id = re.sub(r"v\d+$", "", entry["id"])
    text = (
        f"arXiv {arxiv_id} · published {entry['published']} · authors: {', '.join(entry['authors'][:12])}\n"
        f"Abstract: {entry['summary']}"
    )
    return Evidence(url=f"https://arxiv.org/abs/{arxiv_id}", ok=True, title=entry["title"], text=text[:limit], kind="arxiv")


def candidate_urls(story: dict) -> list[str]:
    """Primary URLs to try, best first."""
    urls: list[str] = []
    for u in story.get("primary_urls", []):  # the story's own announcement
        urls.append(u)
    for u in story.get("urls", []):
        if "github.com/" in u:
            urls.append(u)
    for u in story.get("urls", []):
        urls.append(u)
    return [u for u in dict.fromkeys(urls) if is_primary_url(u)]


def verify_story(story: dict, client: httpx.Client, config: Config) -> Evidence:
    limit = config.scoring.limits.evidence_chars
    arxiv_ids = [k.split(":", 1)[1] for k in story.get("keys", []) if k.startswith("arxiv:")]
    try:
        for aid in arxiv_ids[:2]:
            entry = arxiv_lookup(client, aid)
            if entry:
                return _arxiv_evidence(entry, limit)
        for url in candidate_urls(story)[:3]:
            try:
                resp = get(client, url, retries=1)
            except httpx.HTTPError as exc:
                log.info("verify %s: %s", url, exc)
                continue
            if resp.status_code == 200 and "html" in resp.headers.get("content-type", "html"):
                return Evidence(
                    url=str(resp.url), ok=True, title=page_title(resp.text), text=html_to_text(resp.text, limit)
                )
            if resp.status_code == 200:  # PDFs etc.: reachable, no text
                return Evidence(url=str(resp.url), ok=True, title="", text="")
        if story.get("type") == "paper":
            entry = arxiv_search_title(client, story["name"])
            if entry:
                return _arxiv_evidence(entry, limit)
    except Exception as exc:  # noqa: BLE001
        log.warning("verification error for %s: %s", story.get("name"), exc)
        return Evidence(url="", ok=False, reason=f"error: {exc}")
    return Evidence(url="", ok=False, reason="no reachable primary URL")

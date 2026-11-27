"""HTTP helpers and HTML text extraction."""

from __future__ import annotations

import logging
import os
import re
import time
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

import httpx
from bs4 import BeautifulSoup

log = logging.getLogger(__name__)

USER_AGENT = "ai-weekly-digest/0.1 (+https://github.com/CharlotteYW/ai-weekly-digest)"

_TRACKING_PARAM = re.compile(r"^(utm_|mc_|fbclid$|gclid$|ref_src$|_hs)", re.IGNORECASE)


def clean_url(url: str) -> str:
    """Remove tracking parameters (utm_*, fbclid, ...) and empty query/fragment for display."""
    if not url:
        return url
    parts = urlsplit(url)
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not _TRACKING_PARAM.match(k)])
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, ""))


def display_host(url: str) -> str:
    return urlsplit(url).netloc.lower().removeprefix("www.")


def make_client(transport: httpx.BaseTransport | None = None) -> httpx.Client:
    return httpx.Client(
        timeout=httpx.Timeout(25.0),
        follow_redirects=True,
        headers={"User-Agent": USER_AGENT, "Accept-Language": "en"},
        transport=transport,
    )


def get(client: httpx.Client, url: str, *, retries: int = 2, headers: dict | None = None) -> httpx.Response:
    """GET with a couple of retries on network errors and 5xx/429."""
    last_exc: Exception | None = None
    for attempt in range(retries + 1):
        try:
            resp = client.get(url, headers=headers)
            if resp.status_code in (429, 500, 502, 503, 504) and attempt < retries:
                time.sleep(2 * (attempt + 1))
                continue
            return resp
        except httpx.HTTPError as exc:  # network error
            last_exc = exc
            if attempt < retries:
                time.sleep(2 * (attempt + 1))
    assert last_exc is not None
    raise last_exc


def github_headers() -> dict[str, str]:
    headers = {"Accept": "application/vnd.github+json"}
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def html_to_text(html: str, limit: int | None = None) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg", "nav", "footer", "header", "form"]):
        tag.decompose()
    root = soup.find("article") or soup.find("main") or soup.body or soup
    text = " ".join(root.get_text(" ").split())
    return text[:limit] if limit else text


def extract_links(html: str, base_url: str) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    out: list[str] = []
    seen: set[str] = set()
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if href.startswith(("mailto:", "javascript:", "#")):
            continue
        url = urljoin(base_url, href).split("#")[0]
        if url.startswith("http") and url not in seen:
            seen.add(url)
            out.append(url)
    return out


def page_title(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    og = soup.find("meta", property="og:title")
    if og and og.get("content"):
        return og["content"].strip()
    if soup.title and soup.title.string:
        return soup.title.string.strip()
    h1 = soup.find("h1")
    return h1.get_text(" ", strip=True) if h1 else ""

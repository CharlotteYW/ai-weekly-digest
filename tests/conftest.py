import json
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest
import yaml

from digest import verify
from digest.config import load_config

NOW = datetime(2026, 11, 28, 2, 50, tzinfo=timezone.utc)  # Fri 27 Nov 2026 18:50 PST


@pytest.fixture(autouse=True)
def _no_arxiv_throttle(monkeypatch):
    monkeypatch.setattr(verify, "ARXIV_THROTTLE", False)


def rss(items: list[dict]) -> str:
    out = []
    for it in items:
        cats = "".join(f"<category>{c}</category>" for c in it.get("cats", []))
        out.append(
            f"<item><title>{it['title']}</title><link>{it['link']}</link>"
            f"<pubDate>{it['date']}</pubDate>{cats}"
            f"<description><![CDATA[{it.get('html', '')}]]></description></item>"
        )
    return (
        '<?xml version="1.0"?><rss version="2.0"><channel><title>t</title><link>https://x</link>'
        f"<description>d</description>{''.join(out)}</channel></rss>"
    )


def article_page(title: str, date: str | None, body: str) -> str:
    meta = f'<meta property="article:published_time" content="{date}">' if date else ""
    return f"<html><head><title>{title}</title>{meta}</head><body><article><h1>{title}</h1>{body}</article></body></html>"


def arxiv_feed(arxiv_id: str, title: str) -> str:
    return (
        '<feed xmlns="http://www.w3.org/2005/Atom"><entry>'
        f"<id>http://arxiv.org/abs/{arxiv_id}v1</id><title>{title}</title>"
        "<summary>We propose a method.</summary><published>2026-11-20T00:00:00Z</published>"
        "<author><name>A. Author</name></author></entry></feed>"
    )


class Router:
    """httpx MockTransport that serves canned responses by URL prefix."""

    def __init__(self, routes: dict[str, tuple[int, str, str]]):
        self.routes = routes
        self.requests: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.requests.append(url)
        for prefix in sorted(self.routes, key=len, reverse=True):
            if url.startswith(prefix):
                status, ctype, body = self.routes[prefix]
                return httpx.Response(status, headers={"content-type": ctype}, text=body)
        return httpx.Response(404, text="not found")


def make_client(routes) -> tuple[httpx.Client, Router]:
    router = Router(routes)
    return httpx.Client(transport=httpx.MockTransport(router), follow_redirects=True), router


# Fixed settings for tests, so they don't depend on how you configure your own
# instance in config/ (language, delivery method, schedule, thresholds).
TEST_DEFAULTS = {
    "profile.yaml": {"description": "An ML engineer.", "interests": ["LLMs"], "language": "en"},
    "scoring.yaml": {},  # built-in defaults
    "delivery.yaml": {"method": "none", "timezone": "America/Los_Angeles", "weekday": "friday",
                      "time": "18:45", "window_hours": 3},
}


def write_config(tmp_path: Path, sources: list[dict], **overrides) -> Path:
    d = tmp_path / "config"
    d.mkdir(exist_ok=True)
    for name, defaults in TEST_DEFAULTS.items():
        data = dict(defaults)
        data.update(overrides.get(name, {}))
        (d / name).write_text(yaml.safe_dump(data))
    (d / "sources.yaml").write_text(yaml.safe_dump({"sources": sources}))
    return d


@pytest.fixture
def repo_config():
    return load_config(Path(__file__).resolve().parents[1] / "config")


def dump(obj) -> str:
    return json.dumps(obj)

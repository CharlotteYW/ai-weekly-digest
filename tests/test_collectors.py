from datetime import timedelta

from conftest import NOW, article_page, dump, make_client, rss

from digest.collectors import github_releases, html_index
from digest.collectors import rss as rss_collector
from digest.config import Source

SINCE = NOW - timedelta(days=7)


def test_rss_window_filters_and_links():
    feed = rss(
        [
            {"title": "New thing", "link": "https://lab.ai/new", "date": "Wed, 25 Nov 2026 10:00:00 GMT",
             "html": '<p>See <a href="https://arxiv.org/abs/2611.00001">paper</a></p>'},
            {"title": "Old thing", "link": "https://lab.ai/old", "date": "Wed, 04 Nov 2026 10:00:00 GMT"},
            {"title": "[AINews] daily", "link": "https://lab.ai/news", "date": "Thu, 26 Nov 2026 10:00:00 GMT"},
        ]
    )
    client, _ = make_client({"https://feed/": (200, "application/rss+xml", feed)})
    src = Source(id="s", name="S", category="media", type="rss", url="https://feed/", title_exclude=[r"^\[AINews\]"])
    got = rss_collector.collect(src, client, SINCE, NOW, text_limit=1000)
    assert [a.title for a in got] == ["New thing"]
    assert got[0].links == ["https://arxiv.org/abs/2611.00001"]
    assert got[0].category == "media"


def test_rss_keywords():
    feed = rss(
        [
            {"title": "Our new fraud model", "link": "https://s/1", "date": "Wed, 25 Nov 2026 10:00:00 GMT"},
            {"title": "Office opening in Paris", "link": "https://s/2", "date": "Wed, 25 Nov 2026 10:00:00 GMT"},
        ]
    )
    client, _ = make_client({"https://feed/": (200, "application/rss+xml", feed)})
    src = Source(id="s", name="S", category="industry", type="rss", url="https://feed/", keywords=[r"\bfraud\b"])
    assert [a.title for a in rss_collector.collect(src, client, SINCE, NOW, text_limit=1000)] == ["Our new fraud model"]


def test_rss_exclude_if_only_categories():
    d = "Wed, 25 Nov 2026 10:00:00 GMT"
    feed = rss(
        [
            {"title": "Policy update", "link": "https://o/1", "date": d, "cats": ["Global Affairs", "Company"]},
            {"title": "New model", "link": "https://o/2", "date": d, "cats": ["Product", "Company"]},
            {"title": "Paper", "link": "https://o/3", "date": d, "cats": ["Research"]},
            {"title": "Untagged", "link": "https://o/4", "date": d},
        ]
    )
    client, _ = make_client({"https://feed/": (200, "application/rss+xml", feed)})
    src = Source(id="o", name="O", category="lab", type="rss", url="https://feed/",
                 exclude_if_only_categories=["Company", "global affairs"])
    info: dict = {}
    got = rss_collector.collect(src, client, SINCE, NOW, text_limit=1000, info=info)
    assert [a.title for a in got] == ["New model", "Paper", "Untagged"]
    assert info["in_window"] == 4


def test_rss_truncation_detection():
    # every entry is newer than the window start → the feed may be cut off
    feed = rss([{"title": f"n{i}", "link": f"https://s/{i}", "date": f"Thu, 2{i} Nov 2026 10:00:00 GMT"}
                for i in range(4, 7)])
    client, _ = make_client({"https://feed/": (200, "application/rss+xml", feed)})
    src = Source(id="s", name="S", category="media", type="rss", url="https://feed/")
    info: dict = {}
    rss_collector.collect(src, client, SINCE, NOW, text_limit=100, info=info)
    assert info["truncated"] is True

    feed = rss([{"title": "old", "link": "https://s/o", "date": "Wed, 04 Nov 2026 10:00:00 GMT"},
                {"title": "new", "link": "https://s/n", "date": "Wed, 25 Nov 2026 10:00:00 GMT"}])
    client, _ = make_client({"https://feed/": (200, "application/rss+xml", feed)})
    info = {}
    rss_collector.collect(src, client, SINCE, NOW, text_limit=100, info=info)
    assert info["truncated"] is False


def test_collect_all_reports_truncation(tmp_path):
    from conftest import write_config

    from digest.collectors import collect_all
    from digest.config import load_config

    feed = rss([{"title": "n", "link": "https://s/n", "date": "Thu, 26 Nov 2026 10:00:00 GMT"}])
    cfg = load_config(write_config(tmp_path, [{"id": "s", "name": "S", "category": "media", "type": "rss",
                                               "url": "https://feed/"}]))
    client, _ = make_client({"https://feed/": (200, "application/rss+xml", feed)})
    articles, errors, counts, warnings = collect_all(cfg, client, SINCE, NOW, {})
    assert counts == {"s": 1} and not errors
    assert "cut off" in warnings["s"]


def _index_routes(extra_link: str = ""):
    listing = (
        '<html><body><a href="/news/model-x">Model X</a><a href="/news/old-post">Old</a>'
        f'<a href="/careers">Careers</a>{extra_link}</body></html>'
    )
    return {
        "https://lab.ai/news/model-x": (200, "text/html", article_page("Model X", "2026-11-25T00:00:00Z", "<p>x</p>")),
        "https://lab.ai/news/old-post": (200, "text/html", article_page("Old", "2026-01-01T00:00:00Z", "<p>o</p>")),
        "https://lab.ai/news/undated": (200, "text/html", article_page("Undated", None, "<p>u</p>")),
        "https://lab.ai/news": (200, "text/html", listing),
    }


def test_html_index_first_run_and_new_posts():
    src = Source(id="lab", name="Lab", category="lab", type="html_index", url="https://lab.ai/news",
                 include=[r"^https://lab\.ai/news/[^/]+$"])
    seen: dict = {}
    client, _ = make_client(_index_routes('<a href="/news/undated">U</a>'))
    got = html_index.collect(src, client, SINCE, NOW, seen=seen, text_limit=500, max_items=10)
    # dated post in window is kept; old post filtered; undated post is baseline on first run
    assert [a.title for a in got] == ["Model X"]
    assert set(seen["lab"]) == {"https://lab.ai/news/model-x", "https://lab.ai/news/old-post", "https://lab.ai/news/undated"}

    # next week: an undated post appears → reported as new
    routes = _index_routes('<a href="/news/undated">U</a><a href="/news/fresh">F</a>')
    routes["https://lab.ai/news/fresh"] = (200, "text/html", article_page("Fresh", None, "<p>f</p>"))
    client, router = make_client(routes)
    got = html_index.collect(src, client, SINCE, NOW, seen=seen, text_limit=500, max_items=10)
    assert [a.title for a in got] == ["Fresh"]
    assert "https://lab.ai/news/model-x" not in router.requests  # already seen, not refetched


def test_github_releases():
    releases = [
        {"tag_name": "v1.2.0", "name": "v1.2.0", "published_at": "2026-11-25T00:00:00Z", "draft": False,
         "prerelease": False, "body": "## New\n- Support Model Y https://huggingface.co/y", "html_url": "https://github.com/o/r/releases/tag/v1.2.0"},
        {"tag_name": "v1.3.0rc1", "name": "", "published_at": "2026-11-26T00:00:00Z", "draft": False,
         "prerelease": True, "body": "rc", "html_url": "https://github.com/o/r/releases/tag/v1.3.0rc1"},
        {"tag_name": "v1.1.0", "name": "", "published_at": "2026-10-01T00:00:00Z", "draft": False,
         "prerelease": False, "body": "old", "html_url": "https://github.com/o/r/releases/tag/v1.1.0"},
    ]
    client, _ = make_client({"https://api.github.com/repos/o/r/releases": (200, "application/json", dump(releases))})
    src = Source(id="r", name="R releases", category="adoption", type="github_releases", repo="o/r")
    got = github_releases.collect(src, client, SINCE, NOW, text_limit=1000)
    assert [a.title for a in got] == ["o/r v1.2.0"]
    assert got[0].kind == "release" and got[0].links == ["https://huggingface.co/y"]

from datetime import datetime, timezone

from conftest import arxiv_feed, article_page, make_client

from digest.config import Config, Delivery, Profile, Scoring
from digest.schedule import cron_lines, is_due
from digest.verify import is_primary_url, verify_story

CFG = Config(profile=Profile(description="x"), sources=[], scoring=Scoring(), delivery=Delivery())


def test_is_primary_url():
    assert is_primary_url("https://arxiv.org/abs/2611.00001")
    assert is_primary_url("https://github.com/vllm-project/vllm")
    assert is_primary_url("https://medium.com/pinterest-engineering/some-post")
    assert not is_primary_url("https://www.latent.space/p/thing")
    assert not is_primary_url("https://someone.substack.com/p/thing")
    assert not is_primary_url("https://x.com/user/status/1")


def test_verify_arxiv_first():
    client, _ = make_client({"https://export.arxiv.org/api/query": (200, "application/atom+xml",
                                                                    arxiv_feed("2611.00001", "Fast Attention"))})
    story = {"name": "Fast Attention", "type": "paper", "keys": ["arxiv:2611.00001"], "urls": [], "primary_urls": []}
    ev = verify_story(story, client, CFG)
    assert ev.ok and ev.url == "https://arxiv.org/abs/2611.00001" and ev.title == "Fast Attention"


def test_verify_skips_secondary_and_unreachable():
    client, _ = make_client({
        "https://lab.ai/model": (200, "text/html", article_page("Model Z", None, "<p>Model Z is here</p>")),
    })
    story = {"name": "Model Z", "type": "model", "keys": [],
             "urls": ["https://www.latent.space/p/z", "https://dead.example/z", "https://lab.ai/model"],
             "primary_urls": []}
    ev = verify_story(story, client, CFG)
    assert ev.ok and ev.url == "https://lab.ai/model" and "Model Z" in ev.text

    story = {"name": "Ghost", "type": "model", "keys": [], "urls": ["https://www.latent.space/p/ghost"], "primary_urls": []}
    assert not verify_story(story, client, CFG).ok


def test_schedule_pst_and_pdt():
    d = Delivery(timezone="America/Los_Angeles", weekday="friday", time="18:45", window_hours=3)
    # winter: Fri 18:45 PST = Sat 02:45 UTC
    assert is_due(d, datetime(2026, 11, 28, 2, 50, tzinfo=timezone.utc))
    assert not is_due(d, datetime(2026, 11, 28, 1, 50, tzinfo=timezone.utc))  # 17:50 PST, too early
    assert not is_due(d, datetime(2026, 11, 28, 7, 0, tzinfo=timezone.utc))   # 23:00 PST, too late
    # summer: Fri 18:45 PDT = Sat 01:45 UTC
    assert is_due(d, datetime(2026, 7, 11, 1, 50, tzinfo=timezone.utc))
    assert not is_due(d, datetime(2026, 7, 11, 0, 50, tzinfo=timezone.utc))
    assert cron_lines(d, 2026) == ["45 2 * * 6", "45 1 * * 6"]


def test_cron_utc_timezone():
    d = Delivery(timezone="UTC", weekday="monday", time="08:00")
    assert cron_lines(d, 2026) == ["0 8 * * 1"]


def test_late_scheduled_runs_are_accepted_and_named_after_the_scheduled_day():
    from digest.schedule import digest_date

    d = Delivery(timezone="America/Los_Angeles", weekday="friday", time="18:45", window_hours=24)
    late = datetime(2026, 12, 5, 14, 30, tzinfo=timezone.utc)  # Sat 06:30 PST, ~12h late
    assert is_due(d, late)
    assert digest_date(d, late, scheduled=True).isoformat() == "2026-12-04"  # the Friday
    assert digest_date(d, late).isoformat() == "2026-12-05"                 # manual run: today
    assert is_due(d, datetime(2026, 12, 5, 20, 0, tzinfo=timezone.utc))      # Sat 12:00 PST, 17h late
    assert not is_due(d, datetime(2026, 12, 6, 3, 0, tzinfo=timezone.utc))  # Sat 19:00 PST, >24h late

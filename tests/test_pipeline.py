"""End-to-end run with mocked HTTP and a fake model."""

import json
import re

from conftest import NOW, arxiv_feed, article_page, dump, make_client, rss, write_config

from digest.config import load_config
from digest.llm import FakeLLM
from digest.pipeline import run

SOURCES = [
    {"id": "lab", "name": "Lab", "category": "lab", "type": "rss", "url": "https://lab.ai/feed"},
    {"id": "news", "name": "Newsletter", "category": "media", "type": "rss", "url": "https://news.io/feed"},
    {"id": "fw", "name": "FW releases", "category": "adoption", "type": "github_releases", "repo": "o/fw"},
]

ROUTES = {
    "https://lab.ai/feed": (200, "application/rss+xml", rss([
        {"title": "Introducing Model Z", "link": "https://lab.ai/model-z", "date": "Wed, 25 Nov 2026 10:00:00 GMT",
         "html": "<p>Model Z uses Fast Attention.</p>"},
        {"title": "We raised money", "link": "https://lab.ai/funding", "date": "Wed, 25 Nov 2026 11:00:00 GMT"},
    ])),
    "https://news.io/feed": (200, "application/rss+xml", rss([
        {"title": "Issue 42", "link": "https://news.io/42", "date": "Thu, 26 Nov 2026 10:00:00 GMT",
         "html": '<p>Model Z is out <a href="https://lab.ai/model-z">here</a>. '
                 'Also <a href="https://arxiv.org/abs/2611.00001">Fast Attention</a>.</p>'},
    ])),
    "https://api.github.com/repos/o/fw/releases": (200, "application/json", dump([
        {"tag_name": "v2.0", "name": "v2.0", "published_at": "2026-11-26T00:00:00Z", "draft": False,
         "prerelease": False, "body": "- Add Fast Attention kernel\n- fix typo", "html_url": "https://github.com/o/fw/releases/tag/v2.0"},
    ])),
    "https://lab.ai/model-z": (200, "text/html", article_page("Introducing Model Z", None, "<p>Model Z details</p>")),
    "https://export.arxiv.org/api/query": (200, "application/atom+xml", arxiv_feed("2611.00001", "Fast Attention")),
}


def extract_handler(prompt: str) -> dict:
    out = []
    for idx, block in re.findall(r'<article index="(\d+)"(.*?)</article>', prompt, re.S):
        items = []
        if "Introducing Model Z" in block:
            items.append({"name": "Model Z", "type": "model", "description": "A new model.", "link": -1,
                          "is_primary": True, "arxiv_id": None})
            items.append({"name": "Fast Attention", "type": "method", "description": "Attention method.",
                          "link": None, "is_primary": False, "arxiv_id": None})
        if "Issue 42" in block:
            items.append({"name": "Model Z", "type": "model", "description": "Model Z launched.", "link": 0,
                          "is_primary": False, "arxiv_id": None})
            items.append({"name": "Fast Attention", "type": "paper", "description": "Paper.", "link": 1,
                          "is_primary": False, "arxiv_id": None})
        if "o/fw v2.0" in block:
            items.append({"name": "Fast Attention", "type": "method", "description": "Kernel added.", "link": None,
                          "is_primary": False, "arxiv_id": None})
        out.append({"index": int(idx), "items": items})
    return {"articles": out}


def rate_handler(prompt: str) -> dict:
    ids = re.findall(r"id=(s_[0-9a-f]+)", prompt)
    return {"ratings": [{"id": i, "importance": 8, "interest": 6, "is_technical": True} for i in ids]}


def write_handler(prompt: str) -> dict:
    ids = re.findall(r'<candidate id="(s_[0-9a-f]+)">', prompt)
    decisions = []
    for n, i in enumerate(ids):
        decisions.append({"id": i, "section": "must_read" if n == 0 else "worth_knowing", "matches_evidence": True,
                          "title": f"Item {n}", "summary": "Summary.", "why": "Because.", "tags": ["llm"], "reason": ""})
    return {"headline": "A busy week.", "decisions": decisions}


def fw_handler(prompt: str) -> dict:
    return {"frameworks": [{"id": "fw", "notable": True, "bullets": ["Adds Fast Attention kernel"]}]}


def fake_llm() -> FakeLLM:
    return FakeLLM({
        "report_items": extract_handler,
        "report_groups": lambda p: {"groups": []},
        "report_ratings": rate_handler,
        "report_digest": write_handler,
        "report_frameworks": fw_handler,
    })


def _run(tmp_path, **kw):
    cfg = load_config(write_config(tmp_path, SOURCES, **{"delivery.yaml": {"method": "none"}}))
    client, _ = make_client(ROUTES)
    return run(cfg, llm=fake_llm(), client=client, now_utc=NOW, state_dir=tmp_path / "state",
               digests_dir=tmp_path / "digests", preview_dir=tmp_path / "preview", **kw)


def test_dry_run_builds_preview_without_state(tmp_path):
    result = _run(tmp_path, dry_run=True)
    assert result.status == "built"
    assert (tmp_path / "preview" / "2026-11-27.html").exists()
    assert not (tmp_path / "state").exists()
    d = result.digest
    names = {c.name for c in d.candidates}
    assert {"Model Z", "Fast Attention"} <= names
    fast = next(c for c in d.candidates if c.name == "Fast Attention")
    # lab + media + adoption, each source counted once
    assert {s["category"] for s in fast.sources} == {"lab", "media", "adoption"}
    assert fast.evidence.url == "https://arxiv.org/abs/2611.00001"
    assert len(d.items) == 2 and d.frameworks[0].bullets == ["Adds Fast Attention kernel"]
    assert "Fast Attention" in result.html or "Item" in result.html


def test_real_run_saves_state_and_dedups(tmp_path):
    first = _run(tmp_path)
    assert first.status == "built"  # method none → built, not sent
    assert (tmp_path / "digests" / "2026-11-27.md").exists()
    sent = json.loads((tmp_path / "state" / "sent.json").read_text())
    assert len(sent) == 2

    # same day again: skipped without --force
    assert _run(tmp_path).status == "skipped"
    # forced rebuild: same stories are already sent → nothing new
    again = _run(tmp_path, force=True)
    assert again.digest.items == []
    assert again.digest.stats["already_sent_skipped"] == 2


def test_schedule_gate(tmp_path):
    cfg = load_config(write_config(tmp_path, SOURCES, **{"delivery.yaml": {"method": "none", "time": "09:00"}}))
    client, _ = make_client(ROUTES)
    res = run(cfg, llm=fake_llm(), client=client, now_utc=NOW, state_dir=tmp_path / "s",
              digests_dir=tmp_path / "d", preview_dir=tmp_path / "p", respect_schedule=True)
    assert res.status == "skipped"


def test_repo_config_is_valid(repo_config):
    assert len(repo_config.enabled_sources) >= 10
    assert repo_config.delivery.timezone


def test_items_show_original_and_discussion_links(tmp_path):
    result = _run(tmp_path, dry_run=True)
    fast = next(i for i in result.digest.items if i.url == "https://arxiv.org/abs/2611.00001")
    assert {s["name"] for s in fast.discussed_in} == {"Lab", "Newsletter", "FW releases"}
    model_z = next(i for i in result.digest.items if i.url == "https://lab.ai/model-z")
    # the primary page itself is not repeated as a discussion source
    assert [s["name"] for s in model_z.discussed_in] == ["Newsletter"]
    assert "Original" in result.html and "Discussed in" in result.html
    assert "https://news.io/42" in result.html


def test_unverifiable_candidates_do_not_use_reading_slots(tmp_path):
    def extract_with_ghost(prompt):
        out = extract_handler(prompt)
        for a in out["articles"]:
            a["items"].append({"name": "Ghost Tool", "type": "tool", "description": "No link anywhere.",
                               "link": None, "is_primary": False, "arxiv_id": None})
        return out

    def rate_ghost_first(prompt):
        out = rate_handler(prompt)
        for r in out["ratings"]:
            if re.search(rf"id={r['id']} \| tool \| Ghost Tool", prompt):
                r["importance"] = 10
        return out

    llm = fake_llm()
    llm.handlers["report_items"] = extract_with_ghost
    llm.handlers["report_ratings"] = rate_ghost_first
    cfg = load_config(write_config(tmp_path, SOURCES, **{"delivery.yaml": {"method": "none"},
                                                         "scoring.yaml": {"selection": {"deep_read": 1}}}))
    client, _ = make_client(ROUTES)
    result = run(cfg, llm=llm, client=client, now_utc=NOW, state_dir=tmp_path / "s",
                 digests_dir=tmp_path / "d", preview_dir=tmp_path / "p", dry_run=True)
    decisions = {c.name: c.decision for c in result.digest.candidates}
    assert decisions["Ghost Tool"] == "unverified"
    assert result.digest.stats["verified"] == 1  # walked past the ghost to the next candidate


def test_late_retries_in_the_same_week_do_not_send_twice(tmp_path):
    from datetime import timedelta

    cfg = load_config(write_config(tmp_path, SOURCES, **{"delivery.yaml": {"window_hours": 24}}))

    def go(now):
        client, _ = make_client(ROUTES)
        return run(cfg, llm=fake_llm(), client=client, now_utc=now, state_dir=tmp_path / "s",
                   digests_dir=tmp_path / "d", preview_dir=tmp_path / "p", respect_schedule=True)

    first = go(NOW + timedelta(hours=9))  # GitHub started it 9 hours late (Saturday morning)
    assert first.status == "built" and first.archive_path.name == "2026-11-27.md"
    again = go(NOW + timedelta(hours=12))
    assert again.status == "skipped"

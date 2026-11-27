from datetime import date

from digest.cluster import attach_mentions, llm_merge, normalize_url
from digest.llm import FakeLLM
from digest.models import Mention
from digest.scoring import signal_score


def m(name, source, cat, date_, url=None, arxiv=None, article=None, primary=False, type_="paper"):
    return Mention(
        name=name, type=type_, description=f"about {name}", source_id=source, category=cat,
        article_url=article or f"https://{source}/post-{name}", article_title=f"{source} on {name}",
        date=date_, url=url, arxiv_id=arxiv, is_primary=primary,
    )


def test_normalize_url():
    assert normalize_url("http://www.Example.com/a/?utm_source=x&id=3#frag") == "https://example.com/a?id=3"


def test_attach_merges_by_arxiv_url_and_name():
    stories: dict = {}
    mentions = [
        m("Fast Attention", "simon", "media", "2026-11-24", url="https://arxiv.org/pdf/2611.00001v2"),
        m("FastAttention paper", "import-ai", "media", "2026-11-25", arxiv="2611.00001"),
        m("fast attention", "vllm", "adoption", "2026-11-25"),
        m("Other Model", "openai", "lab", "2026-11-25", type_="model"),
    ]
    touched = attach_mentions(stories, mentions)
    assert len(touched) == 2
    # arxiv pdf url + explicit arxiv id + same normalized name → one story
    arx = next(s for s in stories.values() if "arxiv:2611.00001" in s["keys"])
    assert {x["source_id"] for x in arx["mentions"]} == {"simon", "import-ai", "vllm"}


def test_url_shared_by_several_items_in_one_article_is_not_a_key():
    stories: dict = {}
    page = "https://lab/post"
    mentions = [
        m("Model A", "lab", "lab", "2026-11-25", url=page, article=page, primary=True, type_="model"),
        m("Benchmark B", "lab", "lab", "2026-11-25", url=page, article=page, primary=True, type_="tool"),
    ]
    attach_mentions(stories, mentions)
    assert len(stories) == 2


def test_attach_across_weeks_and_signal():
    stories: dict = {}
    attach_mentions(stories, [m("HSTU", "meta-engineering", "industry", "2026-11-05", type_="method")])
    sid = next(iter(stories))
    touched = attach_mentions(
        stories,
        [
            m("HSTU", "latent-space", "media", "2026-11-25", type_="method"),
            m("hstu", "latent-space", "media", "2026-11-26", type_="method", article="https://latent/2"),
        ],
    )
    assert touched == {sid}
    story = stories[sid]
    assert story["first_seen"] == "2026-11-05" and story["last_seen"] == "2026-11-26"

    from digest.config import Config, Delivery, Profile, Scoring

    cfg = Config(profile=Profile(description="x"), sources=[], scoring=Scoring(), delivery=Delivery())
    signal, breakdown = signal_score(story, date(2026, 11, 27), cfg)
    # latent-space counted once despite two mentions; two categories → diversity bonus
    assert len(breakdown) == 2
    single = {"mentions": [story["mentions"][0]]}
    assert signal > signal_score(single, date(2026, 11, 27), cfg)[0]


def test_llm_merge():
    stories: dict = {}
    touched = attach_mentions(
        stories,
        [
            m("DeepThing-2", "openai", "lab", "2026-11-25", type_="model"),
            m("DeepThing-2 technical report", "import-ai", "media", "2026-11-25"),
        ],
    )
    ids = sorted(touched)
    llm = FakeLLM({"report_groups": lambda prompt: {"groups": [ids]}})
    from digest.config import Config, Delivery, Profile, Scoring

    cfg = Config(profile=Profile(description="x"), sources=[], scoring=Scoring(), delivery=Delivery())
    touched = llm_merge(stories, touched, cfg, llm)
    assert len(stories) == 1 and len(touched) == 1
    assert len(next(iter(stories.values()))["mentions"]) == 2

import json
from datetime import datetime, timezone

import pytest

from digest.config import Config, Delivery, Profile, Scoring
from digest.extract import SCHEMA, extract_mentions
from digest.llm import FakeLLM, MalformedOutput, coerce_to_schema
from digest.models import Article

CFG = Config(profile=Profile(description="x"), sources=[], scoring=Scoring(), delivery=Delivery())

ARTICLE = Article(
    source_id="s", source_name="S", category="media", title="Post", url="https://s/post",
    published=datetime(2026, 11, 25, tzinfo=timezone.utc), text="About Model Z.",
    links=["https://lab.ai/z"],
)
ITEM = {"name": "Model Z", "type": "model", "description": "d", "link": 0, "is_primary": False, "arxiv_id": None}


def test_coerce_parses_stringified_nested_arrays():
    raw = {"articles": json.dumps([{"index": 0, "items": json.dumps([ITEM])}])}
    fixed = coerce_to_schema(raw, SCHEMA)
    assert fixed["articles"][0]["items"][0]["name"] == "Model Z"


def test_strict_schema_closes_every_object():
    from digest.llm import strict_schema

    s = strict_schema(SCHEMA)
    assert s["additionalProperties"] is False
    article = s["properties"]["articles"]["items"]
    assert article["additionalProperties"] is False
    assert article["properties"]["items"]["items"]["additionalProperties"] is False
    assert "additionalProperties" not in SCHEMA  # original untouched


class _Block:
    def __init__(self, text):
        self.type, self.text = "text", text


class _Resp:
    def __init__(self, text, stop="end_turn"):
        self.content = [_Block(text)]
        self.stop_reason = stop
        self.usage = type("U", (), {"input_tokens": 10, "output_tokens": 5})()


def _llm_with(responses):
    from digest.llm import AnthropicLLM

    llm = AnthropicLLM.__new__(AnthropicLLM)
    from collections import defaultdict

    llm.usage = defaultdict(lambda: {"calls": 0, "input": 0, "output": 0})
    sent = []

    class _Messages:
        def create(self, **kw):
            sent.append(kw)
            return responses.pop(0)

    llm._client = type("C", (), {"messages": _Messages()})()
    return llm, sent


def test_anthropic_llm_uses_structured_outputs_and_retries():
    ok = json.dumps({"articles": [{"index": 0, "items": [ITEM]}]})
    llm, sent = _llm_with([_Resp('{"articles": [', stop="max_tokens"), _Resp(ok)])
    out = llm.structured(model="m", system="s", prompt="p", tool_name="report_items", schema=SCHEMA, max_tokens=100)
    assert out["articles"][0]["items"][0]["name"] == "Model Z"
    assert "tools" not in sent[0] and "tool_choice" not in sent[0]
    assert sent[0]["extra_body"]["output_config"]["format"]["type"] == "json_schema"
    assert [kw["max_tokens"] for kw in sent] == [100, 200]  # retry with a bigger budget
    assert llm.usage["m"]["calls"] == 2


def test_coerce_rejects_unrepairable_output():
    with pytest.raises(MalformedOutput):
        coerce_to_schema({"articles": "not json at all"}, SCHEMA)
    with pytest.raises(MalformedOutput):
        coerce_to_schema({"articles": ["a string, not an object"]}, SCHEMA)


def test_extract_handles_stringified_output():
    llm = FakeLLM({"report_items": lambda p: {"articles": json.dumps([{"index": "0", "items": [ITEM]}])}})
    mentions = extract_mentions([ARTICLE], CFG, llm)
    assert [(m.name, m.url) for m in mentions] == [("Model Z", "https://lab.ai/z")]


def test_extract_skips_a_batch_with_unrepairable_output():
    llm = FakeLLM({"report_items": lambda p: {"articles": "garbage"}})
    assert extract_mentions([ARTICLE], CFG, llm) == []


def test_clean_url():
    from digest.http import clean_url

    assert (clean_url("https://blog.google/x/?utm_source=deepmind.google&utm_medium=referral&utm_content=")
            == "https://blog.google/x/")
    assert clean_url("https://a.com/p?id=3&utm_campaign=z#frag") == "https://a.com/p?id=3"

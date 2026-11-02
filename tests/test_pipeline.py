import json
from datetime import datetime, timezone

import pytest

from agent import dedup, llm, render
from agent.collectors import arxiv, hackernews, ieee_toc, openalex, rss, web_search
from agent.models import Item
from agent.util import compile_keywords, matches_keywords, parse_date

NOW = datetime(2026, 9, 14, 11, tzinfo=timezone.utc)

ARXIV_RSS = b"""<?xml version="1.0"?><rss xmlns:arxiv="http://arxiv.org/schemas/atom" xmlns:dc="http://purl.org/dc/elements/1.1/" version="2.0"><channel><title>cs.AR</title>
<item><title>A 12-bit SAR ADC with LLM-Guided Sizing</title><link>https://arxiv.org/abs/2609.00001</link>
<description>arXiv:2609.00001v1 Announce Type: new
Abstract: We present a SAR ADC.</description><guid>oai:arXiv.org:2609.00001v1</guid>
<pubDate>Mon, 14 Sep 2026 00:00:00 -0400</pubDate><arxiv:announce_type>new</arxiv:announce_type><dc:creator>A. One, B. Two</dc:creator></item>
<item><title>Old paper revised</title><link>https://arxiv.org/abs/2401.00002</link><description>arXiv:2401.00002v3 Announce Type: replace
Abstract: x</description><arxiv:announce_type>replace</arxiv:announce_type></item>
</channel></rss>"""


def test_arxiv_rss_parses_new_and_skips_replacements():
    items = arxiv.parse_rss(ARXIV_RSS, "cs.AR")
    assert len(items) == 1
    it = items[0]
    assert it.arxiv_id == "2609.00001"
    assert it.abstract == "We present a SAR ADC."
    assert it.authors == ["A. One", "B. Two"]


def test_ieee_toc_skips_front_matter():
    xml = b"""<rss version="2.0"><channel><title>JSSC</title>
    <item><title>Table of Contents</title><link>http://ieeexplore.ieee.org/document/1</link></item>
    <item><title>Corrections to "X"</title><link>http://ieeexplore.ieee.org/document/2</link></item>
    <item><title>A 28-nm Fractional-N PLL</title><link>http://ieeexplore.ieee.org/document/3</link>
    <pubDate>FRI, 28 AUG 2026 09:16:53 -0400</pubDate><authors>A;B;</authors></item></channel></rss>"""
    items = ieee_toc.parse(xml, "IEEE JSSC")
    assert [i.title for i in items] == ["A 28-nm Fractional-N PLL"]
    assert items[0].url.startswith("https://")


def test_openalex_rebuilds_abstract_and_doi():
    data = {"results": [{
        "id": "https://openalex.org/W1", "doi": "https://doi.org/10.1109/JSSC.2026.1",
        "title": "An LDO", "publication_date": "2026-09-10",
        "primary_location": {"source": {"display_name": "IEEE JSSC"}},
        "authorships": [{"author": {"display_name": "Ada"}}],
        "abstract_inverted_index": {"low": [0], "dropout": [1], "regulator": [2]},
    }]}
    it = openalex.parse(data)[0]
    assert it.abstract == "low dropout regulator"
    assert it.doi == "10.1109/JSSC.2026.1"
    assert it.source == "IEEE JSSC"


def test_rss_and_hn_parsers():
    feed = b"""<rss version="2.0"><channel><item><title>New &amp; improved LDO</title><link>https://ex.com/a?utm_source=rss</link>
    <description>&lt;p&gt;Body&lt;/p&gt;</description><pubDate>Sun, 13 Sep 2026 10:00:00 +0000</pubDate></item></channel></rss>"""
    it = rss.parse(feed, "Blog")[0]
    assert it.title == "New & improved LDO" and it.abstract == "Body"
    hn = hackernews.parse({"hits": [{"title": "Analog chips", "objectID": "9", "created_at": "2026-09-13T00:00:00Z"}]})
    assert hn[0].url == "https://news.ycombinator.com/item?id=9"


def test_web_search_results_parsing_is_tolerant():
    text = 'Here you go <results>[{"title":"T","url":"https://x.io/p","source":"x","published":"2026-09-13","description":"d"},{"title":"bad","url":"javascript:1"}]</results>'
    items = web_search.parse_results(text)
    assert len(items) == 1 and items[0].source == "Web: x"
    assert web_search.parse_results("<results>not json</results>") == []
    assert web_search.parse_results("no tags") == []
    # code fences, an earlier mention of the tag, and trailing prose are tolerated
    messy = 'I will put them in <results></results> tags.\n<results>\n```json\n[{"title":"A","url":"https://a.io"}]\n```\n</results>\nDone.'
    assert [i.title for i in web_search.parse_results(messy)] == ["A"]


def test_normalize_url_strips_tracking():
    assert dedup.normalize_url("https://www.ex.com/a/?utm_source=rss&id=3") == "ex.com/a?id=3"


def test_dedup_run_merges_arxiv_and_journal_versions():
    a = Item(title="A Very Long Title About Analog Sizing With RL", url="https://arxiv.org/abs/2609.1", source="arXiv", kind="paper", abstract="short")
    b = Item(title="A very long title about analog sizing with RL!", url="https://doi.org/10.1/x", source="JSSC", kind="paper", abstract="a much longer abstract")
    out = dedup.dedup_run([a, b])
    assert len(out) == 1 and out[0].source == "JSSC"


def test_seen_store_roundtrip(tmp_path):
    store = dedup.SeenStore(tmp_path / "seen.json")
    it = Item(title="Some sufficiently long analog title here", url="https://ex.com/p", source="s", kind="news")
    assert not store.is_seen(it)
    store.add([it], NOW)
    store.save()
    again = dedup.SeenStore(tmp_path / "seen.json")
    assert again.is_seen(Item(title="other", url="https://www.ex.com/p/", source="s", kind="news"))


def test_keywords_whole_word_for_short_tokens():
    pat = compile_keywords(["ADC", "RF", "mixed-signal"])
    assert matches_keywords(pat, "A 10-bit ADCs survey")
    assert matches_keywords(pat, "Mixed-Signal verification")
    assert not matches_keywords(pat, "BRFSS health data")


def test_parse_date_variants():
    assert parse_date("2026-09-10").tzinfo is not None
    assert parse_date("FRI, 28 AUG 2026 09:16:53 -0400").hour == 13
    assert parse_date("garbage") is None


def test_strict_schema_is_self_contained():
    schema = llm._strict_schema(llm.TriageResult)
    dumped = json.dumps(schema)
    assert "$ref" not in dumped and "$defs" not in dumped
    assert schema["properties"]["verdicts"]["items"]["additionalProperties"] is False


class FakeBlock:
    type = "text"

    def __init__(self, text):
        self.text = text


class FakeResponse:
    def __init__(self, text, stop_reason="end_turn"):
        self.content = [FakeBlock(text)]
        self.stop_reason = stop_reason
        self.usage = None


class FakeClient:
    def __init__(self, payloads):
        self.payloads = list(payloads)
        self.messages = self

    def create(self, **kwargs):
        p = self.payloads.pop(0)
        if isinstance(p, Exception):
            raise p
        return FakeResponse(json.dumps(p))


def test_triage_applies_verdicts_and_clamps_scores():
    items = [Item(title=f"t{i}", url=f"https://e/{i}", source="s", kind="paper") for i in range(2)]
    client = FakeClient([{"verdicts": [
        {"id": 0, "relevant": True, "category": "AMS Design", "subtopic": "PLL & clocking", "score": 9, "reason": "r"},
        {"id": 1, "relevant": False, "category": "Industry & Discussion", "subtopic": "Other", "score": 1, "reason": "r"},
    ]}])
    warnings = []
    llm.triage(client, items, model="m", batch_size=10, warn=warnings.append)
    assert items[0].score == 5 and items[0].relevant
    assert items[1].relevant is False
    assert warnings == []


def test_triage_bad_output_leaves_items_unclassified():
    items = [Item(title="t", url="https://e/1", source="s", kind="paper")]
    client = FakeClient([{"wrong": 1}, {"wrong": 2}])
    warnings = []
    llm.triage(client, items, model="m", batch_size=10, warn=warnings.append)
    assert items[0].relevant is None and len(warnings) == 1


def _verdict(i, score=4):
    return {"id": i, "relevant": True, "category": "AMS Design", "subtopic": "PLL & clocking",
            "score": score, "reason": "r"}


def test_triage_resends_items_a_successful_batch_skipped():
    items = [Item(title=f"t{i}", url=f"https://e/{i}", source="s", kind="paper") for i in range(3)]
    # First call answers only item 0; the retry carries the two it skipped.
    client = FakeClient([{"verdicts": [_verdict(0)]},
                         {"verdicts": [_verdict(1), _verdict(2)]}])
    warnings = []
    llm.triage(client, items, model="m", batch_size=10, warn=warnings.append)
    assert all(i.relevant for i in items)
    assert warnings == []


def test_triage_warns_when_items_stay_unscored():
    items = [Item(title=f"t{i}", url=f"https://e/{i}", source="s", kind="paper") for i in range(2)]
    client = FakeClient([{"verdicts": [_verdict(0)]}, {"verdicts": []}])
    warnings = []
    llm.triage(client, items, model="m", batch_size=10, warn=warnings.append)
    assert items[0].relevant and items[1].relevant is None
    assert len(warnings) == 1 and "no verdict for 1 item" in warnings[0]


def test_render_groups_by_category_and_subtopic():
    ams = [Item(title=f"PLL paper {n}", url=f"https://e/{n}", source="JSSC", kind="paper", category="AMS Design",
                subtopic="PLL & clocking" if n % 2 else "Data converters", score=4, tldr="x") for n in range(6)]
    b = Item(title="RL sizing", url="https://e/r", source="arXiv", kind="paper", category="AI/ML for AMS", subtopic="Circuit sizing & optimization", score=5, tldr="<b>y</b>")
    html, md, text = render.render(ams + [b], low=[], now=NOW, scanned=10, sources_ok=3, warnings=["reddit: 429"], llm=True, subject="s")
    assert html.index("AI/ML for AMS") < html.index("AMS Design")
    assert "&lt;b&gt;y&lt;/b&gt;" in html          # item text is escaped in HTML
    assert "## AI/ML for AMS (1)" in md and "### PLL &amp; clocking" not in md and "### PLL & clocking" in md
    assert "### Circuit sizing" not in md          # small sections get no subheadings
    assert "reddit: 429" in html


def test_usage_summary_estimates_cost():
    from types import SimpleNamespace
    from agent import usage
    usage._totals.clear()
    usage.record("claude-sonnet-5", SimpleNamespace(input_tokens=1_000_000, output_tokens=100_000, cache_read_input_tokens=0,
                                                   cache_creation_input_tokens=0, server_tool_use=SimpleNamespace(web_search_requests=10)))
    line, cost = usage.summary()
    assert abs(cost - (2.0 + 1.0 + 0.10)) < 1e-6 and "10 searches" in line


def _scored(title, category, subtopic, score, kind="paper"):
    return Item(title=title, url=f"https://e/{title}", source="s", kind=kind,
                category=category, subtopic=subtopic, score=score, relevant=True, tldr="x")


DELIVERY_CFG = {"delivery": {
    "default": {"min_score": 3, "min_score_by_kind": {"code": 4}, "exploration": True, "exploration_min_score": 5, "exploration_max_items": 3},
    "profiles": {"converters": {"label": "Data converters", "subtopics": ["Data converters"]},
                 "tools": {"categories": ["Tools & Code"]}}}}


def test_delivery_routes_by_profile_and_threshold():
    from agent import delivery
    items = [
        _scored("adc", "AMS Design", "Data converters", 4),
        _scored("pll", "AMS Design", "PLL & clocking", 5),
        _scored("weak", "AMS Design", "Data converters", 2),
        _scored("repo", "Tools & Code", "Simulators & design flows", 3, kind="code"),
    ]
    groups = {g["profile"].name: g for g in delivery.route(
        items, DELIVERY_CFG, "a@x.com, b@x.com:converters, c@x.com:tools")}
    assert [i.title for i in groups["default"]["items"]] == ["adc", "pll"]      # score 2 dropped, code needs 4
    conv = groups["converters"]
    assert [i.title for i in conv["items"]] == ["adc"]
    assert [i.title for i in conv["exploration"]] == ["pll"]                    # off-topic but scored 5
    tools = groups["tools"]
    assert tools["items"] == []                                                 # code item scored 3 < 4
    assert [i.title for i in tools["exploration"]] == ["pll"]                   # only score-5 crosses over


def test_unknown_profile_falls_back_to_default():
    from agent import delivery
    groups = delivery.route([_scored("adc", "AMS Design", "Data converters", 4)], DELIVERY_CFG, "a@x.com:nope")
    assert groups[0]["profile"].name == "default" and groups[0]["recipients"] == ["a@x.com"]


def test_ieee_api_parse():
    from agent.collectors import ieee_api
    data = {"articles": [{"title": "A 12-bit SAR ADC", "doi": "10.1109/JSSC.2026.9",
                          "html_url": "https://ieeexplore.ieee.org/document/99",
                          "publication_title": "IEEE Journal of Solid-State Circuits",
                          "publication_date": "October 2026", "abstract": "We present...",
                          "authors": {"authors": [{"full_name": "A. One"}, {"full_name": "B. Two"}]}},
                         {"title": "", "doi": "x"}]}
    items = ieee_api.parse(data, "JSSC")
    assert len(items) == 1
    assert items[0].doi == "10.1109/JSSC.2026.9" and items[0].authors == ["A. One", "B. Two"]
    assert items[0].source == "IEEE Journal of Solid-State Circuits"


def test_provider_detection():
    assert llm.provider_of("claude-haiku-4-5") == "anthropic"
    assert llm.provider_of("deepseek-chat") == "deepseek"
    assert llm.provider_of("deepseek-reasoner") == "deepseek"


def test_usage_handles_openai_style_usage():
    from types import SimpleNamespace
    from agent import usage
    usage._totals.clear()
    usage.record("deepseek-chat", SimpleNamespace(prompt_tokens=1_000_000, completion_tokens=200_000,
                                                  server_tool_use=None))
    line, cost = usage.summary()
    assert abs(cost - (0.28 + 0.2 * 0.42)) < 1e-6, line

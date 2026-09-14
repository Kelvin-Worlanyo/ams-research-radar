"""Catch-all discovery using Claude's server-side web search tool."""
from __future__ import annotations

import json
import re
from datetime import timedelta
from pathlib import Path

import anthropic

from ..models import Item
from ..util import clean_text, parse_date
from . import Context

WEB_SEARCH_TOOL = {"type": "web_search_20260209", "name": "web_search"}
_RESULTS_RE = re.compile(r"<results>(.*?)</results>", re.DOTALL)

PROMPT = """Today is {today}. You are a research scout for an analog/mixed-signal (AMS) integrated circuit design research group.

Use web search to find items published or announced since {since} about:
- analog / mixed-signal / RF / power-management IC design (data converters, PLLs, amplifiers, regulators, transceivers, sensor front-ends, ...)
- AI/ML applied to analog or mixed-signal circuit design (sizing, topology generation, layout automation, LLM agents for circuits, surrogate models, ...)
- new open-source AMS EDA tools, datasets, or benchmarks

Search suggestions:
{queries}

Only include specific items (a paper, article, blog post, product/tool release, repository) with a direct URL and a publication date on or after {since}. Aim for 5-20 items; quality over quantity. Skip generic landing pages, job posts, market reports, and anything older.

When done, output ONLY a JSON array wrapped in <results></results> tags. Each element:
{{"title": str, "url": str, "source": str (site or venue), "published": "YYYY-MM-DD" or null, "description": str (1-2 sentences, factual)}}
If nothing qualifies, output <results>[]</results>."""


def _extract_json_array(text: str):
    """Find the JSON array in the model's answer, tolerating code fences and stray prose."""
    blocks = _RESULTS_RE.findall(text)
    candidates = [b for b in reversed(blocks)] + [text]  # prefer the last <results> block
    for chunk in candidates:
        chunk = re.sub(r"```(?:json)?", "", chunk).strip()
        start, end = chunk.find("["), chunk.rfind("]")
        if start == -1 or end <= start:
            continue
        try:
            rows = json.loads(chunk[start:end + 1])
        except json.JSONDecodeError:
            continue
        if isinstance(rows, list):
            return rows
    return None


def parse_results(text: str) -> list[Item]:
    rows = _extract_json_array(text) or []
    items = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        url = str(r.get("url") or "")
        title = clean_text(r.get("title"), 400)
        if not title or not url.startswith(("http://", "https://")):
            continue
        items.append(Item(
            title=title,
            url=url,
            source=f"Web: {clean_text(r.get('source'), 80) or 'search'}",
            kind="web",
            published=parse_date(r.get("published")),
            abstract=clean_text(r.get("description"), 800),
            prefilter=False,
        ))
    return items


def collect(cfg: dict, ctx: Context) -> list[Item]:
    if not cfg.get("enabled", True):
        return []
    if ctx.anthropic is None:
        ctx.warn("Web search: skipped (LLM disabled or no API key)")
        return []

    client: anthropic.Anthropic = ctx.anthropic  # type: ignore[assignment]
    prompt = PROMPT.format(
        today=ctx.now.date().isoformat(),
        since=(ctx.now - timedelta(days=cfg.get("lookback_days", 7))).date().isoformat(),
        queries="\n".join(f"- {q}" for q in cfg.get("queries", [])),
    )
    messages: list[dict] = [{"role": "user", "content": prompt}]
    tools = [{**WEB_SEARCH_TOOL, "max_uses": cfg.get("max_uses", 8)}]

    response = None
    for _ in range(4):  # resume server-side pause_turn a few times at most
        response = client.messages.create(
            model=ctx.models.get("web_search", "claude-sonnet-5"),
            max_tokens=16000,
            output_config={"effort": "medium"},
            tools=tools,
            messages=messages,
        )
        if response.stop_reason != "pause_turn":
            break
        messages = [messages[0], {"role": "assistant", "content": response.content}]

    if response is None or response.stop_reason in ("refusal", "pause_turn"):
        ctx.warn(f"Web search: no usable response ({getattr(response, 'stop_reason', None)})")
        return []
    text = "".join(b.text for b in response.content if b.type == "text")
    raw_path = Path(__file__).resolve().parents[2] / "output" / "web_search_raw.txt"
    raw_path.parent.mkdir(exist_ok=True)
    raw_path.write_text(f"stop_reason={response.stop_reason}\n\n{text}")

    items = parse_results(text)
    if not items:
        if _extract_json_array(text) == []:
            ctx.warn("Web search: model reported no qualifying items")
        else:
            ctx.warn(f"Web search: could not parse results (stop_reason={response.stop_reason}, {len(text)} chars)")
    return items

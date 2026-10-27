"""Catch-all discovery using Claude's server-side web search tool."""
from __future__ import annotations

import json
import re
from datetime import timedelta
from pathlib import Path

import anthropic

from .. import usage
from ..models import Item
from ..util import clean_text, parse_date
from . import Context

WEB_SEARCH_TOOL = {"type": "web_search_20260209", "name": "web_search"}
WEB_FETCH_TOOL = {"type": "web_fetch_20260209", "name": "web_fetch"}
_RESULTS_RE = re.compile(r"<results>(.*?)</results>", re.DOTALL)

PROMPT = """Today is {today}. You are a research scout for an analog/mixed-signal (AMS) integrated circuit design research group.

Find specific items published or announced since {since} about:
- analog / mixed-signal / RF / power-management IC design (data converters, PLLs, amplifiers, regulators, transceivers, sensor front-ends, ...)
- AI/ML applied to analog or mixed-signal circuit design (sizing, topology generation, layout automation, LLM agents for circuits, surrogate models, ...)
- new open-source AMS EDA tools, datasets, or benchmarks

Step 1 - use web_fetch on these listing pages (skip any that fail) and pick out recent, relevant posts:
{pages}

Step 2 - use web_search to fill gaps, e.g.:
{queries}

Only include specific items (a paper, article, blog post, product/tool release, repository) with a direct URL, published on or after {since} when a date is visible. Skip generic landing pages, job posts, webinars, market reports, and anything older. Quality over quantity.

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


def _run_search(client, model: str, prompt: str, tools: list[dict]):
    """Run one search conversation. Returns (answer text, tool error codes, number of searches, stop_reason)."""
    messages: list[dict] = [{"role": "user", "content": prompt}]
    content: list = []
    response = None
    for _ in range(4):  # resume server-side pause_turn a few times at most
        response = client.messages.create(
            model=model,
            max_tokens=16000,
            output_config={"effort": "medium"},
            tools=tools,
            messages=messages,
        )
        usage.record(model, response.usage)
        content.extend(response.content)
        if response.stop_reason != "pause_turn":
            break
        messages = [messages[0], {"role": "assistant", "content": response.content}]

    errors, searches = [], 0
    for block in content:
        if block.type == "web_search_tool_result":
            searches += 1
            if not isinstance(block.content, list):  # error results are an object, successes a list
                errors.append(str(getattr(block.content, "error_code", "unknown_error")))
    stop = getattr(response, "stop_reason", None)
    if stop == "refusal":
        return "", errors, searches, stop
    text = "".join(b.text for b in (response.content if response else []) if b.type == "text")
    return text, errors, searches, stop


def collect(cfg: dict, ctx: Context) -> list[Item]:
    if not cfg.get("enabled", True):
        return []
    if ctx.anthropic is None:
        ctx.warn("Web search: skipped (LLM disabled or no API key)")
        return []
    weekdays = cfg.get("weekdays")
    if weekdays and not ctx.force_web_search and ctx.now.strftime("%a") not in weekdays:
        return []  # not a web-search day

    model = ctx.models.get("web_search", "claude-sonnet-5")
    from ..llm import provider_of
    if provider_of(model) != "anthropic":
        ctx.warn(f"Web search: skipped ({model} has no server-side search tool)")
        return []
    client: anthropic.Anthropic = ctx.anthropic  # type: ignore[assignment]
    prompt = PROMPT.format(
        today=ctx.now.date().isoformat(),
        since=(ctx.now - timedelta(days=cfg.get("lookback_days", 7))).date().isoformat(),
        queries="\n".join(f"- {q}" for q in cfg.get("queries", [])),
        pages="\n".join(f"- {u}" for u in cfg.get("pages", [])),
    )
    raw_path = Path(__file__).resolve().parents[2] / "output" / "web_search_raw.txt"
    raw_path.parent.mkdir(exist_ok=True)
    log_lines: list[str] = []

    text, errors, searches = "", [], 0
    # The dynamic-filtering tool version is preferred; fall back to the basic one if it errors out.
    for tool_type in (WEB_SEARCH_TOOL["type"], "web_search_20250305"):
        tools = [{"type": tool_type, "name": "web_search", "max_uses": cfg.get("max_uses", 12)}]
        if tool_type == WEB_SEARCH_TOOL["type"] and cfg.get("pages"):
            tools.append({**WEB_FETCH_TOOL, "max_uses": cfg.get("max_fetches", 8),
                          "max_content_tokens": cfg.get("max_content_tokens", 25000)})
        text, errors, searches, stop = _run_search(client, model, prompt, tools)
        log_lines.append(f"[{tool_type}] stop_reason={stop} searches={searches} errors={errors}")
        if searches > 0 and len(errors) < searches:
            break

    raw_path.write_text("\n".join(log_lines) + "\n\n" + text)
    if errors and searches and len(errors) >= searches:
        ctx.warn(f"Web search: every search failed ({', '.join(sorted(set(errors)))})")
        return []

    items = parse_results(text)
    if not items:
        if _extract_json_array(text) == []:
            ctx.warn("Web search: model reported no qualifying items")
        else:
            ctx.warn(f"Web search: could not parse results ({len(text)} chars)")
    return items

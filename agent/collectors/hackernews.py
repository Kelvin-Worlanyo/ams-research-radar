"""Hacker News via the Algolia search API."""
from __future__ import annotations

from ..models import Item
from ..util import clean_text, get_with_retry, parse_date
from . import Context

API_URL = "https://hn.algolia.com/api/v1/search_by_date"


def parse(data: dict) -> list[Item]:
    items = []
    for h in data.get("hits", []):
        title = clean_text(h.get("title"), 400)
        if not title:
            continue
        hn_link = f"https://news.ycombinator.com/item?id={h.get('objectID')}"
        items.append(Item(
            title=title,
            url=h.get("url") or hn_link,
            source="Hacker News",
            kind="discussion",
            published=parse_date(h.get("created_at")),
            abstract=clean_text(h.get("story_text"), 1000) + f" (HN discussion: {hn_link}, {h.get('points', 0)} points)",
            authors=[h.get("author", "")],
        ))
    return items


def collect(cfg: dict, ctx: Context) -> list[Item]:
    items: list[Item] = []
    ts = int(ctx.floor("hackernews", ctx.since).timestamp())
    for q in cfg.get("queries", []):
        params = {"query": q, "tags": "story", "numericFilters": f"created_at_i>{ts}", "hitsPerPage": 50}
        try:
            resp = get_with_retry(ctx.http, API_URL, params=params)
            got = parse(resp.json())
            ctx.count("Hacker News", examined=len(got), kept=len(got))
            for i in got:
                ctx.observe("hackernews", i.published)
            items.extend(got)
        except Exception as exc:  # noqa: BLE001
            ctx.warn(f"Hacker News '{q}': {exc}")
    for i in items:
        i.prefilter = cfg.get("prefilter", True)
    return items

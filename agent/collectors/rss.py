"""Generic RSS/Atom collector for industry blogs and news sites."""
from __future__ import annotations

import feedparser

from ..models import Item
from ..util import clean_text, get_with_retry, parse_date
from . import Context, within


def parse(content: bytes, name: str, kind: str = "news") -> list[Item]:
    items = []
    for e in feedparser.parse(content).entries:
        title = clean_text(e.get("title"), 400)
        link = e.get("link")
        if not title or not link:
            continue
        tags = ", ".join(t.get("term", "") for t in e.get("tags", []) if t.get("term"))
        abstract = clean_text(e.get("summary"), 1500)
        items.append(Item(
            title=title,
            url=link,
            source=name,
            kind=kind,
            published=parse_date(e.get("published") or e.get("updated")),
            abstract=f"{abstract} [tags: {tags}]" if tags else abstract,
            authors=[e["author"]] if e.get("author") else [],
        ))
    return items


def collect(cfg: dict, ctx: Context) -> list[Item]:
    items: list[Item] = []
    for name, feed in (cfg or {}).items():
        try:
            resp = get_with_retry(ctx.http, feed["url"])
            for i in parse(resp.content, name):
                if within(i.published, ctx.since):
                    i.prefilter = feed.get("prefilter", True)
                    items.append(i)
        except Exception as exc:  # noqa: BLE001
            ctx.warn(f"RSS {name}: {exc}")
    return items

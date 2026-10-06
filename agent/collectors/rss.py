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
            got = parse(resp.content, name)
            floor = ctx.floor(f"rss:{name}", ctx.since)
            fresh = []
            for i in got:
                if i.published is not None and i.published < floor:
                    break          # feeds are newest-first; everything below is older
                i.prefilter = feed.get("prefilter", True)
                fresh.append(i)
                ctx.observe(f"rss:{name}", i.published)
            ctx.count(name, examined=len(got), kept=len(fresh))
            items.extend(fresh)
        except Exception as exc:  # noqa: BLE001
            ctx.warn(f"RSS {name}: {exc}")
    return items

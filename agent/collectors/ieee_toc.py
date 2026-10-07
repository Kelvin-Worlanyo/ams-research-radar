"""IEEE Xplore 'new table of contents' RSS feeds for key journals."""
from __future__ import annotations

import os
import re
import time
from datetime import timedelta

import feedparser

from ..models import Item
from ..util import clean_text, get_with_retry, parse_date
from . import Context, within

TOC_URL = "https://ieeexplore.ieee.org/rss/TOC{punumber}.XML"
_SKIP = re.compile(
    r"^(table of contents|front cover|back cover|blank page|editorial|corrections? to|erratum|"
    r"information for authors|ieee .* (society|information)|guest editorial|call for papers|"
    r"\[?front matter|masthead|announcement)",
    re.IGNORECASE,
)


def parse(content: bytes, journal: str) -> list[Item]:
    items = []
    for e in feedparser.parse(content).entries:
        title = clean_text(e.get("title"), 400)
        if not title or _SKIP.search(title):
            continue
        authors = [a.strip() for a in (e.get("authors") or e.get("author") or "").split(";") if a.strip()] \
            if isinstance(e.get("authors") or e.get("author"), str) else []
        items.append(Item(
            title=title,
            url=e.get("link", "").replace("http://", "https://"),
            source=journal,
            kind="paper",
            published=parse_date(e.get("published")),
            abstract=clean_text(e.get("summary"), 2500),
            authors=authors[:12],
        ))
    return items


def collect(cfg: dict, ctx: Context) -> list[Item]:
    if os.environ.get("IEEE_API_KEY") and not cfg.get("always", False):
        return []   # the metadata API covers these venues better; feeds remain the fallback
    # TOC feeds list a whole issue; papers first appeared online weeks earlier.
    since = ctx.now - timedelta(days=cfg.get("lookback_days", 45))
    items: list[Item] = []
    for n, (punumber, journal) in enumerate((cfg.get("feeds") or {}).items()):
        if n:
            time.sleep(cfg.get("delay_seconds", 2))  # hammering all 8 feeds at once triggers blocking
        try:
            resp = get_with_retry(ctx.http, TOC_URL.format(punumber=punumber))
            got = parse(resp.content, journal)
            floor = ctx.floor(f"ieee:{punumber}", since)
            fresh = [i for i in got if within(i.published, floor)]
            ctx.count(journal, examined=len(got), kept=len(fresh))
            for i in fresh:
                ctx.observe(f"ieee:{punumber}", i.published)
            items.extend(fresh)
        except Exception as exc:  # noqa: BLE001
            ctx.warn(f"IEEE TOC {journal}: {exc}")
    for i in items:
        i.prefilter = cfg.get("prefilter", False)
    return items

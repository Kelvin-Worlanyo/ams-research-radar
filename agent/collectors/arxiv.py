"""arXiv: daily new-submission RSS per category, plus a keyword API search."""
from __future__ import annotations

import re
import time
from urllib.parse import quote

import feedparser

from ..models import Item
from ..util import clean_text, get_with_retry, parse_date
from . import Context, within

RSS_URL = "https://rss.arxiv.org/rss/{cat}"
API_URL = "https://export.arxiv.org/api/query?search_query={q}&sortBy=submittedDate&sortOrder=descending&max_results=150"
_ID_RE = re.compile(r"(\d{4}\.\d{4,5})(v\d+)?")
_ABSTRACT_PREFIX = re.compile(r"^arXiv:\S+\s+Announce Type:\s*\S+\s*Abstract:\s*", re.IGNORECASE)


def arxiv_id(text: str) -> str | None:
    m = _ID_RE.search(text or "")
    return m.group(1) if m else None


def _authors(entry) -> list[str]:
    raw = entry.get("author") or ""
    return [a.strip() for a in raw.split(",") if a.strip()][:12]


def parse_rss(content: bytes, category: str) -> list[Item]:
    items = []
    for e in feedparser.parse(content).entries:
        if e.get("arxiv_announce_type", "new") not in ("new", "cross"):
            continue  # skip replacements of old papers
        abstract = _ABSTRACT_PREFIX.sub("", clean_text(e.get("summary"), 2500))
        items.append(Item(
            title=clean_text(e.get("title"), 400),
            url=e.get("link", ""),
            source=f"arXiv {category}",
            kind="paper",
            published=parse_date(e.get("published")),
            abstract=abstract,
            authors=_authors(e),
            arxiv_id=arxiv_id(e.get("link", "") or e.get("id", "")),
        ))
    return items


def parse_api(content: bytes) -> list[Item]:
    items = []
    for e in feedparser.parse(content).entries:
        link = e.get("link") or e.get("id", "")
        aid = arxiv_id(e.get("id", ""))
        items.append(Item(
            title=clean_text(e.get("title"), 400),
            url=f"https://arxiv.org/abs/{aid}" if aid else link,
            source="arXiv (search)",
            kind="paper",
            published=parse_date(e.get("published")),
            abstract=clean_text(e.get("summary"), 2500),
            authors=[a.get("name", "") for a in e.get("authors", [])][:12],
            arxiv_id=aid,
        ))
    return items


def collect(cfg: dict, ctx: Context) -> list[Item]:
    prefilter = cfg.get("prefilter", True)
    items: list[Item] = []
    for cat in cfg.get("categories", []):
        key = f"arxiv:{cat}"
        floor = ctx.floor(key, ctx.since)
        try:
            resp = get_with_retry(ctx.http, RSS_URL.format(cat=cat))
            got = parse_rss(resp.content, cat)
            fresh = [i for i in got if within(i.published, floor)]
            ctx.count(f"arXiv {cat}", examined=len(got), kept=len(fresh))
            for i in fresh:
                ctx.observe(key, i.published)
            items.extend(fresh)
        except Exception as exc:  # noqa: BLE001 - one category failing shouldn't stop the rest
            ctx.warn(f"arXiv RSS {cat}: {exc}")
        time.sleep(1)

    query = " ".join((cfg.get("api_query") or "").split())
    if query:
        try:
            resp = get_with_retry(ctx.http, API_URL.format(q=quote(query)), retries=3, backoff=10)
            got = parse_api(resp.content)          # server-sorted newest-first
            floor = ctx.floor("arxiv:search", ctx.since)
            fresh = []
            for i in got:                           # early stop: the list is time-ordered
                if i.published is not None and i.published < floor:
                    break
                fresh.append(i)
                ctx.observe("arxiv:search", i.published)
            ctx.count("arXiv (search)", examined=len(got), kept=len(fresh))
            items.extend(fresh)
        except Exception as exc:  # noqa: BLE001
            ctx.warn(f"arXiv API search: {exc}")

    for i in items:
        i.prefilter = prefilter
    return items

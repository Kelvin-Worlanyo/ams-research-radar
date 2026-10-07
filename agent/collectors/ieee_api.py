"""IEEE Xplore Metadata API: per-venue, date-filtered queries.

Preferred over the table-of-contents feeds when IEEE_API_KEY is set. The feeds re-serve a
whole issue on every run (≈45 entries per journal for ≈1 new item) and only expose papers
once an issue is assembled; the API accepts a server-side date range, so a run retrieves
only what is new, and sees Early Access articles weeks earlier.

Note: the API's sort_field=publication_date / article_number do not order by recency
reliably, so we rely on the date filter rather than on ordering plus early termination.
"""
from __future__ import annotations

import os
import time
from datetime import timedelta

from ..models import Item
from ..util import clean_text, get_with_retry, parse_date
from . import Context

API_URL = "https://ieeexploreapi.ieee.org/api/v1/search/articles"


def parse(data: dict, venue: str) -> list[Item]:
    items = []
    for a in data.get("articles", []):
        title = clean_text(a.get("title"), 400)
        url = a.get("html_url") or a.get("pdf_url") or (f"https://doi.org/{a['doi']}" if a.get("doi") else "")
        if not title or not url:
            continue
        authors = [au.get("full_name", "") for au in ((a.get("authors") or {}).get("authors") or [])][:12]
        items.append(Item(
            title=title,
            url=url,
            source=a.get("publication_title") or venue,
            kind="paper",
            published=parse_date(a.get("publication_date")) or parse_date(a.get("insert_date")),
            abstract=clean_text(a.get("abstract"), 2500),
            authors=authors,
            doi=a.get("doi"),
        ))
    return items


def collect(cfg: dict, ctx: Context) -> list[Item]:
    key = os.environ.get("IEEE_API_KEY")
    if not key:
        ctx.warn("IEEE API: skipped (no IEEE_API_KEY); falling back to TOC feeds")
        return []

    lookback = timedelta(days=cfg.get("lookback_days", 7))
    items: list[Item] = []
    for venue in cfg.get("venues", []):
        key_name = f"ieee_api:{venue}"
        start = ctx.floor(key_name, ctx.now - lookback)
        params = {
            "apikey": key,
            "publication_title": venue,
            "start_date": start.strftime("%Y%m%d"),
            "end_date": ctx.now.strftime("%Y%m%d"),
            "max_records": cfg.get("max_records", 200),
        }
        try:
            resp = get_with_retry(ctx.http, API_URL, params=params)
            data = resp.json()
            got = parse(data, venue)
            ctx.count(f"IEEE API: {venue[:28]}", examined=len(got), kept=len(got))
            for i in got:
                ctx.observe(key_name, i.published)
            items.extend(got)
        except Exception as exc:  # noqa: BLE001
            ctx.warn(f"IEEE API '{venue[:40]}': {exc}")
        time.sleep(cfg.get("delay_seconds", 1))

    for i in items:
        i.prefilter = cfg.get("prefilter", False)
    return items

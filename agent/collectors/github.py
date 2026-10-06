"""GitHub: newly created repositories matching AMS / AI-for-EDA queries."""
from __future__ import annotations

import os
import time
from datetime import timedelta

from ..models import Item
from ..util import clean_text, get_with_retry, parse_date
from . import Context

API_URL = "https://api.github.com/search/repositories"


def parse(data: dict) -> list[Item]:
    items = []
    for r in data.get("items", []):
        if r.get("fork") or r.get("archived"):
            continue
        topics = ", ".join(r.get("topics") or [])
        desc = clean_text(r.get("description"), 800)
        extra = f" Language: {r.get('language') or 'n/a'}. Stars: {r.get('stargazers_count', 0)}."
        if topics:
            extra += f" Topics: {topics}."
        items.append(Item(
            title=r.get("full_name", ""),
            url=r.get("html_url", ""),
            source="GitHub",
            kind="code",
            published=parse_date(r.get("created_at")),
            abstract=(desc + extra).strip(),
            authors=[(r.get("owner") or {}).get("login", "")],
        ))
    return items


def collect(cfg: dict, ctx: Context) -> list[Item]:
    since = ctx.floor("github", ctx.now - timedelta(days=cfg.get("lookback_days", 7))).date().isoformat()
    headers = {"Accept": "application/vnd.github+json"}
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    items: list[Item] = []
    for q in cfg.get("queries", []):
        params = {"q": f"{q} created:>={since}", "sort": "updated", "order": "desc", "per_page": 30}
        try:
            resp = get_with_retry(ctx.http, API_URL, params=params, headers=headers)
            got = parse(resp.json())
            ctx.count("GitHub", examined=len(got), kept=len(got))
            for i in got:
                ctx.observe("github", i.published)
            items.extend(got)
        except Exception as exc:  # noqa: BLE001
            ctx.warn(f"GitHub '{q}': {exc}")
        time.sleep(0.5 if token else 6)  # unauthenticated search: 10 req/min
    for i in items:
        i.prefilter = cfg.get("prefilter", False)
    return items

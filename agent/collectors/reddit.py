"""Reddit subreddit RSS (best-effort: Reddit often rate-limits cloud IPs)."""
from __future__ import annotations

import time

from . import Context, within
from .rss import parse as parse_feed
from ..models import Item
from ..util import get_with_retry

RSS_URL = "https://www.reddit.com/r/{sub}/new/.rss?limit=50"


def collect(cfg: dict, ctx: Context) -> list[Item]:
    items: list[Item] = []
    for sub, opts in (cfg.get("subreddits") or {}).items():
        try:
            resp = get_with_retry(ctx.http, RSS_URL.format(sub=sub), retries=2, backoff=8)
            for i in parse_feed(resp.content, f"r/{sub}", kind="discussion"):
                if within(i.published, ctx.since):
                    i.prefilter = (opts or {}).get("prefilter", True)
                    items.append(i)
        except Exception as exc:  # noqa: BLE001
            ctx.warn(f"Reddit r/{sub}: {exc}")
        time.sleep(3)
    return items

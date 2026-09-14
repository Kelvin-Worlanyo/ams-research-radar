"""Deduplication: within a run and against everything already delivered (state/seen.json)."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit

from .collectors.arxiv import arxiv_id as extract_arxiv_id
from .models import Item

_TRACKING = re.compile(r"^(utm_|fbclid|gclid|mc_|ref$|source$|rss$)")
_KIND_RANK = {"paper": 0, "code": 1, "news": 2, "web": 3, "discussion": 4}


def normalize_url(url: str) -> str:
    parts = urlsplit(url.strip())
    host = parts.netloc.lower().removeprefix("www.").removeprefix("m.")
    path = parts.path.rstrip("/")
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query) if not _TRACKING.match(k.lower())])
    return f"{host}{path}" + (f"?{query}" if query else "")


def title_key(title: str) -> str:
    norm = re.sub(r"[^a-z0-9]+", "", title.lower())
    return hashlib.sha1(norm.encode()).hexdigest()[:16]


def keys_for(item: Item) -> list[str]:
    keys = []
    if item.doi:
        keys.append(f"doi:{item.doi.lower()}")
    aid = item.arxiv_id or (extract_arxiv_id(item.url) if "arxiv.org" in item.url else None)
    if aid:
        keys.append(f"arxiv:{aid}")
    if item.url:
        keys.append(f"url:{normalize_url(item.url)}")
    if len(item.title) >= 25:  # short titles ("Question about LDOs") collide too easily
        keys.append(f"title:{title_key(item.title)}")
    return keys


def dedup_run(items: list[Item]) -> list[Item]:
    """Merge duplicates found by several collectors, preferring the richest record."""
    items = sorted(items, key=lambda i: (_KIND_RANK.get(i.kind, 9), -len(i.abstract)))
    seen: set[str] = set()
    out = []
    for item in items:
        keys = keys_for(item)
        if any(k in seen for k in keys):
            continue
        seen.update(keys)
        out.append(item)
    return out


class SeenStore:
    def __init__(self, path: Path, retention_days: int = 365):
        self.path = path
        self.retention_days = retention_days
        self.data: dict[str, str] = {}
        if path.exists():
            self.data = json.loads(path.read_text() or "{}")

    def is_seen(self, item: Item) -> bool:
        return any(k in self.data for k in keys_for(item))

    def add(self, items: list[Item], when: datetime) -> None:
        stamp = when.date().isoformat()
        for item in items:
            for k in keys_for(item):
                self.data.setdefault(k, stamp)

    def save(self) -> None:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=self.retention_days)).date().isoformat()
        self.data = {k: v for k, v in sorted(self.data.items()) if v >= cutoff}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, indent=0, sort_keys=True) + "\n")

"""Small shared helpers: HTTP, dates, text cleanup, keyword matching."""
from __future__ import annotations

import html
import re
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import httpx

# A plain browser UA: several publishers (IEEE, SemiEngineering) block identifiable bot strings.
USER_AGENT = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36")
DEFAULT_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "application/rss+xml, application/atom+xml, application/xml;q=0.9, text/html;q=0.8, */*;q=0.7",
    "Accept-Language": "en-US,en;q=0.9",
}


# 429 rate limit, 403/418 bot-blocking: all transient for these publishers
RETRY_STATUS = {403, 418, 429}


def http_client(**kwargs) -> httpx.Client:
    headers = {**DEFAULT_HEADERS, **kwargs.pop("headers", {})}
    return httpx.Client(headers=headers, timeout=30, follow_redirects=True, **kwargs)


def get_with_retry(client: httpx.Client, url: str, *, retries: int = 3, backoff: float = 5.0, **kwargs) -> httpx.Response:
    """GET with retry on 429/5xx/network errors. Raises on final failure."""
    last_exc: Exception | None = None
    for attempt in range(retries):
        try:
            resp = client.get(url, **kwargs)
            if resp.status_code in RETRY_STATUS or resp.status_code >= 500:
                raise httpx.HTTPStatusError(f"HTTP {resp.status_code}", request=resp.request, response=resp)
            resp.raise_for_status()
            return resp
        except (httpx.HTTPStatusError, httpx.TransportError) as exc:
            last_exc = exc
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if status is not None and status < 500 and status not in RETRY_STATUS:
                break  # other 4xx won't fix itself
            if attempt < retries - 1:
                time.sleep(backoff * (attempt + 1))
    assert last_exc is not None
    raise last_exc


_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def clean_text(value: str | None, limit: int = 1500) -> str:
    if not value:
        return ""
    text = html.unescape(_TAG_RE.sub(" ", value))
    text = _WS_RE.sub(" ", text).strip()
    return text[:limit]


def parse_date(value) -> datetime | None:
    """Parse RFC 822 / ISO 8601 / feedparser struct_time into an aware UTC datetime."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, time.struct_time):
        dt = datetime(*value[:6], tzinfo=timezone.utc)
    else:
        s = str(value).strip()
        dt = None
        try:
            dt = parsedate_to_datetime(s)
        except (TypeError, ValueError):
            pass
        if dt is None:
            try:
                dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
            except ValueError:
                return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def compile_keywords(keywords: list[str]) -> re.Pattern:
    """Short all-caps/alnum tokens (ADC, PLL, RF) match as whole words; longer phrases as substrings."""
    parts = []
    for kw in keywords:
        esc = re.escape(kw.strip())
        if len(kw) <= 4 or kw.isupper():
            parts.append(rf"\b{esc}s?\b")
        else:
            parts.append(esc)
    return re.compile("|".join(parts), re.IGNORECASE)


def matches_keywords(pattern: re.Pattern, text: str) -> bool:
    return bool(pattern.search(text))

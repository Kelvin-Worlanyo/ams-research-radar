"""Source collectors. Each exposes `collect(cfg, ctx) -> list[Item]` and may call ctx.warn()."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import httpx


@dataclass
class Context:
    now: datetime
    lookback_hours: int
    paper_lookback_days: int
    http: httpx.Client
    anthropic: object | None = None      # anthropic.Anthropic when LLM features are on
    models: dict = field(default_factory=dict)
    force_web_search: bool = False
    warnings: list[str] = field(default_factory=list)

    @property
    def since(self) -> datetime:
        return self.now - timedelta(hours=self.lookback_hours)

    @property
    def paper_since(self) -> datetime:
        return self.now - timedelta(days=max(self.paper_lookback_days, self.lookback_hours / 24))

    def warn(self, msg: str) -> None:
        self.warnings.append(msg)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def within(dt: datetime | None, since: datetime) -> bool:
    """Undated items are kept (dedup handles repeats)."""
    return dt is None or dt >= since

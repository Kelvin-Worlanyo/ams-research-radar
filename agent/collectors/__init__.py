"""Source collectors. Each exposes `collect(cfg, ctx) -> list[Item]` and may call ctx.warn()."""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import httpx

log = logging.getLogger(__name__)


@dataclass
class Context:
    now: datetime
    lookback_hours: int
    paper_lookback_days: int
    http: httpx.Client
    anthropic: object | None = None      # anthropic.Anthropic when LLM features are on
    models: dict = field(default_factory=dict)
    force_web_search: bool = False
    cursors: object | None = None          # agent.cursors.Cursors
    stats: dict = field(default_factory=dict)   # source -> {"examined": n, "kept": n}
    warnings: list[str] = field(default_factory=list)

    @property
    def since(self) -> datetime:
        return self.now - timedelta(hours=self.lookback_hours)

    @property
    def paper_since(self) -> datetime:
        return self.now - timedelta(days=max(self.paper_lookback_days, self.lookback_hours / 24))

    def warn(self, msg: str) -> None:
        """Record a warning for the digest footer and log it where it happened.

        Logging on the spot matters for the stages that run after collection: a
        triage warning added later would otherwise never reach the run log.
        """
        self.warnings.append(msg)
        log.warning(msg)

    def count(self, source: str, examined: int = 0, kept: int = 0) -> None:
        """Instrumentation for the retrieval-cost study: items seen vs items kept."""
        row = self.stats.setdefault(source, {"examined": 0, "kept": 0})
        row["examined"] += examined
        row["kept"] += kept

    def floor(self, key: str, default):
        """Oldest timestamp worth fetching for this source (cursor-aware)."""
        return self.cursors.floor(key, default) if self.cursors is not None else default

    def observe(self, key: str, when) -> None:
        if self.cursors is not None:
            self.cursors.observe(key, when)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def within(dt: datetime | None, since: datetime) -> bool:
    """Undated items are kept (dedup handles repeats)."""
    return dt is None or dt >= since

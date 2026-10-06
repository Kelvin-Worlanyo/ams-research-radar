"""Per-source cursors: remember the newest item seen, so the next run can stop early.

Rationale (raised by D. Chen, group meeting 2026-10-06): a source that serves its items
newest-first can be read top-down and abandoned as soon as we reach something we already
have, instead of fetching and filtering the whole list every run.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path


class Cursors:
    """source key -> timestamp of the newest item seen from that source."""

    def __init__(self, path: Path, enabled: bool = True, overlap_hours: int = 24):
        self.path = path
        self.enabled = enabled
        self.overlap = timedelta(hours=overlap_hours)   # re-read a little, to tolerate late postings
        self.data: dict[str, str] = {}
        if path.exists():
            self.data = json.loads(path.read_text() or "{}")
        self._pending: dict[str, datetime] = {}

    def floor(self, key: str, default: datetime) -> datetime:
        """Oldest timestamp still worth fetching for this source."""
        if not self.enabled:
            return default
        raw = self.data.get(key)
        if not raw:
            return default
        seen = datetime.fromisoformat(raw)
        if seen.tzinfo is None:
            seen = seen.replace(tzinfo=timezone.utc)
        return max(default, seen - self.overlap)

    def observe(self, key: str, when: datetime | None) -> None:
        if when is None:
            return
        cur = self._pending.get(key)
        if cur is None or when > cur:
            self._pending[key] = when

    def commit(self) -> None:
        for key, when in self._pending.items():
            prev = self.data.get(key)
            if prev is None or when.isoformat() > prev:
                self.data[key] = when.isoformat()

    def save(self) -> None:
        self.commit()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, indent=0, sort_keys=True) + "\n")

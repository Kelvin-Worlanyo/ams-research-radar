"""Multi-constituency delivery: route each item to the people who asked for that kind of item.

Recipients are given as "address" or "address:profile" in the EMAIL_RECIPIENTS secret, so
addresses stay out of the repository while the profiles themselves are reviewable config.
A profile selects on category, subtopic and score, and may opt into an exploration channel
that carries high-scoring items matching none of its declared interests.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

from .models import Item


@dataclass
class Profile:
    name: str
    categories: list[str] = field(default_factory=list)   # empty = all
    subtopics: list[str] = field(default_factory=list)    # empty = all
    min_score: int = 3
    min_score_by_kind: dict = field(default_factory=dict)
    exploration: bool = True
    exploration_min_score: int = 5      # only the strongest off-topic items
    exploration_max_items: int = 3      # and never more than a handful per digest
    label: str = ""

    def threshold(self, item: Item) -> int:
        return self.min_score_by_kind.get(item.kind, self.min_score)

    def wants(self, item: Item) -> tuple[bool, bool]:
        """Returns (selected, is_exploration)."""
        score = item.score or 0
        if score < self.threshold(item):
            return False, False
        if not self.categories and not self.subtopics:
            return True, False
        in_cat = (not self.categories) or (item.category in self.categories)
        in_sub = (not self.subtopics) or (item.subtopic in self.subtopics)
        if in_cat and in_sub:
            return True, False
        if self.exploration and score >= self.exploration_min_score:
            return True, True          # outside the declared interests, but notable
        return False, False


def load_profiles(cfg: dict) -> dict[str, Profile]:
    delivery = (cfg or {}).get("delivery", {})
    defaults = delivery.get("default", {})
    profiles = {"default": Profile(name="default", **{k: v for k, v in defaults.items() if k != "name"})}
    for name, spec in (delivery.get("profiles") or {}).items():
        merged = {**defaults, **(spec or {})}
        profiles[name] = Profile(name=name, **{k: v for k, v in merged.items() if k != "name"})
    return profiles


def parse_recipients(raw: str) -> list[tuple[str, str]]:
    """'a@b.com, c@d.edu:converters' -> [('a@b.com','default'), ('c@d.edu','converters')]"""
    out = []
    for chunk in raw.replace(";", ",").replace("\n", ",").split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        if ":" in chunk:
            addr, profile = chunk.split(":", 1)
            out.append((addr.strip(), profile.strip() or "default"))
        else:
            out.append((chunk, "default"))
    return out


def route(items: list[Item], cfg: dict, raw_recipients: str | None = None) -> list[dict]:
    """Group recipients by profile and select the items each group should receive."""
    raw = raw_recipients if raw_recipients is not None else os.environ.get("EMAIL_RECIPIENTS", "")
    profiles = load_profiles(cfg)
    groups: dict[str, list[str]] = {}
    for addr, profile in parse_recipients(raw):
        groups.setdefault(profile if profile in profiles else "default", []).append(addr)

    out = []
    for profile_name, addresses in groups.items():
        p = profiles[profile_name]
        selected, exploration = [], []
        for item in items:
            ok, is_exp = p.wants(item)
            if ok:
                (exploration if is_exp else selected).append(item)
        exploration.sort(key=lambda i: -(i.score or 0))
        out.append({"profile": p, "recipients": addresses, "items": selected,
                    "exploration": exploration[:p.exploration_max_items]})
    return out

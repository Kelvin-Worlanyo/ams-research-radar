"""Core data model shared by every pipeline stage."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

KINDS = ("paper", "news", "code", "discussion", "web")

CATEGORIES = (
    "AI/ML for AMS",
    "AMS Design",
    "Tools & Code",
    "Industry & Discussion",
)

SUBTOPICS = (
    "Data converters",
    "PLL & clocking",
    "Amplifiers & filters",
    "Power management",
    "RF & mmWave",
    "Wireline & SerDes",
    "Sensor & biomedical interfaces",
    "References & oscillators",
    "Compute-in-memory & neuromorphic",
    "Circuit sizing & optimization",
    "Topology & netlist generation",
    "Layout automation",
    "Modeling & verification",
    "Simulators & design flows",
    "Other",
)


@dataclass
class Item:
    title: str
    url: str
    source: str                      # human-readable origin, e.g. "arXiv cs.AR", "IEEE JSSC"
    kind: str                        # one of KINDS
    published: datetime | None = None
    abstract: str = ""
    authors: list[str] = field(default_factory=list)
    doi: str | None = None
    arxiv_id: str | None = None
    prefilter: bool = True           # whether the keyword prefilter applies to this item

    # Filled in by triage / summarize
    relevant: bool | None = None
    category: str | None = None
    subtopic: str | None = None
    score: int | None = None
    reason: str | None = None
    tldr: str | None = None

    @property
    def text(self) -> str:
        return f"{self.title}\n{self.abstract}"

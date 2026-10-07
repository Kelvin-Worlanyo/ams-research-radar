"""Group items and render the HTML email + Markdown archive."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from .models import CATEGORIES, Item

KIND_LABELS = {"paper": "Papers & Preprints", "news": "Industry & News", "code": "Code & Tools",
               "web": "From the Web", "discussion": "Community Discussion"}

_env = Environment(
    loader=FileSystemLoader(Path(__file__).parent / "templates"),
    autoescape=select_autoescape(enabled_extensions=("html.j2",), default_for_string=False),
    trim_blocks=True,
    lstrip_blocks=True,
)


def _sort_key(item: Item):
    return (-(item.score or 0), -(item.published.timestamp() if item.published else 0))


def _subtopic_label(subtopic: str | None) -> str:
    label = (subtopic or "").strip() or "General"
    return label[0].upper() + label[1:]


def group_items(items: list[Item], llm: bool, min_for_subheadings: int = 5) -> list[dict]:
    groups = []
    if llm:
        for cat in CATEGORIES:
            in_cat = [i for i in items if i.category == cat]
            if not in_cat:
                continue
            by_sub: dict[str, list[Item]] = defaultdict(list)
            for i in in_cat:
                by_sub[_subtopic_label(i.subtopic)].append(i)
            # biggest / highest-scoring subtopics first
            if len(in_cat) < min_for_subheadings or len(by_sub) == 1:
                subgroups = [{"name": "", "items": sorted(in_cat, key=_sort_key)}]
            else:
                subs = sorted(by_sub.items(), key=lambda kv: (kv[0] == "Other", -max(x.score or 0 for x in kv[1]), -len(kv[1]), kv[0]))
                subgroups = [{"name": name, "items": sorted(v, key=_sort_key)} for name, v in subs]
            groups.append({"name": cat, "count": len(in_cat), "subgroups": subgroups})
    else:
        for kind, label in KIND_LABELS.items():
            in_kind = sorted((i for i in items if i.kind == kind), key=_sort_key)
            if in_kind:
                groups.append({"name": label, "count": len(in_kind), "subgroups": [{"name": "", "items": in_kind}]})
    return groups


def render(items: list[Item], *, low: list[Item], now: datetime, scanned: int, sources_ok: int,
           warnings: list[str], llm: bool, subject: str, exploration: list[Item] | None = None,
           profile_label: str = "") -> tuple[str, str, str]:
    groups = group_items(items, llm)
    if exploration:
        groups.append({"name": "Outside your topics, but notable", "count": len(exploration),
                       "subgroups": [{"name": "", "items": sorted(exploration, key=_sort_key)}]})
    ctx = dict(
        subject=subject,
        date_label=now.strftime("%A, %B %d, %Y"),
        total=len(items),
        counts=[(g["name"], g["count"]) for g in groups] if len(groups) > 1 else [],
        groups=groups,
        profile_label=profile_label,
        low=sorted(low, key=_sort_key),
        archived=len(low),
        scanned=scanned,
        sources_ok=sources_ok,
        warnings=warnings,
        llm=llm,
    )
    html = _env.get_template("email.html.j2").render(**ctx)
    md = _env.get_template("archive.md.j2").render(**ctx)
    text = plain_text(groups, ctx)
    return html, md, text


def plain_text(groups: list[dict], ctx: dict) -> str:
    lines = [f"AMS Research Radar - {ctx['date_label']}", f"{ctx['total']} new items", ""]
    for g in groups:
        lines.append(f"== {g['name']} ({g['count']}) ==")
        for sub in g["subgroups"]:
            if sub["name"]:
                lines.append(f"-- {sub['name']} --")
            for it in sub["items"]:
                lines.append(f"* {it.title}\n  {it.source} | {it.url}")
                if it.tldr:
                    lines.append(f"  {it.tldr}")
        lines.append("")
    return "\n".join(lines)

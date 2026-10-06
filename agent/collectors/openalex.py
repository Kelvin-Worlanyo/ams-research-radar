"""OpenAlex: journal/conference papers across publishers (IEEE, ACM, Elsevier, ...)."""
from __future__ import annotations

import os

from ..models import Item
from ..util import clean_text, get_with_retry, parse_date
from . import Context

API_URL = "https://api.openalex.org/works"
SELECT = "id,doi,title,publication_date,primary_location,authorships,abstract_inverted_index,type"


def rebuild_abstract(inverted: dict | None) -> str:
    if not inverted:
        return ""
    positions = [(pos, word) for word, poses in inverted.items() for pos in poses]
    return " ".join(word for _, word in sorted(positions))


def parse(data: dict) -> list[Item]:
    items = []
    for w in data.get("results", []):
        title = clean_text(w.get("title"), 400)
        if not title:
            continue
        loc = w.get("primary_location") or {}
        source = (loc.get("source") or {}).get("display_name") or "OpenAlex"
        doi = (w.get("doi") or "").replace("https://doi.org/", "") or None
        url = w.get("doi") or loc.get("landing_page_url") or w.get("id")
        items.append(Item(
            title=title,
            url=url,
            source=source,
            kind="paper",
            published=parse_date(w.get("publication_date")),
            abstract=clean_text(rebuild_abstract(w.get("abstract_inverted_index")), 2500),
            authors=[(a.get("author") or {}).get("display_name", "") for a in w.get("authorships", [])][:12],
            doi=doi,
        ))
    return items


def collect(cfg: dict, ctx: Context) -> list[Item]:
    since = ctx.floor("openalex", ctx.paper_since).date().isoformat()
    until = ctx.now.date().isoformat()
    items: list[Item] = []
    for q in cfg.get("queries", []):
        params = {
            "filter": (f"title_and_abstract.search:{q.replace(',', ' ')},"
                       f"from_publication_date:{since},to_publication_date:{until},type:article|preprint"),
            "sort": "publication_date:desc",
            "per-page": cfg.get("per_query", 50),
            "select": SELECT,
        }
        mailto = cfg.get("mailto") or os.environ.get("SMTP_USER")  # OpenAlex "polite pool" contact
        if mailto:
            params["mailto"] = mailto
        try:
            resp = get_with_retry(ctx.http, API_URL, params=params)
            got = parse(resp.json())
            ctx.count("OpenAlex", examined=len(got), kept=len(got))
            for i in got:
                ctx.observe("openalex", i.published)
            items.extend(got)
        except Exception as exc:  # noqa: BLE001
            ctx.warn(f"OpenAlex '{q}': {exc}")
    for i in items:
        i.prefilter = cfg.get("prefilter", True)
    return items

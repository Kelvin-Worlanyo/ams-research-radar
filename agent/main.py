"""AMS Research Radar - daily pipeline entry point.

    python -m agent.main                  # full run: collect, triage, summarize, email, save state
    python -m agent.main --dry-run        # no email, no state changes; writes output/digest.html
    python -m agent.main --dry-run --no-llm --since 7d   # free local preview (keyword filter only)
"""
from __future__ import annotations

import argparse
import logging
import os
import re
import sys
import time
from datetime import timedelta
from pathlib import Path

import yaml

from . import alert as alert_mod
from . import cursors as cursors_mod
from . import dedup, delivery, emailer, llm, render, usage
from .collectors import (Context, arxiv, github, hackernews, ieee_api, ieee_toc, openalex, reddit, rss,
                         utcnow, web_search)
from .util import compile_keywords, http_client, matches_keywords

ROOT = Path(__file__).resolve().parent.parent
log = logging.getLogger("radar")

COLLECTORS = {
    "arxiv": arxiv.collect,
    "ieee_api": ieee_api.collect,
    "ieee_toc": ieee_toc.collect,
    "openalex": openalex.collect,
    "rss": rss.collect,
    "github": github.collect,
    "hackernews": hackernews.collect,
    "reddit": reddit.collect,
    "web_search": web_search.collect,
}


def parse_duration(value: str) -> timedelta:
    m = re.fullmatch(r"(\d+)\s*([hd])", value.strip().lower())
    if not m:
        raise argparse.ArgumentTypeError("use e.g. 48h or 7d")
    n = int(m.group(1))
    return timedelta(hours=n) if m.group(2) == "h" else timedelta(days=n)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=str(ROOT / "config" / "sources.yaml"))
    ap.add_argument("--since", type=parse_duration, help="override lookback window, e.g. 48h or 7d")
    ap.add_argument("--dry-run", action="store_true", help="don't send email or update state")
    ap.add_argument("--no-email", action="store_true", help="update state/archive but don't send email")
    ap.add_argument("--no-state", action="store_true",
                    help="send email but leave state/archive untouched (preview without burning the items)")
    ap.add_argument("--no-llm", action="store_true", help="skip Claude (keyword filter only)")
    ap.add_argument("--only", help="comma-separated collectors to run, e.g. arxiv,rss")
    ap.add_argument("--no-cursors", action="store_true",
                    help="disable per-source cursors (legacy full-window fetch; for A/B measurement)")
    ap.add_argument("--dump-dir", help="write candidates.jsonl (pre-triage) and verdicts.jsonl (post-triage) here")
    ap.add_argument("--cursors-file", help="use this cursor file instead of state/cursors.json (experiments)")
    ap.add_argument("--stats-json", help="write per-source retrieval stats to this file")
    ap.add_argument("--web-search", action="store_true", help="run web search even if today isn't a scheduled web-search day")
    ap.add_argument("--ignore-seen", action="store_true", help="don't filter out previously delivered items")
    args = ap.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    cfg = yaml.safe_load(Path(args.config).read_text())
    now = utcnow()
    run_started = time.time()

    lookback_hours = cfg.get("lookback_hours", 48)
    paper_days = cfg.get("paper_lookback_days", 10)
    if args.since:
        lookback_hours = int(args.since.total_seconds() // 3600)
        paper_days = max(paper_days, args.since.days)

    use_llm = not args.no_llm
    client = None
    if use_llm:
        if not os.environ.get("ANTHROPIC_API_KEY") and not os.environ.get("ANTHROPIC_AUTH_TOKEN"):
            if os.environ.get("GITHUB_ACTIONS"):
                log.error("ANTHROPIC_API_KEY secret is missing or empty - refusing to send an unfiltered digest")
                alert_mod.alert("Run aborted: no API key",
                                "The ANTHROPIC_API_KEY secret is missing or empty, so no digest was sent.\n"
                                "Set it with: gh secret set ANTHROPIC_API_KEY")
                return 1
            log.warning("No ANTHROPIC_API_KEY set - running without Claude (keyword filter only)")
            use_llm = False
        else:
            import anthropic
            client = anthropic.Anthropic(max_retries=4)

    models = cfg.get("models", {})
    cursor_path = Path(args.cursors_file) if args.cursors_file else ROOT / "state" / "cursors.json"
    cur = cursors_mod.Cursors(cursor_path, enabled=not args.no_cursors)
    ctx = Context(now=now, lookback_hours=lookback_hours, paper_lookback_days=paper_days,
                  http=http_client(), anthropic=client, models=models,
                  force_web_search=args.web_search, cursors=cur)

    # 1. Collect -----------------------------------------------------------
    only = set(args.only.split(",")) if args.only else None
    candidates = []
    sources_ok = 0
    for name, fn in COLLECTORS.items():
        if only and name not in only:
            continue
        if name not in cfg:
            continue
        t0 = time.time()
        before = len(ctx.warnings)
        try:
            got = fn(cfg[name], ctx)
            candidates.extend(got)
            sources_ok += 1
            log.info("%-11s %4d items  (%.1fs, %d warnings)", name, len(got), time.time() - t0, len(ctx.warnings) - before)
        except Exception as exc:  # noqa: BLE001 - a broken collector must not kill the run
            log.exception("collector %s failed", name)
            ctx.warn(f"{name}: {type(exc).__name__}: {exc}")
    for w in ctx.warnings:
        log.warning(w)

    # 2. Dedup + prefilter ---------------------------------------------------
    store = dedup.SeenStore(ROOT / "state" / "seen.json")
    unique = dedup.dedup_run(candidates)
    fresh = unique if args.ignore_seen else [i for i in unique if not store.is_seen(i)]
    pattern = compile_keywords(cfg.get("keywords", []))
    pool = [i for i in fresh if not i.prefilter or matches_keywords(pattern, i.text)]
    cap = cfg.get("relevance", {}).get("max_candidates", 400)
    if len(pool) > cap:
        ctx.warn(f"{len(pool)} candidates exceeded cap; triaged newest {cap}")
        pool.sort(key=lambda i: i.published.timestamp() if i.published else 0, reverse=True)
        pool = pool[:cap]
    log.info("candidates=%d unique=%d unseen=%d after-prefilter=%d", len(candidates), len(unique), len(fresh), len(pool))
    examined = sum(v["examined"] for v in ctx.stats.values())
    log.info("retrieval: examined=%d kept=%d (cursors %s)", examined,
             sum(v["kept"] for v in ctx.stats.values()), "off" if args.no_cursors else "on")
    if args.stats_json:
        import json as _json
        stats_path = Path(args.stats_json)
        stats_path.parent.mkdir(parents=True, exist_ok=True)
        stats_path.write_text(_json.dumps(
            {"cursors": not args.no_cursors, "per_source": ctx.stats, "examined": examined,
             "candidates": len(candidates), "unique": len(unique), "unseen": len(fresh),
             "after_prefilter": len(pool), "seconds": round(time.time() - run_started, 1)}, indent=2))

    # 3. Triage + summarize ----------------------------------------------------
    rel = cfg.get("relevance", {})
    min_score = rel.get("min_score", 3)

    dump = Path(args.dump_dir) if args.dump_dir else None
    if dump:
        import json as _json
        dump.mkdir(parents=True, exist_ok=True)
        with (dump / "candidates.jsonl").open("w") as fh:   # blind set: no model output yet
            for n, i in enumerate(pool):
                fh.write(_json.dumps({"id": n, "title": i.title, "source": i.source, "kind": i.kind,
                                      "url": i.url, "published": i.published.isoformat() if i.published else None,
                                      "abstract": i.abstract[:1500], "authors": i.authors[:6]}) + "\n")
        log.info("dumped %d candidates to %s", len(pool), dump / "candidates.jsonl")
    if use_llm and pool:
        llm.triage(client, pool, model=models.get("triage", "claude-haiku-4-5"),
                   batch_size=rel.get("triage_batch_size", 25), warn=ctx.warn)
        classified = [i for i in pool if i.relevant is not None]
        kind_min = rel.get("min_score_by_kind", {})
        selected = [i for i in classified if i.relevant and (i.score or 0) >= kind_min.get(i.kind, min_score)]
        low = [i for i in classified if i not in selected and (i.score or 0) >= 2]
        unclassified = [i for i in pool if i.relevant is None]
        log.info("triage: selected=%d low=%d rejected=%d unclassified=%d", len(selected), len(low),
                 len(classified) - len(selected) - len(low), len(unclassified))
        if not classified:
            for w in ctx.warnings[-3:]:
                log.error(w)
            log.error("Claude triage failed for every item - not sending a digest (check API key / credit balance)")
            alert_mod.alert("Run aborted: triage failed",
                            "Claude could not score any item, so no digest was sent today.\n\n"
                            "Most recent errors:\n  " + "\n  ".join(ctx.warnings[-4:]) +
                            "\n\nUsual causes: an invalid or revoked API key, or an exhausted credit balance.")
            return 1
        llm.summarize(client, selected, model=models.get("summary", "claude-sonnet-5"),
                      batch_size=rel.get("summary_batch_size", 15), warn=ctx.warn)
        delivered = classified          # unclassified items are retried next run
    else:
        selected = pool
        for i in selected:
            i.tldr = llm.fallback_tldr(i)
        low, delivered = [], pool

    if dump:
        import json as _json
        with (dump / "verdicts.jsonl").open("w") as fh:
            for n, i in enumerate(pool):
                fh.write(_json.dumps({"id": n, "title": i.title, "source": i.source,
                                      "relevant": i.relevant, "category": i.category, "subtopic": i.subtopic,
                                      "score": i.score, "reason": i.reason, "tldr": i.tldr}) + "\n")
        log.info("dumped verdicts to %s", dump / "verdicts.jsonl")

    # 4. Route and render ----------------------------------------------------------
    email_cfg = cfg.get("email", {})
    prefix = email_cfg.get("subject_prefix", "AMS Research Radar")
    groups = delivery.route(selected, cfg) if use_llm else [
        {"profile": delivery.Profile(name="default"), "recipients": [], "items": selected, "exploration": []}]

    out_dir = ROOT / "output"
    out_dir.mkdir(exist_ok=True)
    renders = []
    for g in groups:
        p_ = g["profile"]
        n = len(g["items"]) + len(g["exploration"])
        subject = f"{prefix} — {now:%b %d}: {n} new item{'s' if n != 1 else ''}"
        html, md, text = render.render(g["items"], low=low, now=now, scanned=len(candidates),
                                       sources_ok=sources_ok, warnings=ctx.warnings, llm=use_llm,
                                       subject=subject, exploration=g["exploration"],
                                       profile_label=p_.label if p_.name != "default" else "")
        renders.append({**g, "subject": subject, "html": html, "md": md, "text": text})
        suffix = "" if p_.name == "default" else f".{p_.name}"
        (out_dir / f"digest{suffix}.html").write_text(html)
        (out_dir / f"digest{suffix}.md").write_text(md)
        log.info("profile %-12s recipients=%d items=%d (+%d exploration)",
                 p_.name, len(g["recipients"]), len(g["items"]), len(g["exploration"]))
    html, md, text = renders[0]["html"], renders[0]["md"], renders[0]["text"]
    log.info("wrote %s", out_dir / "digest.html")
    usage_line, usage_cost = usage.summary()
    log.info("Claude usage: %s | estimated total $%.2f", usage_line, usage_cost)

    if args.dry_run:
        if args.cursors_file:          # experiment mode: cursors are the thing being measured
            cur.save()
        log.info("dry run: no email sent, state unchanged")
        return 0

    # 5. Deliver + persist ---------------------------------------------------------
    if not args.no_email:
        sent = 0
        for r in renders:
            if not r["recipients"]:
                continue
            if not (r["items"] or r["exploration"]) and not email_cfg.get("send_when_empty", True):
                continue
            sent += emailer.send(r["subject"], r["html"], r["text"], recipients=r["recipients"])
            log.info("emailed %d recipient(s) on profile %s", len(r["recipients"]), r["profile"].name)
        log.info("emailed %d recipient(s) in total", sent)

    if args.no_state:
        log.info("--no-state: state and archive unchanged; these items stay deliverable")
        return 0

    archive = ROOT / "archive" / f"{now:%Y-%m-%d}.md"
    archive.parent.mkdir(exist_ok=True)
    archive.write_text(md)
    store.add(delivered, now)
    store.save()
    cur.save()
    log.info("state saved (%d keys), archive %s", len(store.data), archive.name)
    return 0


if __name__ == "__main__":
    sys.exit(main())

# AMS Research Radar

A daily digest of new **analog/mixed-signal (AMS) circuit design** work and **AI/ML applied to AMS design**. It is emailed every morning by GitHub Actions.

**Want to run your own copy?** See [SETUP.md](SETUP.md).

## How it works

```
collect → dedup (state/seen.json) → keyword prefilter → LLM triage → LLM summaries → route → email + archive/
```

| Source group | What it covers |
|---|---|
| `arxiv` | Daily new submissions in cs.AR, eess.SP, eess.SY, cs.ET, cs.LG, cs.NE, physics.app-ph, plus keyword search |
| `ieee_toc` | IEEE JSSC, OJ-SSCS, TCAS-I, OJCAS, JETCAS, TVLSI, TCAD, TMTT (new issues) |
| `openalex` | Journals and conferences from all publishers, searched by title and abstract |
| `rss` | SemiEngineering, EE Times, IEEE Spectrum, EDN/Planet Analog, EE World, eeNews, Electronics Weekly, Microwave Journal, IEEE SSCS, Siemens EDA |
| `github` | Newly created repos (ngspice, xschem, analog layout, sizing, ...) |
| `hackernews`, `reddit` | Community discussion (Reddit is best-effort because it rate-limits cloud IPs) |
| `web_search` | Weekly (Mondays): Claude reads the ADI, Cadence, Synopsys and Keysight blogs (which block feed readers) and runs a few web searches. **Currently off** — it needs an Anthropic key for its server-side search tool |

Only two of the six stages call a model. Triage and summaries run on `deepseek-chat`
(switched 2026-11-02: it agreed with Claude Haiku 4.5 on 93% of send decisions at a
seventh of the cost, measured on a fixed 161-item set). A run costs about **$0.02**.

The whole setup lives in [`config/sources.yaml`](config/sources.yaml): sources, keywords,
score thresholds, models and per-recipient delivery profiles.

## Run locally

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m agent.main --dry-run --no-llm --since 3d   # free preview, keyword filter only
export DEEPSEEK_API_KEY=...                                     # then with the model:
.venv/bin/python -m agent.main --dry-run --since 3d             # writes output/digest.html, no email
.venv/bin/pytest -q
```

Flags:
- `--dry-run`: no email and no state update
- `--no-email`: update state and the archive without sending email
- `--no-state`: send the email but leave state and the archive untouched (preview a digest without burning the items)
- `--no-llm`: skip the model entirely (keyword filter only)
- `--only arxiv,rss`: run only these collectors
- `--since 48h|7d`: override the lookback window
- `--ignore-seen`: include items that were already delivered

## GitHub Actions setup

Add these under repository **Settings → Secrets and variables → Actions**, or with `gh secret set NAME`:

| Secret | Value |
|---|---|
| `DEEPSEEK_API_KEY` | Key from platform.deepseek.com — triage and summaries |
| `SMTP_USER` | Gmail address that sends the digest |
| `SMTP_APP_PASSWORD` | Gmail app password (needs 2-Step Verification) |
| `EMAIL_RECIPIENTS` | Comma-separated recipient list; addresses are sent as BCC. An entry may name a profile: `name@example.edu:converters` |
| `ANTHROPIC_API_KEY` | Optional — only for the weekly vendor-blog web search |
| `IEEE_API_KEY` | Optional — IEEE Xplore metadata API (blocked from GitHub runners) |
| `ALERT_RECIPIENTS` | Optional — who to email when a run aborts |

The workflow runs daily at 11:00 UTC, which is 6am US Central. You can also start it from
the **Actions** tab with **Run workflow** — it takes a lookback window, a dry-run toggle, a
`recipients` override and `no_state` (send without marking items delivered). After each run
it commits `state/seen.json` and `archive/YYYY-MM-DD.md`.

## Documentation

- [SETUP.md](SETUP.md) — running your own copy, and retargeting it to another field

The design decisions behind the defaults — the retrieval-cost measurements, the
model comparison and the triage evaluation — are written up in a paper that is
still in draft. Ask for a copy if you want the reasoning rather than the result.

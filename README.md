# AMS Research Radar

A daily digest of new **analog/mixed-signal (AMS) circuit design** work and **AI/ML applied to AMS design**. It is emailed every morning by GitHub Actions.

## How it works

```
collect → dedup (state/seen.json) → keyword prefilter → Claude Haiku triage → Claude Sonnet summaries → email + archive/
```

| Source group | What it covers |
|---|---|
| `arxiv` | Daily new submissions in cs.AR, eess.SP, eess.SY, cs.ET, cs.LG, cs.NE, physics.app-ph, plus keyword search |
| `ieee_toc` | IEEE JSSC, OJ-SSCS, TCAS-I, OJCAS, JETCAS, TVLSI, TCAD, TMTT (new issues) |
| `openalex` | Journals and conferences from all publishers, searched by title and abstract |
| `rss` | SemiEngineering, EE Times, IEEE Spectrum, EDN/Planet Analog, EE World, eeNews, Electronics Weekly, Microwave Journal, Tech Design Forums, IEEE SSCS, Siemens EDA |
| `github` | Newly created repos (ngspice, xschem, analog layout, sizing, ...) |
| `hackernews`, `reddit` | Community discussion (Reddit is best-effort because it rate-limits cloud IPs) |
| `web_search` | Weekly (Mondays): Claude reads the ADI, Cadence, Synopsys and Keysight blogs (which block feed readers) and runs a few web searches |

The whole setup lives in [`config/sources.yaml`](config/sources.yaml): sources, keywords, score threshold and models.

## Run locally

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m agent.main --dry-run --no-llm --since 3d   # free preview, keyword filter only
export ANTHROPIC_API_KEY=...                                    # then with Claude:
.venv/bin/python -m agent.main --dry-run --since 3d             # writes output/digest.html, no email
.venv/bin/pytest -q
```

Flags:
- `--dry-run`: no email and no state update
- `--no-email`: update state and the archive without sending email
- `--no-llm`: skip Claude
- `--only arxiv,rss`: run only these collectors
- `--since 48h|7d`: override the lookback window
- `--ignore-seen`: include items that were already delivered

## GitHub Actions setup

Add these under repository **Settings → Secrets and variables → Actions**, or with `gh secret set NAME`:

| Secret | Value |
|---|---|
| `ANTHROPIC_API_KEY` | Key from console.anthropic.com |
| `SMTP_USER` | Gmail address that sends the digest |
| `SMTP_APP_PASSWORD` | Gmail app password (needs 2-Step Verification) |
| `EMAIL_RECIPIENTS` | Comma-separated recipient list; addresses are sent as BCC |

The workflow runs daily at 11:00 UTC, which is 6am US Central. You can also start it from the **Actions** tab with **Run workflow**, optionally as a dry run or with a custom window. After each run it commits `state/seen.json` and `archive/YYYY-MM-DD.md`.

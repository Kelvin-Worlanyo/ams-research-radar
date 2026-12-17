# Running your own copy

This repository is a working reference implementation, not a service. You run your
own copy: your GitHub account, your API key, your recipients, your topic. Nothing
is shared with the original instance.

Budget about **30 minutes** for the first setup. Running costs are roughly
**$0.02 per day** (~$0.75/month) on DeepSeek, plus nothing for GitHub Actions on a
public repository.

---

## 1. Get the code

Click **Use this template → Create a new repository** on GitHub, or:

```bash
gh repo create my-research-radar --private --clone \
  --template Kelvin-Worlanyo/ams-research-radar
```

A fork also works, but a template copy gives you a clean history and its own
Actions schedule. Before your first run, empty the inherited history so you do not
start with 9,000 items already marked as delivered:

```bash
echo '{}' > state/seen.json && rm -f archive/*.md state/cursors.json
git commit -am "Reset delivery state"
```

## 2. Get the two keys you need

| What | Where | Notes |
|---|---|---|
| **DeepSeek API key** | [platform.deepseek.com](https://platform.deepseek.com) → API keys | Pay-as-you-go. $2 of credit lasts about three months. |
| **Gmail app password** | [myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords) | Requires 2-Step Verification on the account first. This is **not** your Gmail password — it is a 16-character password issued for one app. |

Any SMTP server works; Gmail is just the default. An Anthropic key is optional and
only needed for the weekly vendor-blog sweep (see step 6).

## 3. Set the secrets

In the new repository, **Settings → Secrets and variables → Actions → New
repository secret**, or from the command line:

```bash
gh secret set DEEPSEEK_API_KEY       # paste the key
gh secret set SMTP_USER              # the Gmail address that sends the digest
gh secret set SMTP_APP_PASSWORD      # the 16-character app password
gh secret set EMAIL_RECIPIENTS       # you@example.com, colleague@example.edu
```

If pasting into the prompt does not work in your terminal, pipe it instead:
`pbpaste | gh secret set DEEPSEEK_API_KEY` (macOS) or
`gh secret set DEEPSEEK_API_KEY < key.txt`.

Recipients are sent as BCC, so nobody sees the list.

## 4. Preview before you send anything

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m agent.main --dry-run --no-llm --since 3d
open output/digest.html
```

That run costs nothing and calls no model — it shows what the sources return and
what the keyword filter keeps. Then try the real pipeline:

```bash
export DEEPSEEK_API_KEY=...
.venv/bin/python -m agent.main --dry-run --since 3d
```

Read `output/digest.html` and decide whether the selections look right before any
email goes out.

## 5. Make it yours

Everything that defines *what* the radar looks for lives in
[`config/sources.yaml`](config/sources.yaml) — no code changes needed:

| Section | Change this to |
|---|---|
| `keywords` | The vocabulary of your field. This is the cheap local filter, so be generous: anything it drops never reaches the model. |
| `arxiv` | arXiv categories and search terms |
| `ieee_api`, `ieee_toc` | The journals and conferences you actually read |
| `openalex` | Title/abstract searches across all publishers |
| `rss` | Trade press and vendor feeds |
| `github`, `hackernews`, `reddit` | Code and community sources |
| `relevance.min_score` | How strict the bar is (3 = send, 1–2 = archive only) |
| `delivery.profiles` | Per-person interest filters, if different people want different slices |
| `models` | Which model does triage and summaries |

To retarget the radar to a **different field** you also need to edit two things in
code, because the model is asked to classify into a fixed taxonomy:

- `CATEGORIES` and `SUBTOPICS` in [`agent/models.py`](agent/models.py) — the
  buckets items get sorted into.
- `TRIAGE_SYSTEM` in [`agent/llm.py`](agent/llm.py) — the scoring rubric, including
  the worked examples of what a 2 and a 4 look like. The examples matter more than
  the adjectives; replace them with real items from your own field.

Then re-run step 4 and compare. Expect to iterate on the rubric two or three times.

## 6. Optional extras

- **IEEE Xplore API key** ([developer.ieee.org](https://developer.ieee.org)) — set
  as `IEEE_API_KEY` for date-filtered metadata straight from IEEE instead of
  scraping tables of contents. Note: IEEE returns HTTP 418 to GitHub's runners, so
  this currently only works from a machine with a normal IP.
- **Anthropic key** — set as `ANTHROPIC_API_KEY` and flip `web_search.enabled` to
  `true` to add a weekly sweep of vendor blogs that block feed readers (ADI,
  Cadence, Synopsys, Keysight). This uses a server-side search tool that DeepSeek
  does not have, and it is the most expensive step by far: budget ~$0.40 a week.
- **Failure alerts** — set `ALERT_RECIPIENTS` to get an email when a run aborts.
  Worth doing: an invalid key once took this radar down for 12 days unnoticed.

## 7. Go live

The schedule in [`.github/workflows/daily.yml`](.github/workflows/daily.yml) is
11:00 UTC (6am US Central). Change the `cron` line for your timezone, then push.

For the first real send, use **Actions → Daily AMS Research Radar → Run workflow**
with `recipients` set to your own address and `no_state` checked. That sends you a
real digest without marking anything as delivered, so the items are still there for
the first full run.

After each scheduled run the workflow commits `state/seen.json` (the fingerprints
of everything delivered, kept for a year) and `archive/YYYY-MM-DD.md`.

## Known rough edges

- **Reddit** rate-limits GitHub's IP ranges; those sources are best-effort and
  routinely fail with 429. Other sources carry the run.
- **IEEE** blocks GitHub runners (418), as above.
- The triage model sometimes returns verdicts for only part of a batch. Those items
  are re-sent once, and warned about if they still come back unscored; they stay
  unscored rather than being quietly treated as irrelevant, so the next run retries.

## Getting help

Open an issue on your own copy and tag whoever gave you the repository. The design
decisions behind the defaults — the retrieval-cost measurements, the model comparison
and the triage evaluation — are written up in a paper that is still in draft; ask for
a copy if you want the reasoning rather than the result.

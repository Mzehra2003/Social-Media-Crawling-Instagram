# Production Roadmap — Instagram Crawler

The prototype is complete: one command (`python "instagram/3- main.py"`) runs the whole pipeline, from collection to the English + Arabic text tables and the Excel file. This page lists what is needed to run it in production, in order. What to know when setting it up on a machine: [8- HANDOVER.md](8-%20HANDOVER.md).

**Already in place, in the code:**
- every record stored exactly once, with a data check after every run ([5- DEDUPLICATION.md](5-%20DEDUPLICATION.md));
- hard rules, so a bad file, a Meta error or a rejected translation can't store wrong data;
- **one standard for every run:** every stage's result reported, one more try, and a self-audit at the end ([7- FEATURES.md](7-%20FEATURES.md#one-standard-for-every-run));
- **the daily run, registered with one command** (`--schedule`), trying every hour until that day's run has finished, with one run at a time, and `--status` to check it;
- **noise control** on posts and comments by others: fixed rules, then a relevance check by Haiku;
- **personal numbers masked** before text is stored in the text tables or sent to the LLM, and **every LLM call logged** with a unique ID, input, output, model and cost;
- a **database backup after every run** (the newest 14 kept, in `8- data/backups/`) and **logs older than 90 days removed**;
- an **alert to the team** when a run needs attention, sent as soon as a webhook address is set (2.3);
- **exact package versions** in `requirements.txt`, and offline tests for every rule.

Settings for all of these are in `config.py` under *Running unattended*.

---

## 1. Decisions and accounts (the company)

Production can't start without these.

| # | What | Why | Where |
|---|---|---|---|
| 1.1 | **Company-owned Meta setup:** business portfolio, Facebook Page, Instagram Business account, Meta app, and a **system-user token** (it doesn't expire) | Production accounts and tokens should belong to the organisation, not to an individual. | [Module 1 SETUP.md](../4-%20module%201-%20Business%20Discovery/2-%20SETUP.md) |
| 1.2 | **A company-owned Instagram account for the browser**, separate from the Meta setup | Removes a single point of failure between the two collectors | [Module 2 SETUP.md](../5-%20module%202-%20Browser/2-%20SETUP.md), [KNOWN_LIMITATIONS.md § 8](2-%20KNOWN_LIMITATIONS.md#8-prototype-setup) |
| 1.3 | **A company Anthropic API key** (Anthropic Console, the organisation's account) | Translation and video scene descriptions | [6- analysis/2- SETUP.md](../6-%20analysis/2-%20SETUP.md) |
| 1.4 | **Legal and data-protection review:** browser collection under Instagram's terms; commenters' usernames (`comments.username`, `mentions.author`) under the UAE data protection law: keep, anonymise or drop, and for how long; sending text and video screenshots to an external LLM | Module 2 is needed for stories, comment text, reposts and withheld videos; usernames are personal data, and masking covers numbers in text only | [KNOWN_LIMITATIONS.md § 3–4](2-%20KNOWN_LIMITATIONS.md#3-browser-risks) |
| 1.5 | **Translation model:** an Arabic speaker marks the review sheet (`2- text_tables.py --review`); the marks decide whether Claude Haiku stays | Haiku is the first attempt | [6- analysis/1- README.md](../6-%20analysis/1-%20README.md), `config.py` → `HAIKU_MODEL` |
| 1.6 | *Optional:* **Meta app review for "Instagram Public Content Access"** | Lets the API search hashtags, so posts by others can come from the API as well as the browser | [KNOWN_LIMITATIONS.md § 5](2-%20KNOWN_LIMITATIONS.md#5-posts-by-others) |

## 2. Set up on the production machine (IT)

Done once, on the machine that will run it.

| # | What | How |
|---|---|---|
| 2.1 | **An always-on machine** (Windows or Linux server, or a VM) | Python 3.12; `pip install -r instagram/requirements.txt`; `playwright install chromium`; the one-time model download ([6- analysis/2- SETUP.md](../6-%20analysis/2-%20SETUP.md)); `instagram/.env` from `.env.example`, with the company's keys (1.1–1.3); the one-time Instagram login with `save_session.py` on that machine. On a server without a screen, set `HEADLESS = True` in `config.py` and test one run first. |
| 2.2 | **Register the daily run** | `python "instagram/3- main.py" --schedule`, once. It checks the machine is ready, then registers the run at `RUN_TIME_UAE` with the operating system's scheduler. Details, and running twice a day: [RUNBOOK § The daily run](1-%20RUNBOOK.md#the-daily-run). |
| 2.3 | **Alerts:** where the team should be told when a run needs attention, or when the machine stays off | Create an incoming webhook in the team's Teams channel (or Slack), and add it to `instagram/.env` as `ALERT_WEBHOOK_URL=…`. Messages are sent only when something needs attention. Add a monitor such as healthchecks.io as `HEARTBEAT_URL=…`. |
| 2.4 | **Automatic tests** on every code change, on the company's code platform (GitHub Actions, Azure DevOps…) | Install `requirements.txt`, then run the three files in `10- initial tests/`; each must print `ALL TESTS PASSED` |
| 2.5 | **Storage:** `instagram/8- data/` on backed-up storage | It holds the database, its backups and the media (2.2 GB of media after the first 10 days of collection, for 5 banks) |

## 3. When the volume grows

| # | What | Why | Where |
|---|---|---|---|
| 3.1 | **SQLite → PostgreSQL** (or the platform's database) | Several machines or users writing and reading. The unique keys and `ON CONFLICT` writes carry over unchanged; the post merge's locked transaction becomes `SELECT … FOR UPDATE`. | `pipeline/store.py` only |
| 3.2 | **Media → cloud storage** (S3 / Azure Blob) | Media grows with every run | `pipeline/media.py` only |
| 3.3 | **More banks**, including global ones | One entry each in `1- collection_rules.yaml` (`country`, `region`, `timezone`, `languages` are already there) | `1- collection_rules.yaml` |
| 3.4 | **Scale limits:** API ≈150 calls/hour (≈2 per bank per run); the browser ≈2 visits per bank per run, plus 1 search and the Tagged tab per bank per run, and comments as they fall due, capped at 50 visits per run | At hundreds of banks: several browser accounts in parallel, or comment text for priority banks only | `config.py` |
| 3.5 | **Retention for the snapshot tables:** `text_en` / `text_ar` keep a snapshot per run (2,174 rows on 2026-11-05, for 5 banks); keep every run for e.g. 90 days, then one per week | Keeps the two text tables a manageable size without losing the history | `6- analysis/3- code/2- text_tables.py`, `config.py` |
| 3.6 | **Faster, more accurate video reading:** a GPU machine, or a larger Whisper model (`WHISPER_MODEL`) | Gulf-dialect speech, and the first run after a long gap (about 4–13 minutes per new video on a laptop) | `config.py` |
| 3.7 | **Hand-off to the larger system:** agree the format with the downstream team (enrichment, dashboards) | The tables, the Excel file and the raw data are ready to be read | `pipeline/store.py`, `7- export.py`, `8- data/raw/` |
| 3.8 | **Other platforms** (LinkedIn, X, bank websites) as new collectors producing the same record | Same pipeline, more sources | — |

## 4. Keeping it running

| What | When | Where |
|---|---|---|
| **Meta's API version** (`v26.0`): versions retire after about 2 years | When Meta announces it | `config.py` → `GRAPH_API_VERSION` |
| **Instagram's web data format:** if the browser reports `0 items`, compare `8- data/raw/` with the parser | When an alert or the run audit says so | `ig_browser.py` (`find_media`, `to_record`) |
| **Haiku model:** models retire over time, and failed calls appear in the run audit | When Anthropic announces it | `config.py` → `HAIKU_MODEL`, `LLM_PRICES` |
| **Keywords, glossary and reference examples:** add a term whenever a label or translation is wrong, then run the tests | As found | `2- label_rules.yaml`, `6- analysis/4- check_examples.yaml` |
| **History before the first run:** a bank's first run goes back 14 days | If older history is needed | `config.py` → `ENGAGEMENT_TRACK_DAYS` |

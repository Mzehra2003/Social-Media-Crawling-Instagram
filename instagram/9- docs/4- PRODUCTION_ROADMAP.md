# Production Roadmap — Instagram Crawler

What it takes to go from the **working prototype** (5 UAE banks, run by hand on one laptop) to a **production system** (many banks, running unattended on a server, feeding a larger platform).

Ordered roughly by priority. Each item says why it matters and which files are involved.
For what exists today, see [../0- README.md](../0-%20README.md). For what was done and why, see [3- PROJECT_HISTORY.md](3-%20PROJECT_HISTORY.md).

---

## 1. Accounts and access (do first)

| # | Task | Why | Where |
|---|---|---|---|
| 1.1 | **Company-owned Meta setup:** a business portfolio, Facebook Page, and Instagram Business account owned by the company | Production accounts and tokens should belong to the organisation, not to an individual. | [Module 1 SETUP.md](../4-%20module%201-%20Business%20Discovery/2-%20SETUP.md) |
| 1.2 | **Never-expiring system-user token** | The prototype's 60-day token has to be renewed by hand | [Module 1 SETUP.md § renewal](../4-%20module%201-%20Business%20Discovery/2-%20SETUP.md#token-expiry-and-renewal), `.env` |
| 1.3 | **Separate Instagram accounts** for Module 1 (API) and Module 2 (browser) | Removes a single point of failure | [KNOWN_LIMITATIONS.md § 8](2-%20KNOWN_LIMITATIONS.md#8-prototype-setup) |
| 1.6 | **Meta app review for "Instagram Public Content Access"** | Lets the API search hashtags, so posts by others no longer depend on the browser | [KNOWN_LIMITATIONS.md § 5](2-%20KNOWN_LIMITATIONS.md#5-posts-by-others) |
| 1.4 | **Legal/compliance review** of browser collection and data retention | Automated browsing is against Instagram's terms. Module 2 is still needed for stories, comments, reposts and withheld videos. | [KNOWN_LIMITATIONS.md § 3](2-%20KNOWN_LIMITATIONS.md#3-browser-risks) |
| 1.5 | **Personal data in comments:** decide whether to keep, anonymise or drop commenter usernames | Usernames are stored today (`comments.username`, `mentions.author`). Analysis doesn't need them, and privacy rules may require removing them. | `comments` table, [KNOWN_LIMITATIONS.md § 4](2-%20KNOWN_LIMITATIONS.md#4-comments) |

## 2. Running unattended

| # | Task | Why | Where |
|---|---|---|---|
| 2.1 | **Automatic scheduling**, twice a day | Stories expire after 24h. Today someone must run it by hand. | **Designed and tested: [Design A below](#design-a--automatic-scheduled-crawling)** |
| 2.2 | **Server deployment:** Python + Playwright + Chromium, a persistent `4- login/` folder per server, one-time `save_session.py` on the server | It currently runs on a laptop | [Module 2 SETUP.md](../5-%20module%202-%20Browser/2-%20SETUP.md) |
| 2.3 | **Headless browser / anti-bot setup** for servers (no screen, server internet addresses) | The browser is the fragile part. See [KNOWN_LIMITATIONS.md § 3](2-%20KNOWN_LIMITATIONS.md#3-browser-risks). | `config.py` (`HEADLESS`), team's anti-bot measures |
| 2.4 | **Alerts** (email/Teams) on exit code `2` (token or login needed), repeated `0 items`, failed runs | Today problems only show in the terminal and the logs | `3- main.py` exit codes, `runs` table |

## 3. Storage and scale

| # | Task | Why | Where |
|---|---|---|---|
| 3.1 | **SQLite → Postgres** (or the platform's database) | Multiple writers, larger volumes, shared access. The unique keys and `ON CONFLICT` writes carry over unchanged; the post merge's locked transaction becomes `SELECT … FOR UPDATE`. | `pipeline/store.py` only (plain SQL) |
| 3.2 | **Media → cloud storage** (S3/Azure Blob) | Media volume grows with every run | `pipeline/media.py` only |
| 3.3 | **More banks**, including global ones | Add entries to `1- collection_rules.yaml`. `country`, `region`, `timezone`, `languages` are already there. | `1- collection_rules.yaml` |
| 3.4 | **Scale limits:** API ≈150 calls/hour (≈2 calls per bank per run). The browser needs about 2 visits per bank (stories + profile) plus 2 every 12 hours for posts by others, plus 1 per post whose comments are due, capped at 50 visits/run. At large scale, run the browser with several accounts in parallel, or collect comments only for priority banks. | Avoid hitting Meta's limits and getting browser accounts challenged | `config.py` |
| 3.5 | **Retention for the snapshot tables:** `text_en` / `text_ar` keep a full snapshot per run (about 1,800 rows per run for 5 banks). At hundreds of banks and daily runs, keep every run for e.g. 90 days and one per week after that. Deduplication itself already holds at any scale ([5- DEDUPLICATION.md](5-%20DEDUPLICATION.md)). | Keeps the two text tables a manageable size without losing the history | `6- analysis/3- code/2- text_tables.py`, `config.py` |
| 3.6 | **History backfill**, if analysis needs data from more than 14 days before the first run | A bank's first run goes back 14 days (`ENGAGEMENT_TRACK_DAYS`) | `config.py` |

## 4. Connecting to the larger system

| # | Task | Why | Where |
|---|---|---|---|
| 4.1 | **Define the hand-off format** with the downstream team (enrichment, dashboards) | The crawler already produces one standard post record. The raw data is kept too, so any field can be re-extracted later. | `pipeline/store.py` (`posts`, `media` tables), `8- data/raw/`, `7- export.py` |
| 4.2 | **Analysis**: text in images, video scenes and speech, English + Arabic text tables (Claude Haiku translation, reviewed by an Arabic speaker), intel per post, comment insights, reports. Next: grow the keyword lists, glossary and reference examples; choose the translation model from the review results. | Offers often appear only in images; comments show what customers ask and bring up | [6- analysis/](../6-%20analysis/1-%20README.md) |
| 4.3 | **Other platforms** (LinkedIn, X, bank websites) as new collectors producing the same record | Same pipeline, more sources | Earlier LinkedIn prototype (not in this repo) |

## 5. Code quality and maintenance

| # | Task | Why | Where |
|---|---|---|---|
| 5.1 | **Run the tests automatically** (CI) on every change | 60+ offline checks already exist | `10- initial tests/` |
| 5.2 | **Rename module folders** to importable names (e.g. `module1_business_discovery`) if they become Python packages | Spaces in folder names make imports and some tools awkward | `module 1- …`, `module 2- …`, `3- main.py`, docs |
| 5.3 | **Watch Meta's API version** (currently `v26.0`). Versions retire after about 2 years. | Old versions stop working | `config.py` → `GRAPH_API_VERSION` |
| 5.4 | **Watch Instagram's web data format.** If the browser starts reporting `0 items`, compare `8- data/raw/` with the parser. | Instagram changes its internal format without notice | `ig_browser.py` (`find_media`, `to_record`) |

---

# Detailed designs

## Design A — Automatic scheduled crawling

> **Note:** `3- main.py` runs the whole pipeline (both collectors, the analysis, the data check and the Excel file), so a scheduler only needs `SCHEDULED_JOBS = [os.path.join(BASE_DIR, "3- main.py")]` instead of the browser script below.

### What it is
A `scheduler.py` in `instagram/` that runs the collectors automatically at fixed times, on any machine (laptop, office PC or server), instead of someone starting them by hand.

### Why it matters
- **Stories expire after 24 hours.** If runs are slightly more than 24h apart, a story posted just after one run can disappear before the next. Running **twice a day (09:00 and 21:00 UAE time)** means no story is missed.
- Posts are safe with any daily run, because the crawler always scrolls back to the last post it already has.

### Design
| Feature | Behaviour |
|---|---|
| Fixed times | `SCHEDULE_TIMES = ["09:00", "21:00"]` in `SCHEDULE_TIMEZONE = "Asia/Dubai"`, correct on machines in any time zone |
| Random start delay | 0–10 min late each time, so it isn't the exact same second daily |
| Catch-up | On start, crawl immediately if the last crawl (from the `runs` table) is older than 12h |
| Crash isolation | Each collector runs as a separate process, so a crash can't stop the scheduler |
| Timeout | A crawl hanging longer than 90 min is stopped |
| Lock | Two crawls never overlap. A lock left by a crashed crawl is cleared automatically. |
| Login alert | If a collector exits with code 2 (Instagram needs a human), it writes `8- data/ALERT_NEEDS_LOGIN.txt`, keeps trying at each scheduled time, and deletes the alert once logins work again |
| Job list | `SCHEDULED_JOBS` runs collectors in order. Module 1 (Business Discovery) gets added before Module 2 once it exists. |
| Server mode | `python scheduler.py --once` runs one crawl and exits, for servers that use cron / Task Scheduler instead of a long-running process |
| Log | `8- data/logs/scheduler.log` |

### Needed to add it back
1. Create `instagram/scheduler.py` from the code below.
2. Add the settings block below to `config.py` (above the bank registry).
3. Add `tzdata` to `requirements.txt` (time zones on Windows / minimal servers).
4. Optional: restore `10- initial tests/test_scheduler.py` (13 tests: timing across time zones, lock, alert file, failure isolation). The test list is below.

### Things the code can't do by itself (deployment decisions)
- **Something must start the scheduler and keep it running.** On a laptop, the terminal stays open. On a server, it's registered once as a service that restarts automatically, or cron runs `scheduler.py --once` at the scheduled times.
- **The Instagram login is per machine.** On a new machine, run `save_session.py` there once (expect one verification code).
- **Servers usually have no screen.** Set `HEADLESS = True`. Instagram is more suspicious of invisible browsers and server internet connections, which is where the anti-bot measures come in.

<details>
<summary><b>config.py settings block</b></summary>

```python
# =========================================================
# SCHEDULE (scheduler.py)
# =========================================================
# Twice a day: stories last 24h, so runs 12h apart never miss one.
# Times are in SCHEDULE_TIMEZONE, whatever machine this runs on.
SCHEDULE_TIMES = ["09:00", "21:00"]

SCHEDULE_TIMEZONE = "Asia/Dubai"

SCHEDULE_JITTER_MINUTES = 10       # start up to this many minutes late, so it's not the exact same second daily

CATCH_UP_AFTER_HOURS = 12          # on start, run immediately if the last run is older than this

RUN_TIMEOUT_MINUTES = 90           # kill a run that hangs longer than this

# collectors run in this order each cycle (Module 1 is added here once it exists)
SCHEDULED_JOBS = [
    os.path.join(BROWSER_DIR, "code", "ig_browser.py"),
]
```
</details>

<details>
<summary><b>scheduler.py (tested, 2026-10-26)</b></summary>

```python
# =========================================================
# INSTAGRAM CRAWLER — SCHEDULER
# =========================================================
# Runs the collectors automatically at SCHEDULE_TIMES (config.py),
# on any machine — laptop, office PC or server.
#
# Usage (from the instagram/ folder or anywhere):
#   python scheduler.py           # keep running; crawl at the scheduled times
#   python scheduler.py --once    # run one crawl now and exit
#                                 # (for servers that use cron / Task Scheduler)
# =========================================================
import argparse
import logging
import os
import random
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import config


log = logging.getLogger("scheduler")

TZ = ZoneInfo(config.SCHEDULE_TIMEZONE)

LOCK_FILE = os.path.join(config.DATA_DIR, "crawl.lock")

ALERT_FILE = os.path.join(config.DATA_DIR, "ALERT_NEEDS_LOGIN.txt")

NEEDS_HUMAN_EXIT_CODE = 2


def next_run_after(now):
    """Next scheduled time after 'now' (in the schedule's time zone)."""

    local = now.astimezone(TZ)

    candidates = []

    for day_offset in (0, 1):

        day = local.date() + timedelta(days=day_offset)

        for hhmm in config.SCHEDULE_TIMES:

            hour, minute = map(int, hhmm.split(":"))

            candidates.append(datetime(day.year, day.month, day.day, hour, minute, tzinfo=TZ))

    return min(t for t in candidates if t > local)


def last_crawl_time():
    """When the last crawl started (from the run log), or None."""

    if not os.path.exists(config.DB_PATH):
        return None

    db = sqlite3.connect(config.DB_PATH)

    try:
        row = db.execute("SELECT MAX(started_at_utc) FROM runs").fetchone()
    except sqlite3.Error:
        return None
    finally:
        db.close()

    return datetime.fromisoformat(row[0]) if row and row[0] else None


def sleep_until(target):
    """Sleep in short steps so Ctrl+C works and clock changes are handled."""

    while True:

        remaining = (target - datetime.now(timezone.utc)).total_seconds()

        if remaining <= 0:
            return

        time.sleep(min(remaining, 60))


def acquire_lock():

    if os.path.exists(LOCK_FILE):

        age_minutes = (time.time() - os.path.getmtime(LOCK_FILE)) / 60

        if age_minutes < config.RUN_TIMEOUT_MINUTES + 10:
            return False

        log.warning("Removing stale lock (%.0f min old).", age_minutes)

        os.remove(LOCK_FILE)

    with open(LOCK_FILE, "w") as f:
        f.write(f"{os.getpid()} {datetime.now().isoformat()}")

    return True


def release_lock():

    if os.path.exists(LOCK_FILE):
        os.remove(LOCK_FILE)


def crawl():
    """Run every scheduled job once. Returns True if all succeeded."""

    if not acquire_lock():

        log.warning("Another crawl is already running — skipping this one.")

        return False

    all_ok = True

    try:

        for job in config.SCHEDULED_JOBS:

            name = os.path.basename(job)

            log.info("▶ Starting %s", name)

            try:

                result = subprocess.run(
                    [sys.executable, job],
                    cwd=os.path.dirname(job),
                    timeout=config.RUN_TIMEOUT_MINUTES * 60,
                )

                code = result.returncode

            except subprocess.TimeoutExpired:

                log.error("✖ %s took longer than %d min — stopped.", name, config.RUN_TIMEOUT_MINUTES)

                all_ok = False

                continue

            if code == 0:

                log.info("✔ %s finished.", name)

                if os.path.exists(ALERT_FILE):
                    os.remove(ALERT_FILE)   # login works again

            elif code == NEEDS_HUMAN_EXIT_CODE:

                all_ok = False

                log.critical("🛑 %s needs a human: log in again with save_session.py.", name)

                with open(ALERT_FILE, "w", encoding="utf-8") as f:
                    f.write(
                        f"{datetime.now(TZ):%Y-%m-%d %H:%M} — Instagram needs a login or verification.\n"
                        f"Run: python \"5- module 2- Browser/3- code/save_session.py\" on this machine.\n"
                        f"The scheduler keeps trying at each scheduled time.\n"
                    )

            else:

                all_ok = False

                log.error("✖ %s failed (exit code %s) — see its log in 8- data/logs/.", name, code)

    finally:

        release_lock()

    return all_ok


def setup_logging():

    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-8s %(message)s",
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler(os.path.join(config.LOG_DIR, "scheduler.log"), encoding="utf-8"),
        ],
    )


def main():

    parser = argparse.ArgumentParser(description="Instagram crawler scheduler")

    parser.add_argument("--once", action="store_true", help="run one crawl now and exit")

    args = parser.parse_args()

    setup_logging()

    if args.once:
        sys.exit(0 if crawl() else 1)

    log.info("Scheduler started — crawls at %s (%s). Press Ctrl+C to stop.",
             ", ".join(config.SCHEDULE_TIMES), config.SCHEDULE_TIMEZONE)

    # catch up if the last crawl is too old (machine was off, scheduler was stopped...)
    last = last_crawl_time()

    if last is None or datetime.now(timezone.utc) - last > timedelta(hours=config.CATCH_UP_AFTER_HOURS):

        log.info("Last crawl was %s — catching up now.",
                 "never" if last is None else f"{last.astimezone(TZ):%Y-%m-%d %H:%M}")

        crawl()

    try:

        while True:

            target = next_run_after(datetime.now(timezone.utc))

            jitter = timedelta(minutes=random.uniform(0, config.SCHEDULE_JITTER_MINUTES))

            log.info("Next crawl: %s (%s)", f"{(target + jitter):%Y-%m-%d %H:%M}", config.SCHEDULE_TIMEZONE)

            sleep_until(target + jitter)

            crawl()

    except KeyboardInterrupt:

        log.info("Scheduler stopped.")


if __name__ == "__main__":
    main()
```
</details>

<details>
<summary><b>Tests that passed (10- initial tests/test_scheduler.py)</b></summary>

- 08:00 → next run 09:00 same day
- 12:00 → next run 21:00 same day
- 22:00 → next run 09:00 next day
- exactly 09:00 → next run 21:00 (no double run)
- machine in another time zone (London) still uses UAE time
- successful crawl → True, lock released afterwards
- crawl needing a login → False, alert file written
- next successful crawl clears the alert
- one job failing doesn't stop the next job
- won't start while another crawl holds the lock
- stale lock from a crashed crawl is cleared
</details>

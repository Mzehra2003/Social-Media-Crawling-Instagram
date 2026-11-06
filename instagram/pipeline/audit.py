# =========================================================
# RUN AUDIT — every run checks its own results
# =========================================================
# Run at the end of every 3- main.py run, and any time with 3- main.py --audit.
# Everything here reads the data: nothing is changed.
#
# collection_complete(db, started_at)  did today's posts and stories arrive? If not, the run is tried again
# check(db, started_at)                what needs attention, and one line of figures
# =========================================================
import glob
import json
import os
from datetime import datetime

import config
from pipeline import privacy

MAX_WAITING_SHARE = 0.01   # more text than this without its second language needs attention

MAX_UNCHECKED_POSTS = 10   # more posts by others than this without Haiku's answer needs attention

NOT_A_FAILURE = ("VisitBudgetSpent", "NeedsHumanError", "PostGone")   # carried over, a person told, or deleted


def collection_complete(db, started_at):
    """True if every bank's posts and stories were collected. A bank's API failure doesn't count when
    the browser covered it. Stories expire, so a day isn't finished while any are still to come."""

    for bank in config.BANKS:

        latest = {(r["collector"], r["task"]): r for r in db.execute(
            "SELECT * FROM runs WHERE bank_id = ? AND started_at_utc >= ? ORDER BY id", (bank["id"], started_at))}

        failed = lambda r: r is not None and not r["ok"] and r["error"] not in NOT_A_FAILURE   # noqa: E731

        api, browser = latest.get(("api", "profile")), latest.get(("browser", "profile"))

        if failed(latest.get(("browser", "stories"))):
            return False

        if (api or browser) and not any(r and r["ok"] for r in (api, browser)) and (failed(api) or failed(browser)):
            return False

    return True


def format_problems(db, started_at):
    """Instagram changing what it sends looks like nothing arriving, so a whole kind of data missing is reported."""

    found = []

    visits, with_comments = db.execute(
        """SELECT COUNT(*), COALESCE(SUM(items_found > 0), 0) FROM runs
           WHERE task = 'comments' AND started_at_utc >= ? AND COALESCE(error, '') NOT IN (?, ?, ?)""",
        (started_at, *NOT_A_FAILURE)).fetchone()

    if visits >= 3 and not with_comments:
        found.append(f"None of {visits} comment visits returned a comment: Instagram's format may have changed")

    searches, candidates = db.execute(
        "SELECT COUNT(*), COALESCE(SUM(items_found), 0) FROM runs WHERE task = 'mentions' AND ok = 1 AND started_at_utc >= ?",
        (started_at,)).fetchone()

    if searches and not candidates:
        found.append(f"None of {searches} searches found a post by others: Instagram's format may have changed")

    for source in ("api", "browser"):

        readings, likes, comments = db.execute(
            """SELECT COUNT(*), COUNT(likes), COUNT(comments) FROM engagement
               WHERE source = ? AND collected_at_utc >= ?""", (source, started_at)).fetchone()

        if readings >= 10 and not (likes or comments):
            found.append(f"{readings} {source} readings hold no likes or comments: the format may have changed")

    return found


def text_problems(db, started_at):
    """This run's text rows: present, readable metadata, files that exist, nothing personal left."""

    rows = db.execute("SELECT text_eng, metadata FROM text_en WHERE run_id = ?", (started_at,)).fetchall()

    bad_metadata = missing_files = personal = 0

    for row in rows:

        personal += bool(privacy.mask(row["text_eng"])[1])

        try:
            meta = json.loads(row["metadata"] or "{}")
        except ValueError:
            bad_metadata += 1
            continue

        names = {meta.get("file"), *(meta.get("files") or [])} - {None}

        missing_files += sum(not os.path.exists(os.path.join(config.DATA_DIR, name)) for name in names)

    waiting = db.execute(
        "SELECT COUNT(*) FROM text_ar WHERE run_id = ? AND text_ar IS NULL", (started_at,)).fetchone()[0]

    arabic_personal = sum(bool(privacy.mask(r[0])[1]) for r in db.execute(
        "SELECT text_ar FROM text_ar WHERE run_id = ?", (started_at,)))

    found = []

    if not rows:
        found.append("No text rows were saved for this run")

    if bad_metadata:
        found.append(f"{bad_metadata} text rows have unreadable metadata")

    if missing_files:
        found.append(f"{missing_files} files named in this run's text rows are missing")

    if personal or arabic_personal:
        found.append(f"{personal + arabic_personal} text rows still hold a personal number")

    if rows and waiting / len(rows) > MAX_WAITING_SHARE:
        found.append(f"{waiting} of {len(rows)} text rows are waiting for a translation")

    return found


def result_problems(db, started_at):
    """Downloads, media reading, Haiku, intel, reports and Excel."""

    count = lambda sql, *args: db.execute(sql, args).fetchone()[0]   # noqa: E731

    found = []

    not_downloaded = count(
        """SELECT COUNT(*) FROM media m JOIN posts p ON p.shortcode = m.shortcode
           WHERE p.first_seen_utc >= ? AND m.local_path IS NULL AND COALESCE(m.missing, 0) = 0""", started_at)

    if not_downloaded:
        found.append(f"{not_downloaded} new images or videos could not be downloaded")

    unread = count("SELECT COUNT(*) FROM media_text WHERE status != 'ok' AND processed_at_utc >= ?", started_at)

    if unread:
        found.append(f"{unread} images or videos could not be read")

    unchecked = count("SELECT COUNT(*) FROM mentions WHERE relevance_checked_at_utc IS NULL")

    if unchecked > MAX_UNCHECKED_POSTS:
        found.append(f"{unchecked} posts by others have no answer from Haiku yet")

    failed_calls = count("SELECT COUNT(*) FROM llm_calls WHERE called_at_utc >= ? AND status LIKE 'failed%'", started_at)

    if failed_calls:
        found.append(f"{failed_calls} Haiku calls failed: check ANTHROPIC_API_KEY and the account")

    no_intel = count("SELECT COUNT(*) FROM posts p WHERE NOT EXISTS (SELECT 1 FROM intel i WHERE i.shortcode = p.shortcode)")

    if no_intel:
        found.append(f"{no_intel} posts have no intel")

    run_start = datetime.fromisoformat(started_at)

    started = run_start.timestamp()

    reports = glob.glob(os.path.join(config.REPORTS_DIR, f"{run_start.astimezone():%Y_%m_%d}", "*"))

    if not reports or max(map(os.path.getmtime, reports)) < started:
        found.append("This run's reports were not written")

    if not os.path.exists(config.EXPORT_FILE) or os.path.getmtime(config.EXPORT_FILE) < started:
        found.append("instagram_data.xlsx wasn't rewritten: if it was open in Excel, a dated copy is beside it")

    return found


def check(db, started_at):
    """(what needs attention, one line of figures) for the run that started at started_at."""

    found = format_problems(db, started_at) + text_problems(db, started_at) + result_problems(db, started_at)

    text_rows, waiting = db.execute(
        "SELECT COUNT(*), COALESCE(SUM(text_ar IS NULL), 0) FROM text_ar WHERE run_id = ?", (started_at,)).fetchone()

    calls = db.execute("SELECT COUNT(*) FROM llm_calls WHERE called_at_utc >= ?", (started_at,)).fetchone()[0]

    figures = (f"Run audit: {text_rows} text rows ({waiting} waiting for a translation), {calls} LLM calls, "
               f"{len(found)} problem(s).")

    return found, figures

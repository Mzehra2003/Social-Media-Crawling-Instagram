# =========================================================
# INSTAGRAM CRAWLER — ONE COMMAND FOR THE WHOLE RUN
# =========================================================
# COLLECT
#   1. Module 1 (official API) and Module 2 (browser) run TOGETHER:
#        API     → posts, likes, comment counts, views — every bank
#        browser → stories, reposts, comment text (+ the bank's replies),
#                  posts by other users that tag or mention the bank
#   2. Short browser pass for what is only known once the API has finished:
#        videos Meta withheld, and banks the API failed on
#   3. Run summary: one line per bank, saved to 8- data/logs/
#
# ANALYSE (6- analysis/3- code/, in file order)
#   1- read_media.py    text inside new images; new videos broken into scenes
#                       (screenshot + text each) and their speech turned into text
#                       (local — skipped if EasyOCR isn't installed)
#   2- text_tables.py   every piece of text from this run in English (text_en) and
#                       Arabic (text_ar), with a snapshot of its numbers. Claude Haiku
#                       translates and describes video scenes (skipped without
#                       ANTHROPIC_API_KEY; the original text is still saved)
#   3- extract_intel.py intel per post/story (campaign type, product, offer, CTA,
#                       segment…), the same for posts by others, and comment insights —
#                       keyword rules, seconds; checked against hand-checked examples
#   4- bank_reports.py  one report per bank + a cross-bank overview (8- data/reports/<date>/)
#
# DATA CHECK — confirms no duplicates and no loose rows (pipeline/integrity.py)
#
# If there's no API token in instagram/.env, the API is skipped and the
# browser collects everything.
#
# Usage (from the repo folder):
#   python "instagram/3- main.py"
#   python "instagram/3- main.py" --simulate-api-failure adcb   # test: API "fails" for
#                                                          # one bank → browser covers it
# =========================================================
import argparse
import importlib.util
import os
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import config  # noqa: E402
from pipeline import integrity  # noqa: E402
from pipeline.store import Store  # noqa: E402


MODULE_1 = config.MODULE_1_SCRIPT

MODULE_2 = config.MODULE_2_SCRIPT

READ_MEDIA = config.READ_MEDIA_SCRIPT

TEXT_TABLES = config.TEXT_TABLES_SCRIPT

EXTRACT_INTEL = config.EXTRACT_INTEL_SCRIPT

BANK_REPORTS = config.BANK_REPORTS_SCRIPT

NEEDS_HUMAN_EXIT_CODE = 2

UAE = ZoneInfo("Asia/Dubai")


def start(script, env, *args):
    """Start a collector in the background (its log lines are tagged [API] / [Browser])."""
    return subprocess.Popen([sys.executable, script, *args], cwd=os.path.dirname(script), env=env)


# =========================================================
# RUN SUMMARY
# =========================================================
def run_summary(started_at, needs_human):
    """One line per bank: what was collected in this run, and what needs attention."""

    db = sqlite3.connect(config.DB_PATH, timeout=60)

    db.row_factory = sqlite3.Row

    store = Store()

    lines = []

    attention = []

    header = (f"{'Bank':<27}{'API':<12}{'Browser':<12}{'Stories':<10}{'Comments':<11}{'Mentions':<10}"
              f"{'New posts':<11}{'New stories':<13}Result")

    lines += ["", "=" * len(header), f"RUN SUMMARY — {datetime.now(UAE):%Y-%m-%d %H:%M} UAE",
              "=" * len(header), header, "-" * len(header)]

    for bank in config.BANKS:

        runs = {}

        comment_posts = comment_count = comment_failed = 0

        for r in db.execute(
            "SELECT * FROM runs WHERE bank_id = ? AND started_at_utc >= ? ORDER BY id",
            (bank["id"], started_at),
        ):
            if r["task"] == "comments":
                comment_posts += 1
                comment_count += r["items_found"] or 0
                comment_failed += 0 if r["ok"] else 1
            else:
                runs[(r["collector"], r["task"])] = r   # later runs of a task overwrite earlier ones

        def cell(key):
            r = runs.get(key)
            if r is None:
                return "—"
            return f"{r['items_found']} items" if r["ok"] else "FAILED"

        new_posts, new_stories = db.execute(
            """SELECT SUM(kind != 'story'), SUM(kind = 'story') FROM posts
               WHERE bank_id = ? AND first_seen_utc >= ?""",
            (bank["id"], started_at),
        ).fetchone()

        api, browser, stories = (runs.get(("api", "profile")), runs.get(("browser", "profile")),
                                 runs.get(("browser", "stories")))

        posts_ok = (api and api["ok"]) or (browser and browser["ok"])

        if api and not api["ok"] and browser and browser["ok"]:
            result = "OK (browser covered for API)"
            attention.append(f"{bank['name']}: API failed ({api['error']}) — browser covered it; check if it repeats")
        elif posts_ok or not (api or browser):
            result = "OK"   # no profile run = collected recently, nothing to do
        else:
            result = "POSTS NOT COLLECTED"
            attention.append(f"{bank['name']}: posts not collected — see 8- data/logs/")

        if stories and not stories["ok"]:
            result += " · stories failed"
            attention.append(f"{bank['name']}: stories failed — retried next run")

        if comment_failed:
            attention.append(f"{bank['name']}: comments failed on {comment_failed} post(s) — retried next run")

        missing = len(store.missing_videos({bank["id"]}))

        if missing:
            attention.append(f"{bank['name']}: {missing} video(s) still missing — fetched next run")

        comments_cell = f"{comment_count} ({comment_posts}p)" if comment_posts else "—"

        lines.append(
            f"{bank['name'][:26]:<27}{cell(('api', 'profile')):<12}{cell(('browser', 'profile')):<12}"
            f"{cell(('browser', 'stories')):<10}{comments_cell:<11}{cell(('browser', 'mentions')):<10}"
            f"{new_posts or 0:<11}{new_stories or 0:<13}{result}"
        )

    if needs_human:
        attention.insert(0, "A human is needed (API token or Instagram login) — see messages above")

    lines += ["-" * len(header),
              "Comments = comments collected (posts visited). Mentions = candidate posts by others found (the analysis sets noise aside). "
              "Visit cap / skipped items carry over to the next run.",
              "Needs attention:" if attention else "Needs attention: nothing"]

    lines += [f"  • {a}" for a in attention]

    store.close()

    db.close()

    text = "\n".join(lines)

    print(text, flush=True)

    with open(os.path.join(config.LOG_DIR, f"summary_{datetime.now():%Y_%m_%d}.log"), "a", encoding="utf-8") as f:
        f.write(text + "\n")


# =========================================================
# RUN
# =========================================================
def main():

    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="Instagram crawler — Module 1 and Module 2 together")

    parser.add_argument("--simulate-api-failure", metavar="BANK_ID",
                        help="TEST ONLY: make the API fail for this bank, to check the browser takes over")

    args = parser.parse_args()

    if args.simulate_api_failure and args.simulate_api_failure not in config.BANKS_BY_ID:
        parser.error(f"unknown bank id '{args.simulate_api_failure}' — see 1- collection_rules.yaml")

    env = os.environ.copy()

    if args.simulate_api_failure:
        env["IG_SIMULATE_API_FAILURE"] = args.simulate_api_failure
        print(f"🧪 TEST: simulating an API failure for '{args.simulate_api_failure}'")

    started_at = datetime.now(timezone.utc).isoformat()

    env["IG_RUN_ID"] = started_at   # one run id for both collectors and the analysis (config.RUN_ID)

    needs_human = False

    # ---- 1. both collectors at the same time ----
    print("\n========== Collecting: Module 1 (API) + Module 2 (browser), together ==========", flush=True)

    api = None

    if config.IG_ACCESS_TOKEN and config.IG_BUSINESS_ID:
        api = start(MODULE_1, env)
    else:
        print("ℹ️  No API token in instagram/.env — Module 1 skipped, the browser collects everything.")

    browser = start(MODULE_2, env)

    if api is not None and api.wait() == NEEDS_HUMAN_EXIT_CODE:
        needs_human = True
        print("⚠️  Module 1 token problem — the browser covers the banks this run.")

    if browser.wait() == NEEDS_HUMAN_EXIT_CODE:
        needs_human = True

    # ---- 2. what can only be known after the API finished ----
    store = Store()

    leftover_videos = len(store.missing_videos({b["id"] for b in config.BANKS}))

    failed_banks = store.banks_api_just_failed(config.BANKS)

    store.close()

    if (leftover_videos or failed_banks) and not needs_human:

        print(f"\n========== After the API: {leftover_videos} withheld video(s), "
              f"API failed for: {failed_banks or 'none'} ==========", flush=True)

        if start(MODULE_2, env, "--after-api").wait() == NEEDS_HUMAN_EXIT_CODE:
            needs_human = True

    # ---- 3. summary ----
    run_summary(started_at, needs_human)

    # ---- analysis 1: text in new images; new videos → scenes + speech ----
    if importlib.util.find_spec("easyocr"):
        print("\n========== Analysis 1/4: images, video scenes + speech ==========", flush=True)
        start(READ_MEDIA, env).wait()
    else:
        print("\nℹ️  EasyOCR not installed — skipping images and videos (see instagram/6- analysis/2- SETUP.md).")

    # ---- analysis 2: this run's text in English + Arabic (Haiku translates) ----
    print("\n========== Analysis 2/4: English + Arabic text tables ==========", flush=True)
    start(TEXT_TABLES, env, "--since", started_at).wait()

    # ---- analysis 3: intel per post/story + comment insights (rules, seconds) ----
    print("\n========== Analysis 3/4: intel and comment insights ==========", flush=True)
    start(EXTRACT_INTEL, env).wait()

    # ---- analysis 4: per-bank reports + overview (seconds) ----
    print("\n========== Analysis 4/4: reports ==========", flush=True)
    start(BANK_REPORTS, env).wait()

    # ---- data check: no duplicates, no loose rows ----
    data_check()

    sys.exit(NEEDS_HUMAN_EXIT_CODE if needs_human else 0)


def data_check():
    """Confirm the database holds no duplicates and no loose rows (9- docs/5- DEDUPLICATION.md)."""

    store = Store()

    found = integrity.problems(store.db)

    store.close()

    text = ("✅ Data check: no duplicates, no loose rows." if not found
            else "⚠️  Data check found problems:\n" + "\n".join(f"  • {p}" for p in found))

    print("\n" + text, flush=True)

    with open(os.path.join(config.LOG_DIR, f"summary_{datetime.now():%Y_%m_%d}.log"), "a", encoding="utf-8") as f:
        f.write(text + "\n")


if __name__ == "__main__":
    main()

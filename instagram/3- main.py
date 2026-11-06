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
#                       translates, describes video scenes and checks relevance (skipped without
#                       ANTHROPIC_API_KEY; the original text is still saved)
#   3- extract_intel.py intel per post/story (campaign type, product, offer, CTA,
#                       segment…), the same for posts by others, and comment insights —
#                       keyword rules, seconds; checked against hand-checked examples
#   4- bank_reports.py  one report per bank + a cross-bank overview (8- data/reports/<date>/)
#
# DATA CHECK — confirms no duplicates and no loose rows, and removes exact repeats (pipeline/integrity.py)
# RUN AUDIT — the run checks its own results (pipeline/audit.py); also any time with --audit
# EXCEL — everything in one file, 8- data/instagram_data.xlsx (rewritten every run)
# AFTER THE RUN (pipeline/unattended.py) — a database backup, old logs removed, and a
#   message to the team if anything needs attention. One run at a time (a run lock),
#   so it's safe to start on a schedule.
#
# If there's no API token in instagram/.env, the API is skipped and the
# browser collects everything.
#
# Usage (from the repo folder):
#   python "instagram/3- main.py"
#   python "instagram/3- main.py" --schedule                    # run by itself every day on this
#                                                               # machine (--unschedule removes it)
#   python "instagram/3- main.py" --status                      # is it registered, did today's run finish
#   python "instagram/3- main.py" --audit                       # check the results of the latest run
#   python "instagram/3- main.py" --if-due                      # what the schedule starts every hour: runs
#                                                               # only if today's run hasn't finished
#   python "instagram/3- main.py" --simulate-api-failure adcb   # test: API "fails" for
#                                                          # one bank → browser covers it
# =========================================================
import argparse
import importlib.util
import os
import subprocess
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import config  # noqa: E402
from config import NEEDS_HUMAN_EXIT_CODE  # noqa: E402
from pipeline import audit, integrity, unattended  # noqa: E402
from pipeline.store import Store  # noqa: E402

TIMED_OUT = -1


def start(script, env, *args):
    """Start a collector in the background (its log lines are tagged [API] / [Browser])."""
    return subprocess.Popen([sys.executable, script, *args], cwd=os.path.dirname(script), env=env)


def wait_for(process, hours):
    """Wait for a step. One that has hung is stopped, with everything it started (a browser), and
    the run carries on. Returns its exit code (TIMED_OUT if it was stopped)."""

    try:
        return process.wait(timeout=hours * 3600)

    except subprocess.TimeoutExpired:

        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True)
        else:
            process.kill()

        process.wait()

        return TIMED_OUT


def analysis_step(name, script, env, attention, *args, hours=config.ANALYSIS_STEP_LIMIT_HOURS):
    """One step after collecting. Tried again once at once; if it still fails, the team is told and the
    run carries on, because each step works from what is stored. Returns True if it succeeded."""

    print(f"\n========== {name} ==========", flush=True)

    code = None

    for _ in range(2):

        code = wait_for(start(script, env, *args), hours)

        if code == 0:
            return True

    attention.append(f"{name} failed twice (exit code {code}): see 8- data/logs/")

    return False


def guarded(name, work, attention):
    """A check that fails must not stop the run: it's reported like anything else."""

    try:
        work()
    except Exception as e:
        attention.append(f"{name} failed: {e}")


def finished(process, name, problems):
    """Wait for a collector. If it stopped because a person must act (token, login), or with an
    unexpected error, note it for the run summary — it never passes silently. Returns its exit code."""

    code = wait_for(process, config.COLLECT_LIMIT_HOURS)

    if code == TIMED_OUT:
        problems.append(f"{name} hung and was stopped after {config.COLLECT_LIMIT_HOURS} hours; tried again next run")
    elif code == NEEDS_HUMAN_EXIT_CODE:
        problems.append(f"{name}: a person needs to act (API access, token or Instagram login) — see the messages above")
    elif code != 0:
        problems.append(f"{name} stopped with an error (exit code {code}) — see 8- data/logs/; tried again next run")

    return code


def write_to_summary_log(text):
    """Add text to today's run summary log (8- data/logs/summary_<date>.log)."""

    with open(os.path.join(config.LOG_DIR, f"summary_{datetime.now():%Y_%m_%d}.log"), "a", encoding="utf-8") as f:
        f.write(text + "\n")


# =========================================================
# RUN SUMMARY
# =========================================================
def run_summary(started_at, problems):
    """One line per bank: what was collected in this run, and what needs attention
    (starting with any collector that stopped)."""

    store = Store()

    db = store.db

    lines = []

    attention = list(problems)

    not_shown = 0   # comment visits where Instagram counts comments but showed none: no action possible, so not an alert

    header = (f"{'Bank':<27}{'API':<12}{'Browser':<12}{'Stories':<10}{'Comments':<11}{'Mentions':<10}"
              f"{'New posts':<11}{'New stories':<13}Result")

    lines += ["", "=" * len(header), f"RUN SUMMARY — {datetime.now(config.UAE):%Y-%m-%d %H:%M} UAE",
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
                not_shown += 1 if r["ok"] and not r["items_found"] and not r["error"] else 0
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

    lines += ["-" * len(header),
              "Comments = comments collected (posts visited). Mentions = candidate posts by others found (the analysis sets noise aside). "
              "Visit cap / skipped items carry over to the next run.",
              f"Comments not shown by Instagram: {not_shown} post(s) counted comments but showed none (visited again, up to "
              f"{config.COMMENT_VISIT_ATTEMPTS} visits).",
              "Needs attention:" if attention else "Needs attention: nothing"]

    lines += [f"  • {a}" for a in attention]

    store.close()

    text = "\n".join(lines)

    print(text, flush=True)

    write_to_summary_log(text)

    return attention


# =========================================================
# RUN
# =========================================================
def main():

    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="Instagram crawler — Module 1 and Module 2 together")

    parser.add_argument("--simulate-api-failure", metavar="BANK_ID",
                        help="TEST ONLY: make the API fail for this bank, to check the browser takes over")

    parser.add_argument("--schedule", action="store_true",
                        help=f"register the daily run on this machine ({config.RUN_TIME_UAE} UAE), and exit")

    parser.add_argument("--unschedule", action="store_true", help="remove the daily run from this machine, and exit")

    parser.add_argument("--status", action="store_true", help="is the daily run registered, did today's run finish")

    parser.add_argument("--if-due", action="store_true", help="run only if today's run hasn't finished (the schedule uses this)")

    parser.add_argument("--audit", action="store_true", help="check the results of the latest run, and exit")

    args = parser.parse_args()

    if args.schedule:
        sys.exit(unattended.install_schedule())

    if args.unschedule:
        sys.exit(unattended.remove_schedule())

    if args.status:
        sys.exit(unattended.status())

    if args.audit:
        sys.exit(audit_latest_run())

    if args.simulate_api_failure and args.simulate_api_failure not in config.BANKS_BY_ID:
        parser.error(f"unknown bank id '{args.simulate_api_failure}' — see 1- collection_rules.yaml")

    env = os.environ.copy()

    if args.simulate_api_failure:
        env["IG_SIMULATE_API_FAILURE"] = args.simulate_api_failure
        print(f"🧪 TEST: simulating an API failure for '{args.simulate_api_failure}'")

    if args.if_due:
        sys.exit(unattended.run_if_due(datetime.now(timezone.utc), lambda: locked_run(env)))

    sys.exit(locked_run(env))


def locked_run(env):
    """One run, with nothing else running, and the machine kept awake. Returns the exit code."""

    with unattended.run_lock(), unattended.keep_awake():   # only one run at a time

        started = datetime.now(timezone.utc)

        gap = unattended.attempt_started(started)

        unattended.close_leftover_browser()

        gap += unattended.before_the_run()

        needs_human, attention, collection_complete = run(env)

        # ---- after the run: a database backup, old logs removed, the team told what needs attention ----
        unattended.backup_database()

        unattended.delete_old_files()

        unattended.alert(gap + attention)

        # posts or stories still missing means another attempt; a person having to act doesn't,
        # because repeating it wouldn't help and Instagram must not see a login check retried
        if collection_complete or needs_human:
            unattended.attempt_finished(datetime.now(timezone.utc), started)
            unattended.heartbeat()

    return NEEDS_HUMAN_EXIT_CODE if needs_human else 0


def run(env):
    """The whole pipeline, once. Returns (a person must act?, what needs attention, everything collected?)."""

    started_at = datetime.now(timezone.utc).isoformat()

    env["IG_RUN_ID"] = started_at   # one run id for both collectors and the analysis (config.RUN_ID)

    problems = []   # collectors that stopped: listed under "Needs attention" in the run summary

    marks = [("collecting", datetime.now(timezone.utc))]   # when each stage started, for the runtime line

    # ---- 1. both collectors at the same time ----
    print("\n========== Collecting: Module 1 (API) + Module 2 (browser), together ==========", flush=True)

    api = None

    if config.IG_ACCESS_TOKEN and config.IG_BUSINESS_ID:
        api = start(config.MODULE_1_SCRIPT, env)
    else:
        print("ℹ️  No API token in instagram/.env — Module 1 skipped, the browser collects everything.")

    browser = start(config.MODULE_2_SCRIPT, env)

    codes = [finished(api, "Module 1 (API)", problems)] if api else []

    codes.append(finished(browser, "Module 2 (browser)", problems))

    # ---- 2. what can only be known after the API finished ----
    store = Store()

    leftover_videos = len(store.missing_videos({b["id"] for b in config.BANKS}))

    failed_banks = store.banks_api_just_failed(config.BANKS)

    store.close()

    if (leftover_videos or failed_banks) and NEEDS_HUMAN_EXIT_CODE not in codes:

        print(f"\n========== After the API: {leftover_videos} withheld video(s), "
              f"API failed for: {failed_banks or 'none'} ==========", flush=True)

        codes.append(finished(start(config.MODULE_2_SCRIPT, env, "--after-api"), "Module 2 (browser, after the API)",
                              problems))

    needs_human = NEEDS_HUMAN_EXIT_CODE in codes

    # ---- 3. summary ----
    attention = run_summary(started_at, problems)

    reported = len(attention)   # what comes after this is added to the summary at the end

    store = Store()

    collection_complete = all(code in (0, NEEDS_HUMAN_EXIT_CODE) for code in codes) and audit.collection_complete(store.db, started_at)

    store.close()

    # ---- records that are the same in everything but their ID, before the analysis reads them ----
    guarded("Removing exact repeats", remove_exact_repeats, attention)

    marks.append(("images and videos", datetime.now(timezone.utc)))

    # ---- analysis 1: text in new images; new videos → scenes + speech ----
    if importlib.util.find_spec("easyocr"):
        analysis_step("Analysis 1/4: images, video scenes + speech", config.READ_MEDIA_SCRIPT, env, attention,
                      hours=config.ANALYSIS_MAX_HOURS + 1)
    else:
        attention.append("EasyOCR isn't installed, so images and videos weren't read (see instagram/6- analysis/2- SETUP.md)")

    marks.append(("text tables", datetime.now(timezone.utc)))

    # ---- analysis 2: this run's text in English + Arabic (Haiku translates) ----
    window = unattended.text_window(started_at)

    unattended.text_tables_finished(
        analysis_step("Analysis 2/4: English + Arabic text tables", config.TEXT_TABLES_SCRIPT, env, attention,
                      "--since", started_at, "--from", window), window)

    marks.append(("intel, reports, checks, Excel", datetime.now(timezone.utc)))

    # ---- analysis 3: intel per post/story + comment insights (rules, seconds) ----
    analysis_step("Analysis 3/4: intel and comment insights", config.EXTRACT_INTEL_SCRIPT, env, attention)

    # ---- analysis 4: per-bank reports + overview (seconds) ----
    analysis_step("Analysis 4/4: reports", config.BANK_REPORTS_SCRIPT, env, attention)

    # ---- data check: no duplicates, no loose rows ----
    guarded("The data check", lambda: attention.extend(data_check()), attention)

    # ---- everything in one Excel file: 8- data/instagram_data.xlsx ----
    analysis_step("Excel", config.EXPORT_SCRIPT, env, attention)

    # ---- the run checks its own results ----
    guarded("The run audit", lambda: attention.extend(audit_run(started_at)), attention)

    marks.append(("end", datetime.now(timezone.utc)))

    write_to_summary_log(unattended.runtime_line(marks))

    if attention[reported:]:
        write_to_summary_log("Needs attention after the analysis:\n" + "\n".join(f"  • {a}" for a in attention[reported:]))

    return needs_human, attention, collection_complete


def remove_exact_repeats():
    """Keep one of any records identical in everything but their ID; the run summary lists what went."""

    store = Store()

    removed = integrity.remove_exact_repeats(store.db)

    store.close()

    if removed:
        text = "Exact repeats removed: " + ", ".join(f"{count} in {table}" for table, count in removed.items())
        print(text, flush=True)
        write_to_summary_log(text)


def audit_run(started_at):
    """The run checks its own results (pipeline/audit.py). Returns what needs attention."""

    store = Store()

    found, figures = audit.check(store.db, started_at)

    store.close()

    print("\n" + figures, flush=True)

    write_to_summary_log(figures)

    return found


def audit_latest_run():
    """--audit: the same checks on the latest run, any time."""

    store = Store()

    latest = store.db.execute("SELECT MAX(run_id) FROM text_en").fetchone()[0]

    if latest is None:
        print("Nothing has been collected yet.")
        return 0

    found, figures = audit.check(store.db, latest)

    found += integrity.problems(store.db)

    store.close()

    print(figures)

    for problem in found:
        print(f"  • {problem}")

    return 1 if found else 0


def data_check():
    """Confirm the database holds no duplicates and no loose rows (9- docs/5- DEDUPLICATION.md)."""

    store = Store()

    found = integrity.problems(store.db)

    repeated = integrity.repeated_content(store.db)

    store.close()

    text = ("✅ Data check: no duplicates, no loose rows." if not found
            else "⚠️  Data check found problems:\n" + "\n".join(f"  • {p}" for p in found))

    print("\n" + text + "\n" + repeated, flush=True)

    write_to_summary_log(text + "\n" + repeated)

    return [f"Data check: {p}" for p in found]


if __name__ == "__main__":
    main()

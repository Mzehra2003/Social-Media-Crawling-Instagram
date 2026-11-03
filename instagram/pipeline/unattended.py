# =========================================================
# UNATTENDED — what lets the crawler run on a schedule with nobody watching
# =========================================================
# Used by 3- main.py:
#   run_lock()         only one run at a time (a scheduled run never overlaps one still going)
#   alert(lines)       a message to the team when a run needs attention (optional webhook)
#   backup_database()  a copy of the database after every run, newest BACKUPS_KEPT kept
#   delete_old_files() logs and failure screenshots older than LOGS_KEPT_DAYS deleted
# Every step here is best-effort: a problem is reported, never allowed to stop a run.
#
#   install_schedule() the daily run on this machine, with the operating system's own
#   remove_schedule()  scheduler (Windows Task Scheduler, or cron on Linux / Mac)
# =========================================================
import glob
import importlib.util
import os
import platform
import sqlite3
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import datetime

import requests

import config


@contextmanager
def run_lock():
    """
    Only one run at a time. The lock is a file in 8- data/ that exists while a run is in
    progress; a second run that finds it stops straight away. A lock older than RUN_LOCK_HOURS
    was left by a run that died (power cut, crash), and is taken over.
    """

    path = config.RUN_LOCK_FILE

    try:
        handle = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)   # atomic: only one run can create it
    except FileExistsError:
        hours = (time.time() - os.path.getmtime(path)) / 3600
        if hours < config.RUN_LOCK_HOURS:
            print(f"ℹ️  Another run is still in progress (started {hours:.1f} h ago) — this one stops.", flush=True)
            sys.exit(0)
        os.remove(path)
        handle = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)

    os.write(handle, f"run started {datetime.now():%Y-%m-%d %H:%M}, process {os.getpid()}\n".encode())

    os.close(handle)

    try:
        yield
    finally:
        if os.path.exists(path):
            os.remove(path)


def alert(lines):
    """Send what needs attention to the team's channel (ALERT_WEBHOOK_URL in .env, e.g. a Teams
    or Slack incoming webhook). Nothing is sent when nothing needs attention, or no URL is set."""

    if not lines or not config.ALERT_WEBHOOK_URL:
        return

    text = (f"Instagram crawler — run of {datetime.now(config.UAE):%Y-%m-%d %H:%M} UAE needs attention:\n"
            + "\n".join(f"• {line}" for line in lines))

    try:
        requests.post(config.ALERT_WEBHOOK_URL, json={"text": text}, timeout=30).raise_for_status()
    except requests.RequestException as e:
        print(f"⚠️  Alert could not be sent ({e}) — the problems are in the run summary.", flush=True)


def backup_database():
    """A consistent copy of the database (SQLite's own backup, safe while open), newest BACKUPS_KEPT kept."""

    try:
        os.makedirs(config.BACKUP_DIR, exist_ok=True)

        path = os.path.join(config.BACKUP_DIR, f"intel_{datetime.now():%Y_%m_%d_%H%M}.db")

        source, copy = sqlite3.connect(config.DB_PATH), sqlite3.connect(path)
        source.backup(copy)
        copy.close()
        source.close()

        for old in sorted(glob.glob(os.path.join(config.BACKUP_DIR, "intel_*.db")))[:-config.BACKUPS_KEPT]:
            os.remove(old)

    except (OSError, sqlite3.Error) as e:
        print(f"⚠️  Database backup failed ({e}).", flush=True)


def delete_old_files():
    """Logs and failure screenshots older than LOGS_KEPT_DAYS. The data itself is never touched."""

    cutoff = time.time() - config.LOGS_KEPT_DAYS * 86400

    for path in glob.glob(os.path.join(config.LOG_DIR, "*")):
        try:
            if os.path.isfile(path) and os.path.getmtime(path) < cutoff:
                os.remove(path)
        except OSError:
            pass   # a file in use is left for next time


# =========================================================
# THE DAILY RUN (3- main.py --schedule / --unschedule)
# =========================================================
TASK_NAME = "Instagram crawler"

CRON_TAG = "# instagram-crawler"


def setup_problems():
    """What this machine still needs before a scheduled run can work: (must fix, worth knowing)."""

    must_fix = [f"Python package '{package}' is missing: pip install -r instagram/requirements.txt"
                for package in ("playwright", "easyocr", "faster_whisper", "anthropic")
                if importlib.util.find_spec(package) is None]

    if not os.path.isdir(config.BROWSER_PROFILE_DIR) or not os.listdir(config.BROWSER_PROFILE_DIR):
        must_fix.append("No saved Instagram login: run save_session.py once (5- module 2- Browser/2- SETUP.md)")

    worth_knowing = []

    if not config.ANTHROPIC_API_KEY:
        worth_knowing.append("No ANTHROPIC_API_KEY in instagram/.env: text is saved, translations wait for a key")

    if not (config.IG_ACCESS_TOKEN and config.IG_BUSINESS_ID):
        worth_knowing.append("No Meta token in instagram/.env: the browser collects everything")

    if not config.ALERT_WEBHOOK_URL:
        worth_knowing.append("No ALERT_WEBHOOK_URL in instagram/.env: problems appear only in the run summary log")

    return must_fix, worth_knowing


def local_run_time():
    """RUN_TIME_UAE in this machine's own time zone: (hour, minute)."""

    hour, minute = map(int, config.RUN_TIME_UAE.split(":"))

    local = datetime.now(config.UAE).replace(hour=hour, minute=minute).astimezone()

    return local.hour, local.minute


def windows_task_script(python, main_script, working_dir, hour, minute):
    """PowerShell that registers the daily task. A run missed because the machine was off starts
    as soon as it is back on; the machine wakes for it; a run in progress is never started twice."""

    quote = lambda text: "'" + text.replace("'", "''") + "'"   # noqa: E731

    return (
        f"$action = New-ScheduledTaskAction -Execute {quote(python)} "
        f"-Argument {quote(chr(34) + main_script + chr(34))} -WorkingDirectory {quote(working_dir)}; "
        f"$trigger = New-ScheduledTaskTrigger -Daily -At {hour:02d}:{minute:02d}; "
        "$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun -AllowStartIfOnBatteries "
        "-DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew "
        f"-ExecutionTimeLimit (New-TimeSpan -Hours {config.RUN_LOCK_HOURS}); "
        f"Register-ScheduledTask -TaskName {quote(TASK_NAME)} -Action $action -Trigger $trigger "
        "-Settings $settings -Force | Out-Null"
    )


def cron_line(python, main_script, working_dir, hour, minute):
    log_file = os.path.join(config.LOG_DIR, "scheduled_runs.log")

    return (f'{minute} {hour} * * * cd "{working_dir}" && "{python}" "{main_script}" '
            f'>> "{log_file}" 2>&1 {CRON_TAG}')


def crontab_with(existing, line=None):
    """The crontab text with our line replaced (or removed, if line is None). Other lines are untouched."""

    kept = [row for row in existing.splitlines() if CRON_TAG not in row]

    return "\n".join(kept + ([line] if line else [])) + "\n"


def _write_crontab(line):
    current = subprocess.run(["crontab", "-l"], capture_output=True, text=True)

    subprocess.run(["crontab", "-"], input=crontab_with(current.stdout if current.returncode == 0 else "", line),
                   text=True, check=True)


def install_schedule():
    """Register the daily run on this machine. Returns an exit code."""

    must_fix, worth_knowing = setup_problems()

    for problem in worth_knowing:
        print(f"ℹ️  {problem}")

    if must_fix:
        print("❌ Not scheduled yet. This machine still needs:")
        for problem in must_fix:
            print(f"   • {problem}")
        return 1

    hour, minute = local_run_time()

    main_script = os.path.join(config.BASE_DIR, "3- main.py")

    working_dir = os.path.dirname(config.BASE_DIR)

    try:
        if platform.system() == "Windows":
            subprocess.run(["powershell", "-NoProfile", "-Command",
                            windows_task_script(sys.executable, main_script, working_dir, hour, minute)], check=True)
        else:
            _write_crontab(cron_line(sys.executable, main_script, working_dir, hour, minute))
    except (OSError, subprocess.CalledProcessError) as e:
        print(f"❌ Could not register the daily run: {e}")
        return 1

    print(f"✅ Daily run registered: every day at {hour:02d}:{minute:02d} on this machine's clock "
          f"({config.RUN_TIME_UAE} UAE). The machine must be on, with its user logged in.")

    return 0


def remove_schedule():
    """Remove the daily run from this machine. Returns an exit code."""

    if platform.system() == "Windows":
        done = subprocess.run(["powershell", "-NoProfile", "-Command",
                               f"Unregister-ScheduledTask -TaskName '{TASK_NAME}' -Confirm:$false"]).returncode == 0
    else:
        _write_crontab(None)
        done = True

    print("✅ Daily run removed." if done else "ℹ️  There was no daily run registered.")

    return 0

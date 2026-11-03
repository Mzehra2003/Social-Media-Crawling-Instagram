# =========================================================
# UNATTENDED — what lets the crawler run on a schedule with nobody watching
# =========================================================
# Used by 3- main.py:
#   run_lock()         only one run at a time (a scheduled run never overlaps one still going)
#   alert(lines)       a message to the team when a run needs attention (optional webhook)
#   backup_database()  a copy of the database after every run, newest BACKUPS_KEPT kept
#   delete_old_files() logs and failure screenshots older than LOGS_KEPT_DAYS deleted
# Every step here is best-effort: a problem is reported, never allowed to stop a run.
# =========================================================
import glob
import os
import sqlite3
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

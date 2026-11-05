# =========================================================
# UNATTENDED — what lets the crawler run on a schedule with nobody watching
# =========================================================
# Used by 3- main.py:
#   run_lock()         only one run at a time (a scheduled run never overlaps one still going)
#   keep_awake()       the machine doesn't go to sleep during a run
#   run_if_due()       the daily run happens once a day, however often it is started
#   alert(lines)       a message to the team when a run needs attention (optional webhook)
#   backup_database()  a copy of the database after every run, newest BACKUPS_KEPT kept
#   delete_old_files() logs and failure screenshots older than LOGS_KEPT_DAYS deleted
#   runtime_line()     how long the run and each of its stages took
#   before_the_run()   a browser left by a dead run closed; low disk space and an expiring token reported
# Every step here is best-effort: a problem is reported, never allowed to stop a run.
#
#   install_schedule() the daily run on this machine, with the operating system's own
#   remove_schedule()  scheduler (Windows Task Scheduler, or cron on Linux / Mac)
# =========================================================
import ctypes
import glob
import importlib.util
import json
import os
import platform
import shutil
import sqlite3
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import requests

import config


@contextmanager
def run_lock():
    """
    Only one run at a time. The run holds an operating-system lock on a file in 8- data/; a second
    run that can't get it stops straight away. If the run dies (a restart, a power cut, a crash),
    the system releases the lock by itself, so the next attempt isn't blocked.
    """

    handle = open(config.RUN_LOCK_FILE, "a+")

    try:
        _lock(handle)
    except OSError:
        handle.close()
        print("ℹ️  Another run is still in progress — this one stops.", flush=True)
        sys.exit(0)

    try:
        yield
    finally:
        handle.close()   # also releases the lock
        try:
            os.remove(config.RUN_LOCK_FILE)
        except OSError:
            pass         # another run has just taken it


def _lock(handle):

    if os.name == "nt":
        import msvcrt
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)


@contextmanager
def keep_awake():
    """A laptop going to sleep halfway would pause the run: Windows and Mac are told to stay awake
    until it ends. The screen can still turn off."""

    caffeinate = None

    if os.name == "nt":
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)   # continuous + system required
    elif platform.system() == "Darwin":
        caffeinate = subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])

    try:
        yield
    finally:
        if os.name == "nt":
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)
        elif caffeinate:
            caffeinate.terminate()


# =========================================================
# IS A RUN DUE? (3- main.py --if-due)
# =========================================================
# The operating system starts --if-due every hour. Each run is "the daily run for" the latest
# RUN_TIME_UAE that has passed. It runs unless that one is done, so a day isn't lost to a machine
# that was off, a restart in the middle of a run, or a crash: the next hour simply tries again.
def latest_run_time(now):
    """The latest daily run time that has passed (UTC-aware datetime in UAE time)."""

    hour, minute = map(int, config.RUN_TIME_UAE.split(":"))

    today = now.astimezone(config.UAE).replace(hour=hour, minute=minute, second=0, microsecond=0)

    return today if today <= now else today - timedelta(days=1)


def read_state():
    try:
        with open(config.RUN_STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def write_state(state):
    """Replaces the file in one step, so a crash can't leave half of it."""

    temporary = config.RUN_STATE_FILE + ".tmp"

    with open(temporary, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=1)

    os.replace(temporary, config.RUN_STATE_FILE)


def run_decision(state, now):
    """"run" / "done" (today's is finished) / "gave up" (RUN_ATTEMPTS_PER_DAY attempts all crashed)."""

    slot = latest_run_time(now).isoformat()

    if state.get("done_for") == slot:
        return "done"

    if state.get("attempts_for") == slot and state.get("attempts", 0) >= config.RUN_ATTEMPTS_PER_DAY:
        return "gave up"

    return "run"


def attempt_started(now):
    """Record an attempt. Returns what needs attention: the gap, if the last complete run is too long ago."""

    state = read_state()

    slot = latest_run_time(now).isoformat()

    state["attempts"] = state.get("attempts", 0) + 1 if state.get("attempts_for") == slot else 1

    state["attempts_for"] = slot

    write_state(state)

    last = state.get("last_complete_at")

    if last and now - datetime.fromisoformat(last) > timedelta(hours=config.RUN_GAP_ALERT_HOURS):
        return [f"The last complete run was at {datetime.fromisoformat(last).astimezone(config.UAE):%Y-%m-%d %H:%M} UAE: "
                "stories that expired in between are lost; everything else is caught up"]

    return []


def attempt_finished(now, started):
    """Today's run is done (or stopped because a person must act: repeating it wouldn't help)."""

    state = read_state()

    state["done_for"] = latest_run_time(started).isoformat()

    state["last_complete_at"] = now.isoformat()

    write_state(state)


def heartbeat():
    """Tell an outside monitor the run finished (HEARTBEAT_URL in .env). If this machine is off, it can't
    say so itself; a service such as healthchecks.io alerts the team when the call doesn't arrive."""

    if not config.HEARTBEAT_URL:
        return

    try:
        requests.get(config.HEARTBEAT_URL, timeout=30)
    except requests.RequestException as e:
        print(f"⚠️  Heartbeat could not be sent ({e}).", flush=True)


def run_if_due(now, run):
    """--if-due: start the run if it's due. A run that keeps crashing is reported once, not repeated."""

    state = read_state()

    decision = run_decision(state, now)

    if decision == "run":
        return run()

    if decision == "gave up" and state.get("reported_for") != state["attempts_for"]:
        alert([f"The daily run crashed {config.RUN_ATTEMPTS_PER_DAY} times today and won't be tried again until "
               "tomorrow: see 8- data/logs/"])
        state["reported_for"] = state["attempts_for"]
        write_state(state)

    return 0


def status():
    """--status: is the daily run registered, and when was the last complete run."""

    state = read_state()

    last = state.get("last_complete_at")

    now = datetime.now(timezone.utc)

    print(f"Last complete run: {datetime.fromisoformat(last).astimezone(config.UAE):%Y-%m-%d %H:%M} UAE" if last
          else "Last complete run: none yet")

    print(f"Today's run ({latest_run_time(now):%Y-%m-%d %H:%M} UAE): {run_decision(state, now)}"
          f" — attempts: {state.get('attempts', 0) if state.get('attempts_for') == latest_run_time(now).isoformat() else 0}"
          f" of {config.RUN_ATTEMPTS_PER_DAY}")

    if platform.system() == "Windows":
        names = ", ".join(f"'{n}'" for n in (TASK_NAME, RETRY_TASK_NAME))
        registered = subprocess.run(["powershell", "-NoProfile", "-Command",
                                     f"Get-ScheduledTask -TaskName {names} | ForEach-Object {{ $_.TaskName + ': ' + $_.State }}"],
                                    capture_output=True, text=True).stdout.strip()
    else:
        current = subprocess.run(["crontab", "-l"], capture_output=True, text=True).stdout
        registered = "\n".join(row for row in current.splitlines() if CRON_TAG in row)

    print(registered or "❌ The daily run is NOT registered on this machine: run 3- main.py --schedule")

    return 0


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


def runtime_line(marks):
    """marks: [(stage name, when it started), …, ("end", when the run ended)]. One line for the run summary."""

    def minutes(start, end):
        return f"{round((end - start).total_seconds() / 60)} min"

    stages = ", ".join(f"{name} {minutes(start, end)}" for (name, start), (_, end) in zip(marks, marks[1:]))

    return f"Runtime: {minutes(marks[0][1], marks[-1][1])} in total ({stages})."


def close_leftover_browser():
    """A run that died can leave its browser open, and the next run then can't open the same profile.
    Only called holding the run lock, so no other run can be using it."""

    profile = config.BROWSER_PROFILE_DIR

    if os.name == "nt":
        subprocess.run(["powershell", "-NoProfile", "-Command",
                        "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*" + profile.replace("'", "''")
                        + "*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"],
                       capture_output=True)
    else:
        subprocess.run(["pkill", "-f", profile], capture_output=True)


def token_days_left(session=requests):
    """Days until Meta's token or its data access expires, or None if it doesn't or Meta can't say."""

    if not config.IG_ACCESS_TOKEN:
        return None

    try:
        data = session.get(f"https://graph.facebook.com/{config.GRAPH_API_VERSION}/debug_token", timeout=30,
                           params={"input_token": config.IG_ACCESS_TOKEN, "access_token": config.IG_ACCESS_TOKEN}
                           ).json().get("data") or {}
    except (requests.RequestException, ValueError):
        return None

    ends = [t for t in (data.get("expires_at"), data.get("data_access_expires_at")) if t]

    return (min(ends) - time.time()) / 86400 if ends else None


def before_the_run():
    """What needs attention before anything goes wrong because of it."""

    found = []

    free = shutil.disk_usage(config.DATA_DIR).free / 1e9

    if free < config.DISK_WARNING_GB:
        found.append(f"Only {free:.1f} GB of disk space left")

    days = token_days_left()

    if days is not None and days < config.TOKEN_WARNING_DAYS:
        found.append(f"Meta's token expires in {max(days, 0):.0f} days: renew IG_ACCESS_TOKEN in instagram/.env")

    return found


def text_window(started_at):
    """From when the text tables should read: this run, or the start of a run whose text tables failed."""

    return read_state().get("text_tables_from") or started_at


def text_tables_finished(succeeded, window):
    """If the text tables failed, the next run reads back to the same point, so no day's text is skipped."""

    state = read_state()

    state.pop("text_tables_from", None)

    if not succeeded:
        state["text_tables_from"] = window

    write_state(state)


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

RETRY_TASK_NAME = "Instagram crawler (catch up)"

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

    if not config.HEARTBEAT_URL:
        worth_knowing.append("No HEARTBEAT_URL in instagram/.env: nobody is told if this machine stays off")

    return must_fix, worth_knowing


def local_run_time():
    """RUN_TIME_UAE in this machine's own time zone: (hour, minute)."""

    hour, minute = map(int, config.RUN_TIME_UAE.split(":"))

    local = datetime.now(config.UAE).replace(hour=hour, minute=minute).astimezone()

    return local.hour, local.minute


def windows_task_script(python, main_script, working_dir, hour, minute):
    """
    PowerShell that registers two tasks, both running --if-due, which does nothing if today's run is
    done. The daily task wakes the machine for the run. The other one tries every hour and at logon
    without waking it, which catches up after a machine that was off or a run that died.
    """

    quote = lambda text: "'" + text.replace("'", "''") + "'"   # noqa: E731

    def settings(wake):
        return ("New-ScheduledTaskSettingsSet -StartWhenAvailable -RunOnlyIfNetworkAvailable "
                + ("-WakeToRun " if wake else "")
                + "-AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew "
                f"-ExecutionTimeLimit (New-TimeSpan -Hours {config.RUN_TIME_LIMIT_HOURS})")

    return (
        f"$action = New-ScheduledTaskAction -Execute {quote(python)} "
        f"-Argument {quote(chr(34) + main_script + chr(34) + ' --if-due')} -WorkingDirectory {quote(working_dir)}; "
        f"$daily = New-ScheduledTaskTrigger -Daily -At {hour:02d}:{minute:02d}; "
        "$hourly = New-ScheduledTaskTrigger -Once -At 00:30 -RepetitionInterval (New-TimeSpan -Hours 1); "
        "$logon = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME; "
        f"Register-ScheduledTask -TaskName {quote(TASK_NAME)} -Action $action -Trigger $daily "
        f"-Settings ({settings(True)}) -Force | Out-Null; "
        f"Register-ScheduledTask -TaskName {quote(RETRY_TASK_NAME)} -Action $action -Trigger $hourly,$logon "
        f"-Settings ({settings(False)}) -Force | Out-Null"
    )


def cron_line(python, main_script, working_dir):
    """Every hour: --if-due does nothing if today's run is done, so a missed run is caught up."""

    log_file = os.path.join(config.LOG_DIR, "scheduled_runs.log")

    return (f'0 * * * * cd "{working_dir}" && "{python}" "{main_script}" --if-due '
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
            _write_crontab(cron_line(sys.executable, main_script, working_dir))
    except (OSError, subprocess.CalledProcessError) as e:
        print(f"❌ Could not register the daily run: {e}")
        return 1

    print(f"✅ Daily run registered: every day at {hour:02d}:{minute:02d} on this machine's clock "
          f"({config.RUN_TIME_UAE} UAE), tried again every hour until it has finished. "
          "The machine must be on, with its user logged in. Check it any time with --status.")

    return 0


def remove_schedule():
    """Remove the daily run from this machine. Returns an exit code."""

    if platform.system() == "Windows":
        done = subprocess.run(["powershell", "-NoProfile", "-Command",
                               f"Unregister-ScheduledTask -TaskName '{TASK_NAME}','{RETRY_TASK_NAME}' -Confirm:$false"]
                              ).returncode == 0
    else:
        _write_crontab(None)
        done = True

    print("✅ Daily run removed." if done else "ℹ️  There was no daily run registered.")

    return 0

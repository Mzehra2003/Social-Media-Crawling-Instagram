# Handover: running the crawler on your own machines

What to know when moving the crawler to a new machine. The step-by-step setup is in the guides linked below. This page covers what those steps can't: what must be decided first, what differs on a new machine, and what a healthy run looks like.

---

## Before you start

| Decide or arrange | Why it matters |
|---|---|
| **Your own accounts and keys:** a Meta setup with a system-user token, a separate Instagram account for the browser, and an Anthropic API key ([roadmap § 1](4-%20PRODUCTION_ROADMAP.md#1-decisions-and-accounts-the-company)) | The repo holds no logins or keys. Each new machine needs its own `instagram/.env` and its own Instagram login. |
| **Legal and data-protection review** ([roadmap 1.4](4-%20PRODUCTION_ROADMAP.md#1-decisions-and-accounts-the-company)) | Browser collection is against Instagram's terms, usernames are personal data, and text and screenshots go to an external LLM. |
| **An Instagram account used for a day or two first** | Brand-new, empty accounts get challenged most ([Module 2 setup](../5-%20module%202-%20Browser/2-%20SETUP.md)). |
| **A machine that is on at the run time** | The schedule needs the machine on, with its user logged in. Stories expire after 24 hours, so a day with the machine off loses that day's stories. |

## Moving to a new machine

- **Only one machine at a time.** The same Instagram account crawling from two machines is likely to be flagged. Once the new machine takes over, run `python "instagram/3- main.py" --unschedule` on the old one.
- **The repo holds no data.** To keep the history, copy the newest file from `8- data/backups/` to the new machine as `8- data/intel.db`, and copy `8- data/media/` and `8- data/raw/`. Without them, the first run starts fresh and goes back 14 days.
- **Don't copy** `instagram/.env`, `5- module 2- Browser/4- login/`, `8- data/run_state.json` or `8- data/run.lock`. They belong to the old machine.
- **Log in once on the new machine** with `save_session.py`. Instagram sees a new device, so expect a verification code.
- **Register the schedule on the machine that runs it.** `--schedule` stores the full paths of Python and the repo, so run it again if either moves, including after a new virtual environment.

## What the machine needs

| Requirement | Detail |
|---|---|
| **Python 3.12** and the exact versions in `requirements.txt` | Then `playwright install chromium`. The tested versions are pinned because newer ones have broken things. |
| **About 600 MB of model downloads** on first use | EasyOCR and Whisper. No graphics card is needed ([analysis setup](../6-%20analysis/2-%20SETUP.md)). |
| **Network access**, which a company firewall or proxy may block | `instagram.com`, its image and video servers (`cdninstagram.com`, `fbcdn.net`), `graph.facebook.com` and `api.anthropic.com`. Model downloads also need `huggingface.co` and `github.com`, once. |
| **Storage** on a backed-up drive | 2.2 GB of media after the first 10 days of collection for 5 banks, plus the database and 14 backups of it. A warning appears under 5 GB free. |
| **A visible browser window**, on a logged-in session | Nobody should click in it during a run. On a server with no screen, `HEADLESS = True` works but Instagram treats it with more suspicion. Test one run first, and test a remote session that has been disconnected. |
| **The Instagram account's language set to English** | Some page text is read in English. |

The run time is set in UAE time (`RUN_TIME_UAE`) and converted to the machine's clock.

## Set these up, or problems stay quiet

| In `instagram/.env` | Without it |
|---|---|
| `ALERT_WEBHOOK_URL` (Teams or Slack) | Problems appear only in `8- data/logs/summary_<date>.log`. |
| `HEARTBEAT_URL` (a monitor such as healthchecks.io) | Nobody is told if the machine stays off, because a machine that is off can't report it. |

## Looking after the accounts

- **Keep the limit of 50 browser visits per run** (`BROWSER_MAX_VISITS_PER_RUN`). A higher limit clears backlogs faster but raises the risk of the account being challenged. A day with failures can make up to 3 attempts.
- **A login check stops the run on purpose.** Run `save_session.py` and log in by hand. The crawler never tries to get past one.
- **Meta may ask the account holder to confirm their identity.** Until someone logs in and completes it, the API refuses access and the browser collects everything, without views.
- **A system-user token doesn't expire.** Any other token is reported 14 days before it expires.

## What a healthy run looks like

| You see | It means |
|---|---|
| About **1.5 hours** per run on a laptop (96 minutes on 2026-11-05) | Normal. `Runtime:` in the summary shows each stage. |
| **Comment visits carrying over**, especially in the first week | Normal. Each run uses its limit of visits, newest posts first, and the rest wait. |
| **Reading stopping at 2 hours** on the first runs | Normal. The rest carries over. |
| `Run audit: … 0 problem(s)` and `✅ Data check` | The run checked its own results. |
| A few text rows `waiting for a translation` | Normal under 1%. Above that, the audit reports it. |
| A dated copy of the Excel file | `instagram_data.xlsx` was open during the run. Close it, and the next run writes the usual file. |
| 0 stories for a bank | Normal if the bank has none up. A failed collection is reported as failed. |
| `Comments not shown by Instagram: N post(s)` | Normal. Instagram counts comments it doesn't show, such as hidden ones. Nothing to do. |

**Anything else that needs action is listed by name** under **Needs attention** in the summary. Every message is explained in the [runbook](1-%20RUNBOOK.md#reading-the-output), and how each kind of failure is handled is in [Features](7-%20FEATURES.md#one-standard-for-every-run).

**If Instagram changes what it sends**, the audit reports a whole kind of data going missing. Stored data is safe and the raw responses are kept, but `ig_browser.py` may need updating. This is the one kind of problem that can need a developer at short notice.

## Changing things

- **Banks, noise rules, keywords and the glossary** are in `1- collection_rules.yaml` and `2- label_rules.yaml`, with no code to change. Run the three test files afterwards.
- **A broken rules file stops every run before it can send an alert.** The error is in `8- data/logs/crash_<date>.log`, so always run the tests after editing one.
- **Don't edit `8- data/intel.db` by hand.** Change a rule and let the next run apply it.

## Check it works, in this order

```
python "instagram/10- initial tests/test_offline.py"                              # each of the three prints ALL TESTS PASSED
python "instagram/10- initial tests/test_graph_api.py"
python "instagram/10- initial tests/test_analysis.py"
python "instagram/4- module 1- Business Discovery/3- code/ig_graph_api.py" --check  # the Meta token works
python "instagram/5- module 2- Browser/3- code/save_session.py"                    # log in once
python "instagram/3- main.py"                                                      # one full run
python "instagram/3- main.py" --audit                                              # 0 problems
python "instagram/3- main.py" --schedule                                           # runs by itself from now on
python "instagram/3- main.py" --status                                             # next day: today's run is done
```

Then open `8- data/instagram_data.xlsx`, and read that day's `8- data/logs/summary_<date>.log`.

## Where to read more

| For | Read |
|---|---|
| Setup, step by step | [Quick start](../0-%20README.md#quick-start-setup-order), [Module 1](../4-%20module%201-%20Business%20Discovery/2-%20SETUP.md), [Module 2](../5-%20module%202-%20Browser/2-%20SETUP.md), [analysis](../6-%20analysis/2-%20SETUP.md) |
| Day-to-day running and every message | [Runbook](1-%20RUNBOOK.md) |
| What each feature does, and why | [Features](7-%20FEATURES.md) |
| What it can't do | [Known limitations](2-%20KNOWN_LIMITATIONS.md) |
| What production still needs | [Production roadmap](4-%20PRODUCTION_ROADMAP.md) |

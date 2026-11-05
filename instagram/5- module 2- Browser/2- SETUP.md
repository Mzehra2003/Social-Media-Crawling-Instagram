# Setting up Module 2 — Browser collector

How to set up the logged-in browser that collects **stories**, **videos the API withholds**, and any bank the API misses.

**Time:** about 15 minutes, once per machine.

---

## Step 1 — A dedicated Instagram account
- Use an account **only** for the crawler: never a personal or company brand account.
- Keep it **out of anyone's Meta Accounts Center** and don't link it to Facebook.
- Keep its language set to **English**: some page text is read in English.
- Production: a different account from Module 1's. See [KNOWN_LIMITATIONS.md § 8](../9-%20docs/2-%20KNOWN_LIMITATIONS.md#8-prototype-setup).
- Before the first crawl, use it normally for a day or two (profile picture, bio, follow a few pages). Brand-new empty accounts get challenged most.

## Step 2 — Install
Install the Python packages and Chromium: [instagram/0- README.md → Quick start, step 1](../0-%20README.md#quick-start-setup-order).

## Step 3 — Log in once
```
python "instagram/5- module 2- Browser/3- code/save_session.py"
```
1. A Chrome window opens on Instagram. Log in with the dedicated account.
2. Complete any verification (code, captcha). Tick **"Save login info"** if offered.
3. Wait for `✅ Logged in`.

The login is stored in a **permanent browser profile**: `instagram/5- module 2- Browser/4- login/ig_profile/` (plus a cookie backup, `ig_session.json`). Instagram then sees the same browser each day and doesn't keep asking for codes.

- **Run this once per machine.** Not before every crawl.
- Closing the editor or restarting the computer does **not** log it out.
- Run it again **only** when the crawler stops with `🛑 STOPPED — Instagram needs a human` or `No saved login`.
- The `4- login/` folder works like a password. Git ignores them; never share them.

## Step 4 — Test on one bank
```
python "instagram/5- module 2- Browser/3- code/ig_browser.py" --profile adcb
python "instagram/5- module 2- Browser/3- code/ig_browser.py" --stories adcb
```
A Chrome window opens. **Don't click inside it while it runs.** Expected: `adcb/profile: N items`, then `adcb/stories: N items` or `no active stories`.

## Step 5 — Normal use
You don't normally run Module 2 on its own. `python "instagram/3- main.py"` runs Module 1 and Module 2 together. See [RUNBOOK.md](../9-%20docs/1-%20RUNBOOK.md).

---

## Files, in the order they're used
| # | File | When |
|---|---|---|
| 1 | `instagram/1- collection_rules.yaml` | Which accounts to visit |
| 2 | `instagram/config.py` | Browser settings. Each value is explained next to it, under *Collection rules* and *Module 2 — Browser settings*. |
| 3 | `5- module 2- Browser/3- code/save_session.py` | Once per machine: login |
| 4 | `5- module 2- Browser/3- code/ig_browser.py` | Each run (called by `3- main.py`) |
| 5 | `pipeline/store.py`, `pipeline/media.py` | Used by `ig_browser.py`: saves posts and downloads media |

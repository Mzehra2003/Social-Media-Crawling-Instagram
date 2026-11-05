# Module 1 — Business Discovery (official API)

**Role: main source for posts and their numbers.** Uses Meta's official Instagram Graph API to fetch banks' posts, reels and carousels, with **likes, comment counts and views**. No browser, no scraping. Runs **together with Module 2** (`../3- main.py` starts both at once).

**Status:** ✅ working, tested live on 5 UAE banks (2026-10-27).

> 👉 **How to set it up: [2- SETUP.md](2-%20SETUP.md)** (in this folder). It covers the Meta app, permissions, token, and connecting it to the crawler.

---

## What it is
**Business Discovery** is a feature of Meta's **Instagram Graph API**. One Instagram **Business** account (ours) can look up the public posts of **other** Business/Creator accounts (the banks) by username.

- **Official:** allowed by Meta's terms. Meta can still ask the account holder to confirm their identity ([limitations § 3](../9-%20docs/2-%20KNOWN_LIMITATIONS.md#3-browser-risks)).
- **Stable:** unaffected when Instagram redesigns its website.
- **Efficient:** one request returns up to 25 posts. A run for 5 banks takes about 9 requests.

```mermaid
flowchart LR
    A[Our Instagram<br/>Business account + token] -->|"business_discovery.username(adcb)"| M[Meta Graph API]
    M -->|recent posts + numbers| C[3- code/ig_graph_api.py]
    C --> DB[(8- data/intel.db)]
    C --> F[8- data/media/]
```

## What it collects
| Field | Notes |
|---|---|
| Shortcode (from the permalink) + post ID | Same key the browser uses, so no duplicates |
| Exact posting time | Stored in UTC |
| Caption | English and Arabic |
| Type | image / video / reel / carousel |
| Every image/video file and carousel slide | Downloaded, **except videos Meta withholds** |
| **Likes, comment count** | Every post |
| **Views** | Reels and videos (the browser can't see views) |
| **Engagement history** | Each run re-reads every post from the **last 14 days** and keeps each reading (`engagement` table), so you can see how a post's numbers grow |

## What it can't collect
Stories, **comment text**, **reposts**, video files Meta withholds (licensed music), and age-gated accounts. Module 2 (browser) collects all of these. Why, and how often: [../9- docs/2- KNOWN_LIMITATIONS.md](../9-%20docs/2-%20KNOWN_LIMITATIONS.md).

## How it runs
1. Checks the token (`--check` does only this).
2. For each bank in `1- collection_rules.yaml`: fetches posts 25 at a time, newest first, until it has **covered the last 14 days and reached a post already saved**, so nothing new is ever skipped.
3. Saves each post (API values take priority over browser values), records an engagement reading, and downloads the media.
4. Videos without a file are marked `missing`. The browser fetches them in the same run.

A dropped connection or a temporary error from Meta gets up to 3 tries. If a bank still fails, Meta's rate limit is hit, or the token expires, the affected banks are covered by Module 2 in the same run. What each message means: [../9- docs/1- RUNBOOK.md → Reading the output](../9-%20docs/1-%20RUNBOOK.md#reading-the-output).

## Files and settings
| | |
|---|---|
| `3- code/ig_graph_api.py` | The collector |
| `../3- main.py` | Runs this module and Module 2 together |
| `../10- initial tests/test_graph_api.py` | Offline tests with a fake API |
| `../.env` | `IG_ACCESS_TOKEN`, `IG_BUSINESS_ID` (create it as shown in 2- SETUP.md; never committed) |
| `../config.py` | Settings, each explained next to its value (*Collection rules* and *Module 1* sections) |

## Guides
- **Setup (Meta app, permissions, token):** [2- SETUP.md](2-%20SETUP.md)
- **Running and troubleshooting:** [../9- docs/1- RUNBOOK.md](../9-%20docs/1-%20RUNBOOK.md)
- **Token expiry and renewal:** [2- SETUP.md](2-%20SETUP.md#token-expiry-and-renewal)

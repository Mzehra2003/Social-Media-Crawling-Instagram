# Module 2 — Browser collector

**Role: everything the official API (Module 1) can't give.** An automated, logged-in Chrome browser that runs **together with Module 1** (`../3- main.py` starts both at once) and collects:
- **stories** (never available through the API)
- **comment text**: what customers say, with usernames, and **the bank's own replies**
- **reposts** (only visible in the browser)
- **posts by other users** that tag or talk about a bank
- **video files Meta withholds** (licensed music)
- **any bank the API failed on** (backup)

**Status:** ✅ working, tested live on 5 UAE banks (2026-10-27). Without an API token, it collects everything on its own.

> 👉 **How to set it up: [2- SETUP.md](2-%20SETUP.md)** (in this folder). It covers the bot account, install, and one-time login.

---

## What it is
A **Playwright** script that opens Chrome with a **permanent browser profile** (it stays logged in, like your own Chrome) and visits bank profiles, stories and individual posts.

**It reads the data, not the page.** Instagram's page loads posts, stories and comments as structured data (JSON), some in the background and some built into the page. The collector captures both and parses them. Reading the visible layout would break often, because Instagram scrambles its layout code.

```mermaid
flowchart LR
    B[Chrome + permanent<br/>browser profile] -->|opens profile / stories / post| IG[instagram.com]
    IG -->|background data| P[Parse posts, stories, comments]
    IG -->|data built into page| P
    P --> DB[(8- data/intel.db)]
    P --> F[8- data/media/]
```

## What it collects
| | Fields |
|---|---|
| **Posts, reels, carousels** | Shortcode, exact time, caption, type, every image/video and slide, likes, comment count, **reposts**, collaborators. Each visit also adds an engagement reading. |
| **Stories** | Time posted and expiry, image/video file, and in `extras`: **links** (unwrapped to the real address, campaign tags kept), **@mentions**, **hashtags**, **posts shared to the story** |
| **Posts by others** (`mentions` table) | Posts by other users found through each bank's hashtag search and its **Tagged** tab: who posted, caption, time, likes, comments. **Only posts that pass the noise rules are saved** (below). |
| **Comments** (`comments` table) | Username, text, time, likes, number of replies, **reply-to** (for replies), and whether **the bank itself** wrote it. Collected when a post is **2 days old** and again at **7 days**, up to 100 per post (the bank's own replies are always kept). |

Text written *on* an image or video stays inside the saved file. Reading it is part of the next step (making sense of the data), not collection.

## Noise rules for posts by others
Instagram search is noisy, so each post found is checked against every bank (`pipeline/mention_filter.py`, words in [`1- collection_rules.yaml`](../1-%20collection_rules.yaml)) and saved only for the banks it's really about:

| A post counts for a bank if it… | Example |
|---|---|
| tags the bank (photo tag, co-author, Tagged tab) or @mentions it | "Thank you @adib_bank" |
| names the bank in its text (`words`) | "Emirates NBD customers report disruption to the ENBD X app" |
| uses a name that's also a first name or common word (`common_words`) **with** a banking or UAE word | "ADIB takes over Corniche Street across Abu Dhabi" ✅ · "Happy birthday Adib" ❌ |
| names the bank only in hashtags **with** a banking word | "Zero balance account #adcb #bank" ✅ · "Karama metro #adcb" ❌ |

Posts by the bank's own accounts (`own_accounts`, e.g. its country accounts) never count. A post naming two banks counts for both, and news about one bank found while searching another is credited to the right bank. Fancy Unicode letters (𝐀𝐃𝐈𝐁), invisible characters and names written next to other scripts are handled.

## How a run works (in order)
1. **Login check.** If logged out, it stops with exit code 2 and never tries to get past a login check.
2. **Stories** for every bank (they expire after 24h). It clicks "View story" by itself. "No active stories" is normal.
3. **Profiles** of every bank: covers the last 14 days for **reposts** and, if the API failed, the posts themselves.
4. **Missing videos:** opens each post whose video file is missing and downloads it.
5. **Posts by others** (every 12 hours): searches each bank's hashtags and opens its Tagged tab.
6. **Comments:** opens each post that's due, loads more comments, and opens reply threads.

When both modules finish, `3- main.py` runs a short **after-API pass** (`--after-api`) only if something is left that could only be known once the API finished: withheld videos, or a bank the API just failed on.

Safety: a cap on page visits per run (anything left carries over to the next run) and randomised pauses, both in `config.py`. Only stories, posts and comments belonging to the bank's own posts are kept (the story viewer moves on automatically to other accounts).

## Files
| File | Purpose |
|---|---|
| `3- code/save_session.py` | **Once per machine:** manual login → saved in `4- login/` |
| `3- code/ig_browser.py` | The collector (normally started by `../3- main.py`) |
| `4- login/` | The saved login (`ig_profile/`, `ig_session.json`). **Never committed, never shared.** |
| `../10- initial tests/test_offline.py` | Offline tests: parsing, comments, reposts, merge rules, gaps, stories, posts by others |

Settings are in `../config.py` under *Collection rules* and *Module 2 — Browser settings*.

## Guides
- **Setup (account, install, one-time login):** [2- SETUP.md](2-%20SETUP.md)
- **Running, output messages, troubleshooting:** [../9- docs/1- RUNBOOK.md](../9-%20docs/1-%20RUNBOOK.md)
- **Limits and risks** (terms of service, stories visibility, personal data, account sharing): [../9- docs/2- KNOWN_LIMITATIONS.md](../9-%20docs/2-%20KNOWN_LIMITATIONS.md)

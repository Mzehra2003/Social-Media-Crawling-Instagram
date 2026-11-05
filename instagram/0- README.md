# Instagram Crawler

Collects what competitor banks publish on Instagram, and how people respond, into one database:
- **content:** posts, reels, carousels and stories, with their images and videos
- **engagement:** likes, comment counts, views and reposts, tracked over time
- **customer responses:** comment text with usernames, and the banks' own replies
- **posts by others:** what other users post about each bank, noise filtered out

The analysis then makes it usable: text read from images, videos broken into scenes and speech, **every piece of text in English and Arabic**, and the offers, products and campaigns in each post, summed up in a report per bank.

**Status:** ✅ working prototype, tested live on 5 UAE banks. Everything runs from one command and is quality-checked every run. All of it runs locally except translation, video scene descriptions and the relevance check (Claude Haiku, through Anthropic's API).

---

## How it works: two collectors running together, then analysis

```mermaid
flowchart LR
    M1["Module 1 — Business Discovery<br/>(Meta's official API)"] -->|posts, likes, comment counts, views| DB[(8- data/intel.db)]
    M2["Module 2 — Browser<br/>(logged-in Chrome)"] -->|stories, comment text, reposts,<br/>posts by others,<br/>withheld videos, API backup| DB
    M1 --> MEDIA[8- data/media/]
    M2 --> MEDIA
    DB --> A["6- analysis/<br/>text in images · video scenes + speech ·<br/>English + Arabic text · intel · comment insights"]
    MEDIA --> A
    A --> R["reports per bank<br/>+ overview"]
    A --> X["7- export.py → Excel"]
```

| | Module 1 — Business Discovery | Module 2 — Browser |
|---|---|---|
| How | Meta's official Instagram Graph API | Automated, logged-in Chrome (Playwright) |
| Collects | Posts, likes, comment counts, **views** | **Stories, comment text + bank replies, reposts, posts by others**, videos Meta withholds, and any bank the API failed on |
| Details | [module README](4-%20module%201-%20Business%20Discovery/1-%20README.md) | [module README](5-%20module%202-%20Browser/1-%20README.md) |

Rule: **use the API wherever it can, and the browser only for what the API can't give.** `3- main.py` starts both at the same time.

**Everything is stored exactly once.** Each post is keyed by its Instagram **shortcode**, and every table has a key the database itself enforces. When both modules see the same post, **API values win** and the browser **only fills empty fields**, except reposts, which only the browser can see. Every run ends with a data check confirming there are no duplicates. How it works: **[9- docs/5- DEDUPLICATION.md](9-%20docs/5-%20DEDUPLICATION.md)**.
Why two collectors? See **[9- docs/2- KNOWN_LIMITATIONS.md](9-%20docs/2-%20KNOWN_LIMITATIONS.md)**. How the analysis works: **[6- analysis/1- README.md](6-%20analysis/1-%20README.md)**.

---

## Quick start (setup order)

| # | Step | Guide |
|---|---|---|
| 1 | Install: `pip install -r instagram/requirements.txt` then `playwright install chromium` | — |
| 2 | Check the banks in `1- collection_rules.yaml` | [below](#the-two-rule-files) |
| 3 | Set up Module 1 (Meta app + token) → fill `instagram/.env` | **[4- module 1- Business Discovery/2- SETUP.md](4-%20module%201-%20Business%20Discovery/2-%20SETUP.md)** |
| 4 | Set up Module 2 (dedicated account + one-time login) | **[5- module 2- Browser/2- SETUP.md](5-%20module%202-%20Browser/2-%20SETUP.md)** |
| 5 | For analysis: one-time model download + Anthropic API key (translation). Keys go in `instagram/.env`: copy `.env.example`. | **[6- analysis/2- SETUP.md](6-%20analysis/2-%20SETUP.md)** |
| 6 | Run everything once, then check its results: `python "instagram/3- main.py"`, then `--audit` | **[9- docs/1- RUNBOOK.md](9-%20docs/1-%20RUNBOOK.md)** |
| 7 | **Make it run by itself every day:** `python "instagram/3- main.py" --schedule` (it checks the machine is ready first) | **[9- docs/1- RUNBOOK.md](9-%20docs/1-%20RUNBOOK.md#the-daily-run)** |
| 8 | Open the data: `8- data/instagram_data.xlsx`, rewritten at the end of every run | **[9- docs/1- RUNBOOK.md](9-%20docs/1-%20RUNBOOK.md)** |

Commands are run from the **repo root**. Module 1 is optional: without a token, `3- main.py` skips it and the browser collects everything except views. **Setting it up on a new machine? Read [9- docs/8- HANDOVER.md](9-%20docs/8-%20HANDOVER.md) first.**

---

## Folder map

Everything is numbered in the order you need it: read, edit, run, then look at the results.

```
instagram/
├── 0- README.md                        ← START HERE (you are here)
├── 1- collection_rules.yaml            ← EDIT: banks to track + noise rules (read while collecting)
├── 2- label_rules.yaml                 ← EDIT: keywords for labels + translation glossary (read by the analysis)
├── 3- main.py                          ← RUN THIS: collect (Modules 1 + 2 together), then analysis
│
├── 4- module 1- Business Discovery/    ← collector 1: Meta's official API
│   ├── 1- README.md                    ← what it is, what it fetches
│   ├── 2- SETUP.md                     ← how to set it up: Meta app, permissions, token
│   └── 3- code/ig_graph_api.py         ← the collector (run by 3- main.py)
│
├── 5- module 2- Browser/               ← collector 2: logged-in Chrome
│   ├── 1- README.md                    ← what it is, what it fetches, the noise rules
│   ├── 2- SETUP.md                     ← how to set it up: dedicated account, one-time login
│   ├── 3- code/
│   │   ├── ig_browser.py               ← the collector (run by 3- main.py)
│   │   └── save_session.py             ← one-time manual login
│   └── 4- login/                       ← the saved Instagram login (NOT committed)
│
├── 6- analysis/                        ← after collection: making sense of the data
│   ├── 1- README.md                    ← what it does, step by step
│   ├── 2- SETUP.md                     ← one-time model download + Anthropic API key
│   ├── 3- code/
│   │   ├── 1- read_media.py            ← images: text · videos: scenes (screenshots) + speech → media_text
│   │   ├── 2- text_tables.py           ← every piece of text in English + Arabic → text_en, text_ar
│   │   ├── 3- extract_intel.py         ← intel, comment insights, posts by others → intel, *_insights
│   │   └── 4- bank_reports.py          ← one report per bank + cross-bank overview → 8- data/reports/
│   └── 4- check_examples.yaml          ← hand-checked examples the rules are tested against
│
├── 7- export.py                        ← RUN: export collected data to Excel
├── 8- data/                            ← results, created on first run (NOT committed)
│   ├── intel.db                        ← the database (tables below)
│   ├── reports/<date>/                 ← overview.md + one report per bank
│   ├── backups/                        ← a copy of the database after every run (newest 14)
│   ├── instagram_data.xlsx             ← OPEN THIS: all the data in one Excel file, updated every run
│   ├── reviews/                        ← translation review sheets (for an Arabic speaker)
│   ├── media/<bank>/<shortcode>/       ← downloaded images and videos (+ scenes/: video screenshots)
│   ├── raw/                            ← exactly what Instagram sent (browser), compressed
│   └── logs/                           ← run logs, run summaries, crash logs + screenshots of failures
│
├── 9- docs/                            ← background guides
│   ├── 1- RUNBOOK.md                   ← daily running, outputs, troubleshooting
│   ├── 2- KNOWN_LIMITATIONS.md         ← what each collector can/can't get + analysis limits
│   ├── 3- PROJECT_HISTORY.md           ← what was built, when, and why (decisions)
│   ├── 4- PRODUCTION_ROADMAP.md        ← what's needed for production, in order
│   ├── 5- DEDUPLICATION.md             ← how everything is stored exactly once, and checked every run
│   ├── 6- ORIGINAL_DESIGN_PLAN.md      ← the original plan (historical)
│   ├── 7- FEATURES.md                  ← what each feature does, why, its purpose, how it's proven
│   └── 8- HANDOVER.md                  ← what to know when moving it to your own machines
│
├── 10- initial tests/                  ← automatic checks; run after changing code or rules
│   ├── test_offline.py                 ← browser code and database
│   ├── test_graph_api.py               ← Module 1 code (fake API, no token needed)
│   └── test_analysis.py                ← analysis code + all hand-checked examples
│
├── config.py                           ← settings and every folder path (no need to open)
├── pipeline/                           ← code shared by all scripts (no need to open)
│   ├── store.py                        ← saves everything into the database, each record once
│   ├── integrity.py                    ← data check after every run: no duplicates, no loose rows
│   ├── audit.py                        ← the run checks its own results (also 3- main.py --audit)
│   ├── privacy.py                      ← masks personal numbers before text is stored or sent to the LLM
│   ├── unattended.py                   ← the daily run: registering it, retrying until done, one run at a time, backups, alerts
│   ├── media.py                        ← downloads images and videos
│   ├── mention_filter.py               ← noise rules for posts and comments by others (used while collecting)
│   ├── textnorm.py                     ← one text normalisation for all matching (Arabic, fancy letters)
│   └── logs.py                         ← one logging setup for every script
└── requirements.txt                    ← Python packages to install
```

In VS Code, files and folders are listed together in this order (set in `.vscode/settings.json`).

---

## The two rule files
Everything a colleague would change is in two files. No code changes needed; each file explains itself at the top.

| File | Read | What's in it |
|---|---|---|
| **`1- collection_rules.yaml`** | **While collecting**: decides what enters the database | **Banks** to track (accounts, names, hashtags, own country accounts) and **noise rules** for posts by others |
| **`2- label_rules.yaml`** | **After collecting** (analysis): applies to all posts, past ones too | **Keywords** for campaign type, products, segments, offers, calls to action, customer questions; the **glossary** of banking terms for translation |

Adding a bank = adding an entry to `1- collection_rules.yaml`. Verify handles against the bank's own website, because banks attract impersonator accounts. After editing either file, run the tests in `10- initial tests/`.

---

## The database
Everything is stored in one SQLite file, `8- data/intel.db`.

| Table | One row per | Key columns |
|---|---|---|
| `posts` | post, reel, carousel or story | `shortcode` (stories: `story_<id>`), `bank_id`, `kind`, `posted_at_utc`, `expires_at_utc`, `caption`, latest `likes` / `comments` (count) / `views` / `reposts`, `extras` (JSON: links, mentions, hashtags, shared posts, collaborators, people tagged, place, music, video length, size, picture descriptions), `sources` (`api`, `browser` or both) |
| `media` | image or video (each carousel slide) | `shortcode`, `position`, `type`, `local_path` (relative to `8- data/`), `missing` (1 = video with no file yet), `picture_hash` (fingerprint, recognises reposts) |
| `engagement` | reading of a post's numbers, per collector, per run (last 14 days) | `shortcode`, `run_id`, `collected_at_utc`, `source`, `likes`, `comments`, `views`, `reposts` |
| `comments` | comment or reply | `comment_id`, `shortcode`, `parent_id` (replies), `username`, `text`, `created_at_utc`, `likes`, `is_bank` (1 = written by the bank) |
| `intel` | post or story (analysis) | `campaign_type`, `products`, `offers`, `amounts`, `cta`, `links`, `segments`, `partners`, `valid_until`, `key_message`, `summary`, `evidence` (why), `repost_of` (the earlier post it repeats) |
| `comment_insights` | post with collected comments (analysis) | `topics` (products customers bring up), `questions`, `bank_replies`, `questions_answered`, `examples` |
| `media_text` | image or video read by the analysis | `shortcode`, `position`, `text` (lines read with confidence), `lines_json` (every line read, with confidence), `scenes_json` (videos: each scene's time, screenshot, text, description), `speech`, `speech_language`, `status` (ok / failed / unreadable) + `notes`, `frames_read` |
| `text_en` / `text_ar` | piece of text per run (caption, image text, video scene, video speech, comment, post by others, comment on a post by others), in English / in Arabic | `run_id`, `post_id`, `bank_id`, `source`, `item_ref`, `author`, `is_bank`, `text_eng` / `text_ar`, `masked_items`, `original_language`, `text_origin` (original / bank's own version / translated), `translation_model`, `posted_at_utc`, `collected_at_utc`, `metadata` (JSON snapshot: link, likes, comments, views, reposts, the post's stored image/video files…), `source_hash`. Readable in Excel: sheets **Text (English)** / **Text (Arabic)** |
| `mentions` | post by another user about a bank (noise filtered out when collected; shown once Haiku confirms it) | `shortcode`, `bank_id`, `author`, `found_via` (`search`/`tagged`), `matched_on` (`name`/`tag`), `posted_at_utc`, `caption`, `likes`, `comments` |
| `mentions_not_about` | post that names a bank only in passing, with Haiku's reason; never saved in `mentions` again | `shortcode`, `bank_id`, `author`, `caption`, `why` |
| `mention_comments` | comment on a post by others, per bank, when it passes the noise rules. Shown when Haiku keeps it (`relevant` = 1). In Excel: **Comments on others' posts** | `comment_id`, `shortcode`, `bank_id`, `parent_id`, `username`, `text`, `likes`, `is_bank`, `kept_because`, `relevant`, `relevance_why` |
| `mention_insights` | post by others (analysis) | `products`, `offers`, `segments`, `key_message`, `post_type` (customer / employee / offer / news / partner or event / other) |
| `llm_calls` | call to the LLM | `call_id` (unique), `run_id`, `called_at_utc`, `purpose`, `model`, `input`, `output`, `input_tokens`, `output_tokens`, `cost_usd`, `status`. In Excel: sheet **LLM calls** |
| `runs` | collection attempt | `bank_id`, `collector` (`api`/`browser`), `task` (`profile`/`stories`/`post`/`comments`/`mentions`/`mention_comments`), `items_found`, `ok`, `error` |

All times are stored in **UTC**. The Excel export shows UAE time.

---

## Testing
How to check the code still works (automated checks, and a live test of the API → browser fallback): [9- docs/1- RUNBOOK.md → Testing](9-%20docs/1-%20RUNBOOK.md#testing).

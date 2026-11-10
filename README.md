# Instagram Competitor Intelligence (prototype)

> 📊 **All the collected data is in one file: `instagram/8- data/instagram_data.xlsx`**, on the computer that runs the crawler (data is never stored in the repository). It is rewritten at the end of every run. Start with the sheets **Text (English)** and **Text (Arabic)**: every caption, text in an image, video scene, speech and comment, each with its link, likes, views and a click-through to its image or video.

A working prototype that tracks what competitor banks publish on Instagram, how people respond, and what it all says, and turns it into clean, structured data that a larger system (databases, enrichment, executive dashboards) can build on.

- **Scope:** Instagram accounts of 5 UAE banks (ADIB, Emirates NBD, FAB, Mashreq and ADCB), built to scale to more banks, including global ones.
- **Approach:** two collectors work together. Meta's official **Business Discovery API** collects the bulk of the data, and a **browser crawler** fills in what the API can't provide.

---

## What it produces

| | |
|---|---|
| **Content** | Posts, reels, carousels and stories, with their images and videos |
| **Engagement** | Likes, comments, views and reposts, re-read every run, so trends over time are visible |
| **Customer voice** | Comment text, the questions customers ask, and how often the bank answers, on the banks' posts and on posts by others |
| **Posts by others** | What other users post about each bank, found by hashtag, by the bank's name in English and Arabic, and by tags, with noise filtered out by fixed rules and a relevance check ([how, and why](instagram/9-%20docs/7-%20FEATURES.md#keyword-search-what-people-say-about-a-bank)) |
| **Text in two languages** | Every piece of text in an English table and an Arabic table: captions, text inside images, video scenes, what is said in videos, comments. A snapshot of what each run saw, with its numbers at that moment. |
| **Intel** | Campaign type, products, offers, calls to action and customer segments per post, plus a report per bank and a cross-bank overview |

## How it works

```mermaid
flowchart LR
    A["Collect<br/>official API + browser"] --> B["Read media<br/>text in images · video scenes · speech"]
    B --> C["English + Arabic<br/>text tables"]
    C --> D["Intel + reports<br/>per bank, cross-bank"]
```

One command runs the whole thing, from the repo root:

```
python "instagram/3- main.py"
```

Almost everything runs **locally, on this computer**. The one exception is **Claude Haiku**, through Anthropic's API: translation between Arabic and English, describing video scenes, and checking that posts and comments by others are really about the bank. This is a first attempt, and a review sheet lets an Arabic speaker judge whether it's good enough.

## Current Status

| | |
|---|---|
| Collection | ✅ Both collectors running together on all 5 banks |
| Analysis | ✅ Text in images, videos broken into scenes + speech-to-text, English + Arabic text tables, intel per post, comment insights, posts by others, per-bank reports |
| Privacy | ✅ Personal numbers (IBANs, Emirates IDs, phone, card, account) masked before anything is stored in the text tables or sent to the LLM |
| LLM tracking | ✅ Every call logged with a unique ID, input, output, model and cost |
| Self-audit | ✅ Every stage's result is reported in the run summary, every failure has one defined response, and each run checks its own results ([how](instagram/9-%20docs/7-%20FEATURES.md#one-standard-for-every-run)) |
| Noise control | ✅ Fixed rules while collecting, then a relevance check by Haiku on posts and comments by others; hand-checked samples recorded in [Features](instagram/9-%20docs/7-%20FEATURES.md) |
| Quality | ✅ Checked on every run against hand-checked examples; every record stored exactly once, confirmed by a data check each run; 3 offline test suites passing |
| Data | On 2026-11-10: 543 posts, 143 stories, 1,035 media files, 1,449 comments on the banks' posts, 628 confirmed posts by others with 123 comments kept on them, and every piece of text in the English and Arabic tables. Kept locally, never in the repo. |
| Running | One command, `python "instagram/3- main.py"`; `--schedule` makes it run by itself every day on any machine, trying every hour until that day's run has finished (one run at a time, a backup after each run, alerts to the team); `--status` shows how it stands, and `--audit` checks the latest run's results. The first run started by the schedule, on 2026-11-05, took 96 minutes on a laptop |

## Getting started

Setup takes about an hour, once: install, fill in the keys, log in to the browser once, and register the daily run. After that it runs by itself. Step by step: **[instagram/0- README.md → Quick start](instagram/0-%20README.md#quick-start-setup-order)**. Setting it up on a new machine: **[Handover](instagram/9-%20docs/8-%20HANDOVER.md)**.

## Documentation

Read in this order:
1. **[instagram/0- README.md](instagram/0-%20README.md)**: what the crawler does, how it's organised, the database
2. **[Features](instagram/9-%20docs/7-%20FEATURES.md)**: what each feature does, why it's built that way, its purpose, and how it's proven
3. **[Project history](instagram/9-%20docs/3-%20PROJECT_HISTORY.md)**: what was built, when, and why
4. **[Runbook](instagram/9-%20docs/1-%20RUNBOOK.md)**: running it day to day and reading its output
5. **[Analysis](instagram/6-%20analysis/1-%20README.md)**: how raw data becomes structured text, intel and reports
6. **[Deduplication](instagram/9-%20docs/5-%20DEDUPLICATION.md)**: how everything is stored exactly once, and checked on every run
7. **[Known limitations](instagram/9-%20docs/2-%20KNOWN_LIMITATIONS.md)**: what each part can and can't do
8. **[Production roadmap](instagram/9-%20docs/4-%20PRODUCTION_ROADMAP.md)**: what's needed to go to production
9. **[Handover](instagram/9-%20docs/8-%20HANDOVER.md)**: what to know when moving it to your own machines

## Kept out of the repository

These are ignored by git ([`.gitignore`](.gitignore)):

| File / folder | What it holds |
|---|---|
| `instagram/.env` | API keys and tokens |
| `instagram/5- module 2- Browser/4- login/` | The browser's Instagram login (works like a password) |
| `instagram/8- data/` | The collected data, media, database and logs |

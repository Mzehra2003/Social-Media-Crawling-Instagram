# Project History — what was built, when, and why

For anyone picking this project up: how the Instagram crawler came about, what was built, and the decisions behind it.

---

## The brief
Build a **reliable crawler prototype** that collects what competitor banks publish on Instagram, and how people respond to it, so it can **later connect to a larger system** (enrichment, databases, an executive insights dashboard). Priorities: **reliable and complete data**, efficient to run, and easy to scale to more banks, including global ones.

Starting point: an earlier **LinkedIn** scraper + AI-summary prototype (not in this repo).

Current status: the [root README](../../README.md#current-status). What's left for production: [4- PRODUCTION_ROADMAP.md](4-%20PRODUCTION_ROADMAP.md).

---

## Timeline

### 2026-10-22 — Review and design
- Reviewed the LinkedIn prototype. Found hard-coded API keys, a "last 24 hours only" window that loses posts if a day is missed, and one AI call per image or video frame.
- Compared the options for Instagram: Meta's official API, open-source scrapers, scraping services, a logged-in browser. **Chose a hybrid** of the official API and a browser. Original plan: [6- ORIGINAL_DESIGN_PLAN.md](6-%20ORIGINAL_DESIGN_PLAN.md).

### 2026-10-23 — Foundation and browser collector
- Shared foundation: `config.py` (settings), the bank list as data (now `1- collection_rules.yaml`), `pipeline/store.py` (one database: no duplicates, merge rules, gap finding, run log), `pipeline/media.py` (downloads).
- **Module 2 (browser)**, reading Instagram's own data rather than its page layout. The 5 banks' official handles were verified on their own websites.

### 2026-10-26 — Live testing, Module 1, joining both
- **Live testing of the browser** fixed the problems that only real data shows:
  - Instagram labels its data as JavaScript, not JSON
  - collaboration posts sit under the partner's account
  - story data is built into the page rather than loaded in the background
  - a fresh browser each run triggered login checks, fixed with a **permanent browser profile**
- **Module 1 (Business Discovery)** built, after setting up the Meta app and token (steps in [Module 1 SETUP.md](../4-%20module%201-%20Business%20Discovery/2-%20SETUP.md)).
- **First combined run:** Meta withheld **27%** of recent video files, and the browser recovered all of them. That confirmed the hybrid design ([KNOWN_LIMITATIONS.md § 1](2-%20KNOWN_LIMITATIONS.md#1-meta-withholds-many-video-files)).
- **Both modules joined** in `3- main.py`: one database, a run summary, and if the API fails for a bank, the browser covers it in the same run (tested live).
- Excel export; repo organised and documented.

### 2026-10-27 — Engagement, customer responses and analysis
**Collection extended** to cover what competitor intel and SWOT need: how posts land and what customers say:
| Added | Source |
|---|---|
| Views | API |
| Engagement over time: every run re-reads the last 14 days and keeps each reading | API + browser |
| Reposts | Browser |
| Comment text with usernames, and the banks' own replies | Browser (the API refuses comment text) |

**Modules 1 and 2 now run together**, at the same time.

**Analysis built**, the "making sense of it" stage, with **local tools**:
1. **Reading text inside images and video frames** (EasyOCR, Arabic + English). Offers often appear only in the visuals, e.g. *"15% off on total bill · valid until 31/10/2026"* in a story.
2. **Intel per post and story**, with the LinkedIn prototype's fields: campaign type, products, offer with amounts, CTA, customer segment, partners, end date, summary. Done with **keyword rules** from an editable English + Arabic list.
3. **Comment insights:** the products customers bring up, their questions, and how often the bank replies and answers them.
4. **Reports:** one per bank plus a cross-bank overview, with offers, best-performing posts, what customers say and SWOT signals.

**Posts by others:** posts by other users that tag or name a bank, found through hashtag search and each bank's Tagged tab (browser only, since the API needs Meta's app review for this). Each gets products, offer, segment and key message. Reports show what others post about each bank and the most engaged posts.

**Quality built into the system:** a keyword-file check on every run, matching rules (plurals, Arabic prefixes, numbers), "not this" lists, and **hand-checked reference examples measured every run and enforced by the tests**. Working through real unclassified posts raised campaign-type coverage from **68% to 97%**.


### 2026-10-28 — Noise filtering and label accuracy
The objective: turn chaotic, unstructured Instagram data into **clean, structured, usable** intel.
- **Noise filtering for posts by others, at collection.** Only posts really about a bank are saved: of 398 found by search and Tagged tabs, **331 are kept**. Noise such as "Adib" as a first name, #adcb on unrelated photos and the banks' own country accounts never enters the database. Each post is checked against every bank, so news about ADIB found while searching for FAB is credited to ADIB.
- **Two rule files, one job each:** `1- collection_rules.yaml` (banks + noise rules, read while collecting) and `2- label_rules.yaml` (label keywords, read by the analysis). Colleagues edit these, not code.
- **Label accuracy,** checked against real posts: an offer is always labelled an offer ("profit rate" is Islamic interest); "Abu Dhabi **Islamic** Bank" is the bank's name, not the Islamic-banking product; "UAE **National** Day" and "الدرهم **الإماراتي**" are not Emirati customers; "we're excited to **share**" is not investment.
- Hand-checked reference examples, one per label, noise rule and fix: **41/41**, enforced by the tests.

### 2026-10-29 — Structured text in English and Arabic; videos broken up
- **Two text tables, `text_en` and `text_ar`:** every piece of text (captions, text in images, video scenes, video speech, comments, posts by others) in English and in Arabic, with the same rows and columns. One row per piece **per run**, with a `metadata` snapshot of its numbers (likes, comments, views, reposts, link…), so each run is a full snapshot.
- **Translation: first attempt with Claude Haiku** (`claude-haiku-5-5`, Anthropic API). Arabic → English for `text_en`, English → Arabic for `text_ar`, mixed text into both. Every row records where its text comes from (`text_origin`): as written, **the bank's own version** (bilingual captions split, no translation needed), or translated. Haiku follows a **banking glossary** (covered card, takaful, murabaha, «السموحة منك» = "we apologise"…) kept in `2- label_rules.yaml`. The same text is never translated twice. The model name is one line in `config.py`, so it can be swapped later.
- **Translation review:** `2- text_tables.py --review` makes a sheet of 15 translated pieces, Arabic and English side by side, for an Arabic speaker to mark yes / minor issue / wrong. **Their marks decide whether Haiku stays or a stronger model is used.**
- **Videos broken into scenes**, the LinkedIn prototype's idea improved: instead of a frame every 5 seconds sent to an AI model, a quick local look finds every moment where the picture **or the text on screen** changes; up to 15 of them, spread across the video, are read and saved as scenes with screenshots. Haiku describes each screenshot.
- **Speech-to-text** with Whisper (local): what is said in each video goes into the text tables and into the intel.
- **First real run (69 videos, last 14 days):** 804 scenes, 25 videos with speech (17 English, 8 Arabic). Two problems showed up: two videos with no sound track crashed the speech step, and Whisper "heard" the word "you" in six music-only videos.
- **Hard rules for every image and video:** each ends with one recorded outcome (`ok` / `failed` / `unreadable`, with the reason). Bad files are caught before reading, unexpected errors are retried and then given up, and fixed rules decide what counts as speech. A bad file can't stop a run or put wrong data in the tables. The same "never crash, retry next run" rule applies to the Haiku step.
- **A hard rule on every translation:** Haiku is asked for the whole text in each language, and every translation is checked before it is stored: each side must be in its language and complete compared with the original. A translation that fails is retried next run.
- **Analysis scripts numbered in run order:** `1- read_media`, `2- text_tables`, `3- extract_intel`, `4- bank_reports`.

### 2026-10-30 — Deduplication: every record stored exactly once
An audit of the database showed that most tables were already protected by unique keys, but found four gaps: repeated engagement readings within one run, read-then-write code that could race when both collectors write at once, collaboration posts stored both as a bank's own post and as a post by others, and reposts of the same creative counted twice in reports. Fixed by:
- **Database-enforced keys for every table**, including `engagement` (one reading per post, per collector, per run). Every run has one run ID, shared by both collectors and the analysis.
- **Atomic writes:** single `INSERT … ON CONFLICT` statements, and one locked transaction for the post merge, so concurrent writers can't race.
- **Reposts linked, not deleted:** same bank, same caption and same picture (64-bit picture fingerprint). Reports count the campaign once.
- **Collaboration posts** stored once, as the bank's own post.
- **A data check after every run** (`pipeline/integrity.py`): no duplicate keys, no loose rows.
- The existing data follows the same rules, and the data check reports no problems. Full method: [5- DEDUPLICATION.md](5-%20DEDUPLICATION.md).

### 2026-11-03 — Full run on live data; LLM tracking, privacy and the daily run
- **Metadata on every text row:** link, numbers at that run, and the post's stored image and video files; a row from one image, scene or speech names that file.
- **One file to open:** `8- data/instagram_data.xlsx`, written at the end of every run, with the sheets **Text (English)**, **Text (Arabic)** and **LLM calls**.
- **LLM call log:** table `llm_calls`, one row per call, with a unique ID, input, output, model, tokens and cost.
- **Privacy:** personal numbers masked before text is stored in the text tables or sent to the LLM (`pipeline/privacy.py`).
- **Running by itself:** `3- main.py --schedule` registers the daily run with the operating system's scheduler; one run at a time, a database backup after every run, log retention and alerts to the team.
- **Live run** with the browser collector (Meta's API refused the app's access on this date, and the browser covered all 5 banks): 465 posts and 72 stories in total, 2,228 pieces of text in both tables, 36 personal numbers masked, 1,951 LLM calls at $0.64, and the data check reported no problems. At the end of the run, 2 pieces were waiting for English and 18 for Arabic; they are retried automatically.

### 2026-11-04 — Customer voices beyond the banks' own posts; no gaps in data or in days
- **Searches by bank name**, in English and Arabic, alongside hashtags. The first test found 310 posts about the banks that hashtag search had not reached.
- **Noise in two steps:** fixed rules while collecting, then Haiku confirming each post and comment is about the bank. Posts by others went from 562 to 435 despite the wider search, with the reason recorded for each one set aside.
- **Comments on posts by others**, with a recorded reason per comment. Comments missed since the first run are collected, and failed visits are retried.
- **Gaps between runs filled:** images and videos are read back to the first run and the 14 days of history it collected, newest first, with a time limit per run. Picture and video details (people tagged, place, music, length, size) are stored.
- **Daily time on a laptop:** speech is no longer read on stories, and media reading stops after 2 hours per run; the rest carries over.
- **Instagram's comment format** changed on 2026-11-04; the collector reads the old and the new name.
- **Daily run:** tried every hour until that day's run has finished; a run that dies releases its lock at once; the machine stays awake during a run; the team is told about a gap. Tested end to end with Windows Task Scheduler against a run in progress.
- **Meta's confirmation request:** Meta asked the account holder to confirm their identity after detecting unusual activity. Once confirmed, the API responded normally again. Remaining catch-up visits moved to the daily runs, within the limit of 50 per run.
- **Code and docs:** the Excel export split into one function per sheet (every cell compared before and after), and [7- FEATURES.md](7-%20FEATURES.md) added: what each feature does, why, its purpose and how it's proven.

### 2026-11-05 — First run started by the schedule; repeated content

- **First scheduled run:** started by itself at 09:00 UAE and went through the whole pipeline in 96 minutes: collecting 24, images and videos 57, text tables 14, the rest 1. All five banks collected, with no duplicates and no loose rows. Two comment visits returned no comments, on a post where Instagram counts comments it doesn't show.
- **Exact repeats:** records identical in everything but their ID are reduced to one after collecting. None were found.
- **Repeated stories** are now linked, using the text in the picture in place of a caption.
- **Rejected translations:** the next try is told what was wrong, and a text rejected 10 times isn't sent again.
- **Run summary:** now records the runtime of each stage and what repeats in the content.
- **Raw responses** are stored compressed, with every byte kept.
- **One standard for every run:** a review of every module, by how each can fail. Every stage's result is now reported, a stage gets one more try, and a day is finished only when posts and stories have arrived. Each run audits its own results. Failures that had been possible but unreported now have one defined response: see [Features](7-%20FEATURES.md#one-standard-for-every-run).
- **Handover:** [8- HANDOVER.md](8-%20HANDOVER.md), what a team needs to know when moving the crawler to its own machines.

### 2026-11-06 — Empty results, one rule

- **One rule for an empty result:** one item coming back empty is normal, a whole kind of data missing is reported by the run audit, and errors are failures. Comment visits now follow it like stories and searches: a post where Instagram counts comments but shows none is counted in the run summary, not reported as a failure. Deleted posts are recorded by name, so the audit doesn't read them as a format change.

### 2026-11-10 — Catching up after a weekend of stopped runs

- **Runs of 7–9 Nov were stopped before they finished.** Stories from those days expired, as stories do after 24 hours. Posts, engagement, comments and posts by others were caught up by the next run.
- **Catch-up run:** the hourly task finished the day at its second attempt, in 108 minutes. All five banks were collected with no failed task, every image and video in range was read, the data check was clean and the run audit found 0 problems.

---

## Key decisions

| Decision | Why | Alternatives considered |
|---|---|---|
| **Hybrid: official API + browser** | The API is official and stable, but has no stories, comment text or reposts, and withholds many video files. The browser gets exactly those, which keeps its workload (and risk) small. | Browser only (fragile, more blocking risk); API only (incomplete); third-party scraping services |
| **Both modules run together** | Most browser work (stories, reposts, comments) doesn't depend on the API, so running both at once is faster. A short pass afterwards handles what depends on the API. | API first, then browser (original design) |
| **Read Instagram's data, not its page layout** | The layout code is scrambled and changes often; the data format changes far less | Reading HTML (as the LinkedIn prototype does) |
| **One record per post, keyed by shortcode; API values win** | Re-runs never duplicate, and both collectors merge cleanly. A downloaded video is never discarded. | Separate tables per source |
| **Download media at collection time; keep raw data** | Media links expire; raw data lets any field be re-extracted later | Store links / parsed fields only |
| **14-day window** | Re-reading the last 14 days tracks engagement over time and gives a new bank 14 days of history | Deeper backfill; no engagement history |
| **Collect engagement and comment text, with usernames** | Needed for intel and SWOT. Usernames can be filtered later; dropping them can't be undone. | Content only |
| **Intel by keyword rules** | Seconds per run, every result explained, editable by non-coders. A local AI model would take hours a day on a laptop. | An AI model per post (LinkedIn approach); local AI model |
| **Claude Haiku for translation and scene descriptions (first attempt)** | Every piece of text is needed in English and Arabic. Haiku is Anthropic's fastest, lightest model, suited to many short texts; each different text is translated once. Everything else runs locally. | Local translation models (weaker on Gulf Arabic, slow on a laptop) |
| **Videos: scenes on picture OR text change, plus speech** | Offers often appear as new text on the same background, or are only spoken. A quick local look picks the moments; only those are read. | A frame every N seconds (misses or repeats); every frame to an AI model (LinkedIn approach) |
| **Uniqueness enforced by the database; every write atomic** | Code can have bugs; a unique key can't be bypassed. Atomic writes stay correct with two collectors today and many workers in production, and carry over unchanged to PostgreSQL. See [5- DEDUPLICATION.md](5-%20DEDUPLICATION.md). | Checking for duplicates in code; removing duplicates afterwards |
| **Reposts linked, not deleted** | A repost is a real post with its own engagement; linking keeps the data and still counts the campaign once | Deleting reposts; matching on caption alone (would merge weekly greetings with new pictures) |
| **Hard rules for every media file** | Whatever Instagram sends (no sound, broken file, music only), each item ends with a recorded outcome and reason; the run never crashes and nothing waits for someone to notice | Fixing each problem after it appears |
| **Quality checks inside the system** | Mistakes are caught automatically (reference examples, keyword check), not by someone spotting them | Manual review |
| **One command per run, scheduled by the operating system** | Twice-daily runs need no extra program: a run lock makes the one command safe to start on a schedule (Windows Task Scheduler or cron), set up on the production machine. | A custom scheduler program |
| **Noise: rules first, then Haiku** | Rules are instant and explainable but can only match words. Haiku judges meaning for what rules can't, and each decision is logged with its reason. | Rules alone (a quarter of name-search results named a bank only in passing); Haiku alone (more calls, nothing filtered without it) |
| **One standard for every stage, and a self-audit** | The same questions and the same kinds of failure come up every run, so the system answers and handles them one way. | Handling each failure when it appears; checking each run by hand |
| **Hourly retry for the daily run** | One start a day loses that day to any restart or crash. Trying every hour until the day's run has finished costs an hour at most, and does nothing once it's done. | A single daily start; keeping a machine on permanently |
| **Filter noise at collection; label after** | Noise never enters the database. Labels stay in the analysis, so a keyword fix re-labels every past post without re-crawling, and a labelling problem can never break collection. | Keeping every candidate and filtering later (stores noise) |
| **SQLite; bank list as data** | Zero setup and plain SQL (easy move to Postgres); adding a bank = adding an entry | Postgres from day one; banks in code |

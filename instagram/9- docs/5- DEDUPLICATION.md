# Deduplication — how the system stores everything exactly once

Every post, story, comment, media file and piece of text is stored **once**, no matter how often it is collected, which collector finds it, or whether several collectors write at the same moment. This document explains how that is guaranteed, and how it is checked on every run.

---

## The principle

**The database enforces uniqueness, not the code.** Every table has a *natural key* built from Instagram's own identifiers, and the database refuses a second row with the same key. Code can have bugs; a unique key in the database cannot be bypassed. The same keys carry over unchanged to PostgreSQL in production.

Identifiers used: the post **shortcode** (`story_<id>` for stories), the **comment ID**, the **position** of a media item within its post, and the **run ID** (the UTC time a run started). Links and text are never used as identifiers: Instagram's media links change on every visit, and the same text can appear in different posts.

## One row per… (the keys)

| Table | One row per | Unique key |
|---|---|---|
| `posts` | post or story | `shortcode` |
| `media` | image or video in a post | `shortcode + position` |
| `engagement` | reading of a post's numbers, **per collector, per run** | `shortcode + source + run_id` |
| `comments` | comment or reply | `comment_id` |
| `mentions` | post by another user, per bank it is about | `shortcode + bank_id` |
| `mention_comments` | comment on a post by another user, per bank | `comment_id + bank_id` |
| `mentions_not_about` | post naming a bank only in passing, per bank | `shortcode + bank_id` |
| `media_text` | image or video read by the analysis | `shortcode + position` |
| `intel`, `comment_insights` | post | `shortcode` |
| `mention_insights` | post by others, per bank | `shortcode + bank_id` |
| `text_en`, `text_ar` | piece of text, **per run** | `run_id + post_id + bank_id + source + item_ref` |

Two tables keep one row per **run** on purpose, because their purpose is history:
- **`engagement`:** a post's likes, comments, views and reposts are read again every run, so their development over time is visible. Within one run, a collector keeps only its latest reading of a post.
- **`text_en` / `text_ar`:** each run stores a snapshot of the text it saw and its numbers at that moment. An unchanged text is not translated again; its earlier translation is reused.

## Writes are atomic

Both collectors run at the same time, and production may run many workers. A "check whether it exists, then insert" approach is unsafe under those conditions: two writers can both see nothing and both insert. Every write is therefore **a single atomic step**:

- **Simple records** (comments, posts by others, engagement readings) are written with one `INSERT … ON CONFLICT DO UPDATE` statement. A new record is added; a known one is updated in place.
- **Posts**, which merge data from two collectors (*API values win; the browser fills empty fields*), are read, merged and written inside **one transaction that takes the write lock first** (`BEGIN IMMEDIATE`). Another writer waits until it finishes; nothing can slip in between the read and the write. If anything fails, the whole write is undone.

All writes live in one place, `pipeline/store.py`.

## The same content under a different post (reposts)

A bank sometimes publishes the same creative again as a new post. Instagram gives it a new shortcode, so it is a genuinely separate post with its own likes and comments, and it is **kept**. It is **linked** to the original instead (`intel.repost_of`), so reports count the campaign and its offers once.

A post is a repost when **the same bank** posts **the same caption** with **the same picture**:
- **Caption:** compared after normalising (spacing, Arabic spelling variants, invisible characters). Captions under 20 characters are too generic to compare.
- **Picture:** each image, and each video's frame at one second, gets a 64-bit fingerprint (`media.picture_hash`). Two pictures match when at most 6 of the 64 bits differ, which allows for resizing and re-compression.
- **Stories:** a story has no caption to compare, so the text read in its picture takes the caption's place. Picture alone isn't enough, because different videos can open on the same frame.

Caption alone is not enough. ADIB's weekly Friday greeting reuses the same caption with a new picture each week; those are different posts and stay separate. On a copy of the data of 2026-11-05, 7 were linked, among them an Emirates NBD "Sustainable Deposit" reel published twice and 4 repeated stories.

## A bank's own post found again as a "post by others"

A collaboration post (for example a bank co-publishing with Forbes Middle East) appears both in the bank's own feed and in searches for the bank. It is stored once, as the bank's own post:
- a post by others that is already one of that bank's own posts is not saved;
- if it was saved first, collecting the bank's own post removes it.

## A post about several banks

A post that names two banks is one row per bank in `mentions`, and its page is visited once. A comment on it that names both is one row per bank in `mention_comments`. A post recorded in `mentions_not_about` is not saved in `mentions` again when a later search finds it.

## Exact repeats

Natural keys can't catch a record that arrives under a second ID. So after collecting, before the analysis reads anything, `integrity.remove_exact_repeats()` compares the records in `posts`, `comments`, `mentions`, `mention_comments` and `mentions_not_about`. Records the same in every column except their ID become one, along with the rows that depend on them, and the run summary lists what was removed. On 2026-11-05 it found none.

These stay, because they are separate records with a real difference:

| Looks repeated | Why it stays |
|---|---|
| Two posts with the same numbers or labels (`engagement`, `intel`, `comment_insights`, `mention_insights`) | Separate posts, each with its own history |
| The same piece of text across runs (`text_en`, `text_ar`) | One row per run is the table's design, and each row holds that run's numbers |
| The same words from one person at different times | Separate comments, often campaign or contest entries |
| The same words from different people ("Debit card") | Separate customers |
| The same caption on different posts | Separate posts with their own dates and likes. Reposts are linked, as above |

Media rows aren't compared, because each names its own stored file.

## Repeated work

- **Translations:** a text already translated is reused by its fingerprint (`source_hash`), so the same text is never sent twice.
- **Rejected translations:** the next try is told what was wrong. A text rejected 10 times stays waiting and isn't sent again.
- **Media files:** a file already stored isn't downloaded again.
- **Raw responses:** stored compressed (`.json.gz`), which took them from 132.6 MB to 20.9 MB with every byte kept.

## Checked on every run

At the end of every run, `3- main.py` runs a data check (`pipeline/integrity.py`) and writes the result to the run summary:

- **No key stored more than once**, in every table above.
- **No loose rows:** no media, engagement readings, comments or intel without their post; no image text without its media item; no row in `text_en` without its twin in `text_ar`, and the other way round.
- **No post stored both as a bank's own post and as a post by others.**

A run with no problems reports `✅ Data check: no duplicates, no loose rows.` Anything else is listed by name, in the run where it appears.

The next line reports what repeats in the content, so a change shows up: for example `Repeated content: 147 of 2174 text rows unchanged since the run before, 0 texts translated twice, 7 reposts linked.`

## Older databases

A database created before these rules is upgraded automatically the first time it is opened. Repeated engagement readings from the same run (less than 30 minutes apart) are reduced to the latest one, posts saved in both tables are resolved, and the new keys are enforced from then on. The prototype's database was upgraded this way on 2026-10-30, and the data check reports no problems.

## Tested

`10- initial tests/` covers every rule:
- two collectors writing the same 30 posts at the same moment: no errors, one row each;
- a known comment is refreshed, not added again;
- collaboration posts in both directions;
- the repost rule (same picture linked; weekly caption with a new picture, and another bank's post, not linked);
- the picture fingerprint surviving a resize;
- an old database being upgraded, after which the database itself refuses a duplicate;
- the data check reporting a loose row;
- identical records under different IDs becoming one, and a comment or reading that merely looks alike staying;
- a repeated story being linked, and one with different text not;
- a rejected translation's next try being told why, and a text rejected too often not being sent again.

The exact-repeat check was also run on a copy of the live database before going live: nothing removed, data check clean.

## Production notes

- **PostgreSQL:** the keys and `ON CONFLICT` statements carry over unchanged. The post transaction becomes `SELECT … FOR UPDATE` inside a transaction.
- **Many workers:** safe as they are, because uniqueness is enforced by the database and every write is atomic.
- **Growth of the snapshot tables:** `text_en` / `text_ar` grow by one snapshot per run (2,174 rows per run for 5 banks on 2026-11-05). See [4- PRODUCTION_ROADMAP.md](4-%20PRODUCTION_ROADMAP.md) for the retention option.

## Where it lives

| What | File |
|---|---|
| Keys, atomic writes, upgrade of older databases | `pipeline/store.py` |
| Data check, exact repeats, repeated-content line | `pipeline/integrity.py`, called by `3- main.py` |
| Picture fingerprints | `6- analysis/3- code/1- read_media.py` |
| Repost links | `6- analysis/3- code/3- extract_intel.py` |
| Reports counting reposts once | `6- analysis/3- code/4- bank_reports.py` |
| Tests | `10- initial tests/test_offline.py`, `test_analysis.py`, `test_graph_api.py` |

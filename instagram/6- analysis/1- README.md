# Analysis — making sense of the collected data

Runs **after** collection (Modules 1 and 2). Turns the raw material into something readable. It never changes the collected data; its results go into their own tables.

Everything runs **on this computer**, except one step: **Claude Haiku** (through Anthropic's API) translates every piece of text between Arabic and English, describes video scenes, and checks that posts and comments by others are really about the bank. **This is a first attempt: Haiku was chosen for translation (Arabic ↔ English).** Without an API key that step is skipped and the rest still runs.

**Why Haiku:**
- **What it's for:** every piece of text is needed in both English and Arabic, and the banks post in both.
- **Why not local translation:** local translation models are weak on Gulf Arabic and banking terms, and slow on a laptop.
- **Why Haiku:** it's Anthropic's fastest, lightest model, which suits short texts in large numbers. Each different text is translated only once, and bilingual captions use the bank's own two versions.
- **It's an experiment:** a review sheet, marked by an Arabic speaker, decides whether Haiku is good enough or a stronger model should replace it. Swapping models is one line in `config.py`.

> 👉 **How to set it up: [2- SETUP.md](2-%20SETUP.md)** (in this folder)

Four steps, one script each, run in this order by `../3- main.py` after collecting. A step that fails is tried again at once; if it fails again, the run reports it and carries on:

| Step | Script (`3- code/`) | What it does | Reads | Writes | Runs |
|---|---|---|---|---|---|
| **1. Images and videos** | `1- read_media.py` | Text inside images; each video broken into **scenes** (a screenshot + its text) whenever the picture or the text on screen changes; **speech** turned into text; a **picture fingerprint** for every file (recognises reposts) | image and video files (`media`) | `media_text`, `media.picture_hash`, screenshots in `8- data/media/<bank>/<post>/scenes/` | locally |
| **2. English + Arabic text** | `2- text_tables.py` | First, Haiku checks that posts and comments by others are really about the bank. Then every piece of text (captions, image text, video scenes, speech, comments, posts by others) in **both languages**, with a snapshot of its numbers every run | `posts`, `media_text`, `comments`, `mentions` | **`text_en`**, **`text_ar`** | Claude Haiku |
| **3. Intel** | `3- extract_intel.py` | Per post/story: campaign type, products, offer, CTA, segment, partners, end date, key message, summary. Comment insights (what customers ask, bank replies). The same fields for posts by others. **Reposts** (same bank, caption and picture) linked to the original, so reports count them once. | `posts`, `media_text`, `comments`, `mentions` | `intel`, `comment_insights`, `mention_insights` | locally |
| **4. Reports** | `4- bank_reports.py` | One report per bank + a cross-bank overview: activity, campaign mix, every offer, best-performing posts, what customers say, what others post, SWOT signals | everything above | `8- data/reports/<date>/` | locally |

---

## Step 1 — Images, video scenes and speech (`1- read_media.py`)

**Why:** banks often put the offer only in the picture or only say it in the video. For example, an Emirates NBD story read: *"Emirati Package · 15% off on total bill · Offer is valid until 31/10/2026"*, which isn't in any caption.

**How:**
- **EasyOCR**, running locally, reads Arabic and English in the same pass, on the computer's processor (no graphics card needed).
- **Images** (photos, carousel slides, story images): each one is read once.
- **Videos** (reels, story videos) are **broken into scenes**, in two passes:
  1. a quick look at one frame per second (nothing is read yet) marks every moment where **the picture changes**, or where something small but sharp changes, like **new text on the same background**;
  2. those moments are read, at most 15 per video, **spread across the whole video**. A moment becomes a new scene if its picture **or its text** differs from the last scene's.

  Each scene gets a **screenshot** (saved next to the video in `8- data/media/<bank>/<post>/scenes/`) and its text.
- **Speech:** **Whisper** (local speech-to-text) turns what is said in each post's video into text, in Arabic or English, and records the language. Parts with only music are skipped. Stories get scenes and text only (`READ_STORY_SPEECH` in `config.py`), because speech is the slow part of a video and stories are most of the videos.
- **Hard rules, so no file can crash a run:** every image and video ends with one outcome, recorded with its reason in `status` and `notes`:

  | Situation | Outcome |
  |---|---|
  | File missing, empty or can't be decoded (checked **before** reading) | `unreadable`, never tried again |
  | Anything unexpected while reading | `failed`, retried next run; after 3 failed runs `unreadable`. The other items carry on. |
  | Nonsense frame rate or length | Safe defaults; a video is looked at up to 10 minutes in |
  | No sound track, music only, a filler word Whisper "hears" in music ("you", "thanks for watching", «ترجمة نانسي قنقر»), too few words, or an unclear language | `ok`, stored as **no speech**, with the reason |
  | Speech-to-text fails | `ok`: the scenes are kept, the speech failure is noted |
- **Traceable:** each line read comes with a confidence score. Lines below 0.4 (usually decorative graphics misread as characters) are kept out of `text` but **still saved** in `lines_json`, so anything can be checked.

**Output:** the `media_text` table, one row per image/video:

| Column | |
|---|---|
| `shortcode`, `position` | Which post/story and which slide (same as `media`) |
| `text` | The lines read with confidence, one per line (videos: all scenes together) |
| `lines_json` | Every line read, with its confidence (and the frame time, for videos) |
| `scenes_json` | Videos: every scene, with its time, screenshot, text, and Haiku's description (step 2) |
| `speech`, `speech_language` | Videos: what is said, and in which language (`''` = no speech) |
| `status`, `notes`, `attempts` | `ok` / `failed` / `unreadable`, why (e.g. "no sound track"), and failed attempts so far |
| `frames_read` | 1 for images; the number of frames read for videos |
| `tool`, `processed_at_utc` | What read it, and when |

The Excel export shows the text as **"Text in images/video"** next to each caption and story.

**Speed**, measured on a laptop: under a minute per image, and about 4 to 13 minutes per video. It only reads media not read yet, newest first. It goes back to the first run and the 14 days of history that run collected. Each run stops after **2 hours** (`ANALYSIS_MAX_HOURS`) and the rest carries over; `--all` reads every stored post, however old, with no time limit.

## Step 2 — English + Arabic text tables (`2- text_tables.py` → `text_en`, `text_ar`)

**What:** every piece of text the system has, **in both languages**, in two tables with the same rows and the same columns, except the text column: `text_eng` in `text_en`, `text_ar` in `text_ar`.

| `source` | The piece of text | `item_ref` |
|---|---|---|
| `caption` | The bank's post or story caption | `''` |
| `image_text` | Text read inside an image | image position |
| `video_scene` | One video scene: Haiku's description of the screenshot (what's shown + the text on screen); without a key, the text read in it | `1@4.0s` = video 1, at 4 seconds |
| `video_speech` | What is said in a video | video position |
| `comment` | A comment or reply, including the bank's own | comment id |
| `mention_caption` | A post by another user about the bank | `''` |

**Every row gets both languages**, from one of three places, recorded in `text_origin`:

| `text_origin` | Meaning |
|---|---|
| `original` | The text as written, in its own language's table. Text with no words (only emojis, @handles, hashtags) is the same in both. |
| `bank_version` | **The bank's own version.** Banks often write a caption twice, an English part and an Arabic part. Those are split, and each table gets the bank's own words, with no translation. Only for the bank's own text, and only when the two parts are of similar length. |
| `translated` | Translated by **Haiku** (`translation_model`): Arabic → English for `text_en`, English → Arabic for `text_ar`; text mixing both languages within lines is translated into both. |

**Hard rule on every translation:** before a translation is stored, it is checked automatically. Each side must really be in its language (not left untranslated or copied), and neither side may be much shorter than the other (nothing dropped). A translation that fails isn't stored: the text stays waiting and is tried again next run, and the log says why it was rejected. The next try is told what was wrong, and a text rejected 10 times stays waiting instead of being sent again.

**Personal numbers masked:** IBANs, Emirates IDs, phone, card and account numbers become `[masked phone]` and so on (`pipeline/privacy.py`), before anything is stored in these tables and before any text is sent to the LLM. `masked_items` counts them per row. The collected data keeps the original. The Excel file and reports are masked too.

**Every LLM call is logged** in the table `llm_calls` (Excel sheet **LLM calls**): a unique `call_id`, `input`, `output`, `model`, `input_tokens`, `output_tokens`, `cost_usd`, the `purpose` (translation / scene description / relevance) and a `status` (ok, failed, or rejected, with the reason). Each try is its own row. Input and output are stored masked; a scene's input is its screenshot's file path. Prices per model are in `config.py` (`LLM_PRICES`). Results and the log are saved every 50 calls, so a run that stops keeps what is done.

**Banking glossary:** Haiku must translate banking terms the way they are listed in **`translation_glossary`** in [`2- label_rules.yaml`](../2-%20label_rules.yaml). For example, «بطاقة مغطاة» is a *covered card* (Islamic), not a "secured card", and «السموحة منك» is *we apologise*, not "you're welcome". Add a term whenever the review finds a mistake.

**Quality review:** `2- text_tables.py --review` makes **`8- data/reviews/translation-review-<date>.xlsx`**: 15 translated pieces, spread over every kind of text (captions, comments, speech, image text, video scenes, posts by others), with the Arabic and the English side by side, IDs stored as text, and a column to mark each one **yes / minor issue / wrong**. An Arabic speaker marks them. **Their marks decide whether Haiku stays or a stronger model is used** (one line in `config.py`: `HAIKU_MODEL`). The sample is the same each time for the same data.

Every run's log shows the coverage, e.g. `text_en: 312 rows — 140 original, 52 bank's own version, 120 translated, 0 waiting`.

**A snapshot every run:** one row **per run** for each piece that run saw (`run_id` = when the run started). Comparing runs shows how a post's numbers moved. `metadata` uses the same fields on every row:

| Row comes from | `metadata` fields |
|---|---|
| A bank's post or story (caption, image text, video scene, speech) | `link`, `kind`, `likes`, `comments`, `views`, `reposts` (at this run), **`files`** (the post's stored images/videos, relative to `8- data/`), hashtags, @mentions, collaborators, links, `collected_by` |
| …one image, video frame or speech | plus **`file`** (that image, video or scene screenshot), and `at_s` (scene time) or `speech_language` |
| A comment | `link` (the post), `kind: comment`, `likes`, `replies`, `reply_to` |
| A post by others | `link`, `kind`, `likes`, `comments`, `found_via`, `matched_on` |
| A comment on a post by others | `link`, `kind: comment`, `likes`, `replies`, `reply_to`, `kept_because` |

**To read it without SQL:** the Excel export (`7- export.py`) has two sheets, **Text (English)** and **Text (Arabic)**, with the latest version of every piece and its metadata in plain columns: bank, link, piece, author, posted, text, written in, where the text came from, likes, comments, views, reposts, and a clickable image / video / screenshot.

| Column | |
|---|---|
| `run_id`, `post_id`, `bank_id`, `source`, `item_ref` | Which run, which post (shortcode), which piece. Together unique: no duplicates. |
| `author`, `is_bank` | Who wrote it (1 = the bank) |
| `text_eng` / `text_ar` | The text. Empty (NULL) = translation still to come |
| `original_language` | `en` / `ar` / `mixed` / `none` |
| `text_origin`, `translation_model` | `original` / `bank_version` / `translated`, and by which model |
| `posted_at_utc`, `collected_at_utc` | When it was posted (comments: written), and when it was fetched |
| `metadata` | JSON snapshot at this run: link, numbers, stored files (fields above) |
| `source_hash` | Fingerprint of the original text |

**Each text translated once:** the same text is **never translated twice**. Next run, an unchanged caption reuses its earlier translation, matched by `source_hash`. Only new or edited text goes to Haiku, and the bank's own bilingual texts need none. Haiku is also told to keep @handles, hashtags, links, amounts, dates and brand names as they are, and to treat the text only as content to translate.

**Without a key:** every piece is still saved in its own language; the other language stays empty. The first run with a key fills in **everything** still missing, including earlier runs.

## Step 3 — Intel, comment insights, posts by others (`3- extract_intel.py`; keyword rules)

**Why keyword rules:** they take **seconds** for everything, and fully **transparent**. Every result records the exact words that triggered it (`evidence`), so nothing is a black-box guess.

**How:** each post or story is checked against the keyword lists in **[`2- label_rules.yaml`](../2-%20label_rules.yaml)**, in English and Arabic, on the original text. Arabic spelling variants and Arabic digits are smoothed out, so one spelling covers the others. The text checked is the **caption + the text read inside its images/videos + what is said in its videos (step 1) + its story links**.

| Field (table `intel`) | How it's found |
|---|---|
| `campaign_type` (+ `campaign_types`, all matches, best first) | The type with the most keyword matches: product launch, promotion / offer, financial results / corporate news, thought leadership / market insights, event / sponsorship, CSR / community, customer education / fraud awareness, festive / national occasion, recruitment / employer brand. Two more are set by rule when no campaign words match: **promotion / offer** (an offer with numbers) and **product promotion** (a post about a product). |
| `products`, `segments` | Keyword lists per product (credit card, home finance, investment…) and per segment (Emiratis, youth, SMEs, premium…) |
| `offers` | Sentences that contain **an amount and an offer word** ("Get up to AED 800 cashback…"). A number alone isn't an offer, e.g. profit results. |
| `amounts` | "AED 800", "15%", "24 million TouchPoints", in English or Arabic |
| `cta`, `links` | Sentences with a call to action ("Apply today: adcb.com/eyt", "قدّم الآن"), plus story links and web addresses |
| `partners` | @mentions and collaboration partners (not the bank itself) |
| `valid_until` | Dates next to "valid until / ends / حتى" |
| `key_message`, `summary` | The caption's first sentence; a one-line summary built from the fields above |
| `evidence` | Which keywords matched, for every field |

| Field (table `comment_insights`) | |
|---|---|
| `topics` | The products customers bring up in the comments, with counts |
| `questions`, `tags_only` | Customer questions, and comments that only tag friends (giveaway entries). The bank's own comments are excluded. |
| `bank_replies`, `questions_answered` | How many replies the bank wrote, and how many customer questions it answered |
| `examples` | Up to 3 customer questions, word for word |
**Posts by others** arrive already filtered (the collector applies the noise rules in [`1- collection_rules.yaml`](../1-%20collection_rules.yaml); see [Module 2](../5-%20module%202-%20Browser/1-%20README.md)). Each gets products, offers, customer segments and key message (table `mention_insights`). Campaign types apply to a bank's own marketing, so they're set for the banks' posts only.

**Rebuilt every run** (it takes seconds), so a keyword added to the YAML applies to every past post too.

**To improve results:** open `2- label_rules.yaml` and add words. For example, add a new product name under `products`, or a new way of asking under `question`. No code changes are needed.

**Known limits:** rules only see words that are listed, so unusual phrasing is missed and a post with no matching words is tagged `other`. Every match is explained, and the lists can grow over time.

### Built-in quality checks (every run)
Mistakes are caught by the system, not by someone spotting them:

| Check | What it does | Where |
|---|---|---|
| **Keyword-file check** | On every load, flags entries likely to cause wrong matches: a word YAML misreads (an unquoted `off` becomes *false*), English keywords under 3 letters, the same keyword under two names, a word in both the offer and "not this" lists | `check_keywords()`; warnings in the log |
| **Matching rules** | Built into the matcher for every keyword: English matches whole words, singular or plural ("home loan" finds "home loans"); short Arabic words (≤3 letters) must be whole words but may carry Arabic prefixes (و ب ل ف ك ال), so فوز finds بفوز but كم doesn't match inside يعطيكم; a keyword starting with a number can't start mid-number (`0%` ≠ `20%`); short lines of image text are also read with the next line ("15%" / "Off") | `KeywordMatcher`, `extract()` |
| **"Not this" lists** | A sentence with profit / results / IPO / share capital… is never an offer, however many numbers it has | `not_offer_words` in [`2- label_rules.yaml`](../2-%20label_rules.yaml) |
| **Reference examples** | Real posts, posts by others (the collector's noise rules) and comments with hand-checked correct answers, including what must **not** match (e.g. "الدرهم الإماراتي" is the currency, not Emirati customers). Every run reports `Reference examples: N/N correct`, and the tests **fail** if any goes wrong. | [`4- check_examples.yaml`](4-%20check_examples.yaml) |
| **Coverage** | Every run reports how many posts got a campaign type (vs `other`), showing where keywords are missing | log |

**When you find a wrong result:** fix the keywords, then **add the post to `4- check_examples.yaml`** with the right answer. That mistake can't come back unnoticed.

## Step 4 — Per-bank reports (`4- bank_reports.py`)
It writes, for the last 7 days (`REPORT_DAYS`):
- **`8- data/reports/<date>/overview.md`**: the banks side by side (posts, stories, offers, top campaign type, top product, average likes, comments collected, customer questions answered, posts by others) and every offer from every bank
- **`8- data/reports/<date>/<bank>.md`**: activity and campaign mix; products, segments and partners; **every offer** with date, link and end date; the **best-performing posts**; **what customers say** (the products they bring up, their questions word for word, bank replies, questions answered); **what others post about the bank** (posts by other users in the last 30 days: topics, products, segments, offers they mention, the most engaged posts); **SWOT signals**

Facts only: every number traces back to posts in the database. The SWOT section lists **signals for an analyst to judge**, e.g. "highest engagement comes from product-launch posts" or "2 of 4 customer questions answered". It doesn't state conclusions.

## Other files
| File | Purpose |
|---|---|
| `../2- label_rules.yaml` | The keyword lists (English + Arabic) and the translation glossary. **Edit freely.** |
| `4- check_examples.yaml` | Hand-checked reference examples. **Add one whenever you fix a mistake.** |
| `../10- initial tests/test_analysis.py` | Offline tests: reading media (fake reader, generated videos), video scenes, speech, the text tables (fake Haiku, no key needed), intel rules, comment insights, the keyword-file check and all reference examples |

Settings are in `../config.py` under *Analysis*: languages, confidence threshold, video scenes, Whisper model, Haiku model, days, report period.

# Features — what each one does, why it exists, and how it's proven

One page for reviewing the system. Each feature states **what** it does, **why** it's built this way rather than another way, its **purpose** for the business, and **how it's proven**. The linked documents hold the detail.

---

## The objective

Usable data on what five UAE banks publish on Instagram and what customers say about them: complete enough to rely on, and free of noise. Every feature below serves one of those two aims.

## Collecting

### Two collectors
- **What:** Meta's official API (`4- module 1`) and a logged-in browser (`5- module 2`) run together and write to one database.
- **Why:** the API is the most reliable source but leaves out stories, comment text, reposts and many video files. The browser provides those, and takes over a bank the API fails on.
- **Purpose:** complete data from the most reliable source available for each field.
- **Proven by:** `test_graph_api.py`, including a simulated API failure (`--simulate-api-failure`). Meta refused API access between 2026-11-03 and 2026-11-04, and the browser collected everything meanwhile, which showed this fallback working on live data ([Runbook](1-%20RUNBOOK.md)).

### Stories
- **What:** each bank's active stories, their files, links, mentions and hashtags, collected first in every browser run.
- **Why first:** stories disappear after 24 hours, while everything else can wait.
- **Purpose:** what banks promote short-term, which leaves no other record.
- **Proven by:** every story stored has its file and its dates. Stories that expire between two runs can't be recovered, which is why the daily run retries until it succeeds.

### Search by bank name, in English and Arabic
- **What:** each bank is searched by hashtag, English name and Arabic name, one search per run in turn, plus its Tagged tab every run.
- **Why:** a hashtag only finds people who used it. Customers often just write the bank's name. Taking turns keeps the Instagram visits per run low.
- **Purpose:** what people say about a bank without tagging it.
- **Proven by:** the first test of the name searches found 310 posts about the banks that hashtag search had not reached.

### Comments, on the banks' posts and on posts by others
- **What:** comment text and replies from the banks' own posts, and from posts by others about a bank, each comment recording why it was kept.
- **Why:** comments are where customers actually speak. Instagram has no comment search, so a comment can only be read by opening its post.
- **Purpose:** customer questions, complaints and opinions, including those not addressed to the bank.
- **Proven by:** `test_offline.py`; a live run on 2026-11-04. Posts with too many comments are sampled (200 per post), real comments first.

## Keeping noise out

### Noise rules while collecting
- **What:** fixed rules in `1- collection_rules.yaml` decide whether a post counts. The name must appear in a way that means the bank: a common name like "Adib" needs a banking or UAE word, "FAB" must be in capitals with a banking word, and a photo tag alone needs a banking word. Job adverts, trading adverts, places ("near ADCB metro"), other meanings of a name and other countries are rejected. Posts over 12 months old are not collected.
- **Why rules first:** instant, free of any outside service, editable without code, and every decision can be explained. The log counts what each rule rejects, so a rule that rejects too much shows up.
- **Purpose:** the obvious noise never enters the database.
- **Proven by:** replayed on all stored search results before going live; hand-checked real cases in `6- analysis/4- check_examples.yaml`, re-run with the tests.

### Relevance check by Haiku
- **What:** Haiku reads each remaining post and each comment on a post by others, and answers one question: is this really about the bank? A post naming a bank only in passing goes to `mentions_not_about` with the reason. A comment that says nothing about the bank or banking is marked and shown nowhere.
- **Why:** rules can match words but can't judge meaning. A shop "behind ADIB", a share sale listing its receiving banks and a prayer under a bank post all pass any word rule.
- **Purpose:** what reaches Excel, reports and translations is about the bank.
- **Safeguards:** only confirmed posts reach Excel, reports and comment visits. Every decision is in the LLM call log, and the reason is kept for checking.
- **Proven by:** hand checks on 2026-11-04. In random samples of 60 kept posts all were on topic; 60 rejected posts led to a broader prompt that brought 19 back; about 46 of 50 kept comments and about 34 of 35 set-aside comments were judged correct. This is a high-accuracy filter on a judgement call, not a guarantee: expect occasional borderline cases.

## Understanding media

### Text in images, video scenes and speech
- **What:** EasyOCR reads text in images. Each video is broken into scenes whenever the picture or the on-screen text changes, each with a screenshot and a description. Whisper turns what is said in post videos into text.
- **Why local tools:** no data leaves the machine for this step, and reading thousands of frames through an outside service would be slow. Scene changes are detected rather than taken at fixed intervals because offers often appear as new text on the same background.
- **Why no speech on stories:** speech-to-text is the slow part of a video and stories are most of the videos. Stories keep their scenes and on-screen text (`READ_STORY_SPEECH`).
- **Purpose:** offers and messages often appear only inside the picture or video.
- **Proven by:** `test_analysis.py`; fixed rules for files that can't be read, music mistaken for speech and videos with no sound.

### Picture and video details
- **What:** people tagged, place, music, video length, size and Instagram's picture descriptions, in `posts.extras` and in the metadata of every text row.
- **Why:** Instagram sends these with the post, and they show partners and creative choices.
- **Purpose:** context for each post, available wherever its text appears. Instagram sends some of these only on some posts.

### Catching up on gaps
- **What:** media and comments missed since the first run, and the 14 days of history it collected, stay due until read. Each run works newest first, with limits on visits and reading time.
- **Why:** a missed day should cost a delay, not data. The limits keep each run short, and the rest carries over.
- **Purpose:** no holes in the period the crawler is responsible for, without reaching back through a bank's whole history.

## Text and translation

### English and Arabic tables
- **What:** `text_en` and `text_ar` hold every piece of text in each language, one row per piece, with a full snapshot per run. Each row states where its text comes from: as written, the bank's own version, or translated.
- **Why Haiku:** local translation is weak on Gulf Arabic and banking terms. A glossary fixes known terms, and a hard rule rejects a translation that drops text or stays in the wrong language.
- **Why snapshots:** the numbers beside each text are as they stood at that run, so history is preserved.
- **Purpose:** one searchable text base in both languages.
- **Proven by:** `test_analysis.py`; a review sheet (`--review`) for an Arabic speaker to mark. Their marks decide whether Haiku stays.

### Metadata beside the text
- **What:** every text row carries its link, numbers at that run and its stored image, video or screenshot. Excel shows these as plain columns and click-through links.
- **Why:** a reader must be able to go from any sentence to its source in one click.
- **Purpose:** every finding can be traced to its evidence.

## Trust and control

### Deduplication
- **What:** every table has a key built from Instagram's own IDs, and the database itself refuses a second row. Reposts are kept but linked, so reports count them once.
- **Why the database:** code can have bugs; a unique key can't be bypassed. Writes are atomic, so two collectors can't race.
- **Purpose:** every number can be trusted, however often data is collected.
- **Proven by:** a data check after every run, and tests with two collectors writing at once. Full explanation: [5- DEDUPLICATION.md](5-%20DEDUPLICATION.md).

### Masking personal numbers
- **What:** IBANs, Emirates IDs, phone, card and account numbers are masked before text is stored in the text tables, sent to the LLM, written to the LLM log or exported (`pipeline/privacy.py`).
- **Why before sending:** a number never sent can't leak. Card numbers are checked with the Luhn test so ordinary long numbers aren't masked by mistake.
- **Purpose:** customers' personal data stays out of outside services and everyday files.
- **Limits:** the collected tables keep the original text; names and usernames aren't masked ([Known limitations](2-%20KNOWN_LIMITATIONS.md); legal review: [roadmap 1.4](4-%20PRODUCTION_ROADMAP.md)).
- **Proven by:** on 2026-11-04, re-running the masking over every stored text and LLM row found no personal number left.

### LLM call log
- **What:** table `llm_calls`, and the Excel sheet **LLM calls**: one row per call with a unique ID, input, output, model, tokens, cost and status, including failed and rejected calls.
- **Why:** anything sent to an outside service must be traceable.
- **Purpose:** audit of what was sent and received, usage per run, and evidence for any translation or relevance decision.
- **Proven by:** IDs unique across all calls; the recorded total matches a recalculation from the tokens.

### Data check
- **What:** after every run, `pipeline/integrity.py` confirms no key is stored twice and no row has lost its parent.
- **Why:** a problem should surface in the run where it appears.
- **Purpose:** the team finds out from the system, not from a wrong report.

### Intel and reports by rules
- **What:** campaign type, products, offers, calls to action, segments and comment insights by keyword rules in `2- label_rules.yaml`, plus a report per bank and a cross-bank overview.
- **Why rules:** seconds per run, editable by non-coders, each result shows which words matched, and a change re-labels past posts without collecting again.
- **Purpose:** structured intelligence an analyst can check.
- **Proven by:** hand-checked examples, re-run with the tests.

## Running every day

### The daily run
- **What:** `3- main.py --schedule` registers the run with the operating system. It starts at 09:00 UAE and tries every hour until that day's run has finished.
- **Why hourly:** a machine that was off, a restart in the middle of a run, or a crash then costs an hour rather than a day. `--if-due` does nothing once the day's run is done.
- **Safeguards:**
  - one run at a time, with a lock the operating system releases if a run dies;
  - the machine wakes for the run and stays awake during it;
  - a step that hangs is stopped;
  - 3 crashes in a day stop that day's attempts and alert the team;
  - a login check is never retried until the next day;
  - a database backup after every run;
  - `--status` shows the state at any time.
- **Limits:** a machine that stays off all day can't run, and stories that expire meanwhile are lost. The team is told about a gap of over 26 hours, and `HEARTBEAT_URL` lets an outside monitor report a machine that is off.
- **Purpose:** the data has no gaps, without anyone having to remember.
- **Proven by:** `test_offline.py` simulates each case. On 2026-11-04 both tasks were registered with Windows Task Scheduler and fired: during a run in progress the task stopped cleanly, and with the day's run done it exited at once.

### One Excel file
- **What:** `8- data/instagram_data.xlsx`, rewritten at the end of every run, with ten sheets.
- **Why:** readers shouldn't need the database to use the data.
- **Purpose:** everything in one click.

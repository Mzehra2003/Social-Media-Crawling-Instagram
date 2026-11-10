# Features — what each one does, why it exists, and how it's proven

One page for reviewing the system. Each feature states **what** it does, **why** it's built this way rather than another way, its **purpose** for the business, and **how it's proven**. The linked documents hold the detail. Moving it to a new machine: [8- HANDOVER.md](8-%20HANDOVER.md).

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

### Comments, on the banks' posts and on posts by others
- **What:** comment text and replies from the banks' own posts, and from posts by others about a bank, each comment recording why it was kept.
- **Why:** comments are where customers actually speak. Which comments are kept on posts by others: [Keyword search, step 4](#step-4-customer-replies-on-those-posts).
- **Purpose:** customer questions, complaints and opinions, including those not addressed to the bank.
- **Proven by:** `test_offline.py`; a live run on 2026-11-04. Posts with too many comments are sampled (200 per post), real comments first.

## Keyword search: what people say about a bank

**Purpose:** find posts that name a bank with or without tagging it, and the customer replies under them, without letting noise in. A name search alone is noisy: "Adib" is also a first name, ADCB is also a metro station, and "fab" is an everyday word. Each post therefore passes the steps below in order, and each step handles what the one before can't.

**Where it lives:** the words in `1- collection_rules.yaml` (editable without code), the rules in `pipeline/mention_filter.py`, the searches in `ig_browser.py`, the check by Haiku in `2- text_tables.py`.

### Step 1: finding posts

| Component | What it does | Why |
|---|---|---|
| Three search terms per bank | A hashtag, the English name and the Arabic name | A hashtag only finds people who used it. Customers often just write the name, and many write in Arabic. Instagram has no search by @name. |
| One term per run, in turn | Each bank's three terms take turns, so each returns every 3 days | Keeps Instagram visits low and leaves room in the limit of 50 visits per run for comments |
| Tagged tab, every run | Opens the bank's Tagged tab | Finds people who tag the bank in the picture, which a text search can miss |
| Every post checked against all five banks | A post is saved once per bank it is about | A post found while searching one bank can be about another |

### Step 2: fixed rules, before anything is saved

| Component | What it does | Why |
|---|---|---|
| The bank's own accounts | Never counted, including its country accounts | This data is what others say, not what the bank publishes |
| 12-month limit | Older posts are left out. A page with no date gets it from the post's shortcode | Searches return old posts, and the crawler's job is current activity |
| Reject list | Job adverts, trading adverts, places ("near ADCB metro") and other meanings of a name are out, even when the bank is named | These name a bank without being about it, and their wording is reliable enough for a fixed rule |
| Other countries | Out unless a UAE word also appears. The bank's own name doesn't count as one, so "Emirates NBD" alone doesn't pass | The scope is the banks' UAE business |
| Careful text matching | Whole words, plurals, Arabic spelling variants and fancy letters (𝐀𝐃𝐈𝐁) | One spelling covers the others, and "مصر" (Egypt) doesn't match inside "مصرف" (bank) |
| Name rules | Decide whether what's left counts (table below) | The more ambiguous the name, the more evidence is required |

| The post has | It counts when | Why |
|---|---|---|
| The full name ("Emirates NBD", "بنك المشرق") or an @mention of the bank | Always | Means only the bank |
| A name that is also a first name ("Adib") | With a banking or UAE word, or a tag of the bank | "Happy birthday Adib" isn't about a bank |
| A name that is also an everyday word ("FAB") | In capitals, with a banking word or a tag of the bank | "fab dress" isn't about a bank |
| The name only in hashtags | With a banking word | #adcb on a metro photo isn't about the bank |
| Only a photo tag, co-author credit or a place on the Tagged tab | With a banking word | Often a sponsor's logo on a sports result |

Rules come first because they are instant, need no outside service, and every decision can be explained. The collection log counts what each rule leaves out, so a rule that rejects too much shows up.

### Step 3: relevance check by Haiku

- **What:** Haiku reads each post that passed the rules and answers one question: is this really about the bank? Its own products, service, results, leaders, staff and events, and customers' experiences, count. A name used as a landmark, or a list of banks in a post about something else, doesn't.
- **Why:** rules match words but can't judge meaning. In the first hand check, about 1 in 4 name-search results named a bank only in passing.
- **Safeguards:** only confirmed posts reach Excel, reports, translation and comment visits. A rejected post goes to `mentions_not_about` with the reason, so the decision can be checked, and isn't saved again. If there's no usable answer, the post is asked about again next run. Personal numbers are masked before sending, and every call is in the LLM call log.

### Step 4: customer replies on those posts

- **What:** Instagram has no comment search, so comments can only be read by opening a post. Confirmed posts get a share of each run's visits (15). A comment is kept if it tags or names the bank, replies in a kept thread, or is a real comment on a post about that bank alone. Adverts and empty praise are out. Each row records why it was kept (`kept_because`).
- **Why "that bank alone":** on a post naming two banks, a general comment can't be assigned to either, so it needs to name the bank.
- **Then Haiku:** rules let prayers, jokes and chat through, so Haiku checks each comment. Only those saying something about the bank or banking are shown (`relevant` = 1). The rest stay stored, with the reason, and appear nowhere.

### Results and proof

- **On 2026-11-04:** 459 confirmed posts (430 from searches, 29 from Tagged tabs) and 193 set aside; 276 comments checked, with 94 kept and 182 set aside. Comment visits to posts by others continue through the daily runs. A post naming two banks counts once per bank.
- **Coverage:** the first test of the name searches found 310 posts about the banks that hashtag search had not reached.
- **Rules:** replayed on all stored search results before going live. 27 hand-checked real posts in `6- analysis/4- check_examples.yaml`, 13 of them noise, are re-run with the tests.
- **Haiku, by hand on 2026-11-04:** in a sample of 60 kept posts all were on topic. A sample of 60 rejected posts showed about 7 were too strict, which led to a broader prompt that brought back 19 posts. About 46 of 50 kept comments and about 34 of 35 set-aside comments were judged correct.
- **Run of 2026-11-05:** 54 confirmed and 30 set aside. All 30 were read by hand: nearly all were right (other countries, shop adverts, lists of banks). Sponsored events were the borderline case, with a post about an ADIB Cup match set aside while another about its fixtures was kept.
- **Limits:** relevance is a judgement call, so expect occasional borderline cases. Instagram's search shows top posts rather than every post, so this is a strong sample rather than a full count. A bank named only inside a picture or video isn't recognised ([Known limitations](2-%20KNOWN_LIMITATIONS.md#5-posts-by-others)).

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
- **Proven by:** `test_offline.py`, on a post carrying each of these.

### Catching up on gaps
- **What:** media and comments missed since the first run, and the 14 days of history it collected, stay due until read. Each run works newest first, with limits on visits and reading time.
- **Why:** a missed day should cost a delay, not data. The limits keep each run short, and the rest carries over.
- **Purpose:** no holes in the period the crawler is responsible for, without reaching back through a bank's whole history.
- **Proven by:** `test_offline.py` (what is due, in what order, back to the first run only). On 2026-11-04 every image and video since the first run was read, with none failed.

## Text and translation

### English and Arabic tables
- **What:** `text_en` and `text_ar` hold every piece of text in each language, one row per piece, with a snapshot per run of everything that run saw. Excel shows the latest version of every piece, and the database keeps every snapshot. Each row states where its text comes from: as written, the bank's own version, or translated.
- **Why Haiku:** local translation is weak on Gulf Arabic and banking terms. A glossary fixes known terms, and a hard rule rejects a translation that drops text or stays in the wrong language. The next try is told what was wrong, and a text rejected 10 times stays waiting instead of being sent again.
- **Why snapshots:** the numbers beside each text are as they stood at that run, so history is preserved.
- **Purpose:** one searchable text base in both languages.
- **Proven by:** `test_analysis.py`; a review sheet (`--review`) for an Arabic speaker to mark. Their marks decide whether Haiku stays. In the run of 2026-11-05, every row had its English and 2,159 of 2,174 had their Arabic. Telling the next try what was wrong then translated 15 of the 19 texts still waiting, on a copy of the database.

### Metadata beside the text
- **What:** every text row carries its link, numbers at that run and its stored image, video or screenshot. Excel shows these as plain columns and click-through links.
- **Why:** a reader must be able to go from any sentence to its source in one click.
- **Purpose:** every finding can be traced to its evidence.
- **Proven by:** a check on 2026-11-04 of the metadata of every text row: no problems, and all 2,513 files named exist.

## Trust and control

### Deduplication
- **What:** every table has a key built from Instagram's own IDs, and the database itself refuses a second row. Reposts are kept but linked, so reports count them once. Records identical in everything but their ID are reduced to one after collecting.
- **Why the database:** code can have bugs; a unique key can't be bypassed. Writes are atomic, so two collectors can't race.
- **Why not more:** two posts with the same numbers or labels are still two posts, and one row per piece per run is the design of the text tables. Removing only exact repeats loses nothing.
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

### One standard for every run
- **What:** every stage is treated the same way. Each has a time limit, and its result is reported in the run summary (`8- data/logs/summary_<date>.log`). Collection tasks are also recorded one row each in the `runs` table. A stage after collecting gets one more try at once, and if it still fails the team is told and the run carries on. A day is finished only when every bank's posts and stories have been collected.
- **Why:** a stage that failed silently would look like a good run. Stories that failed at 09:00 would expire before the next day's run, so the hourly retry applies until they arrive, up to 3 attempts.
- **Purpose:** one predictable behaviour whatever goes wrong, without changing code for each new failure.
- **How each kind of failure is handled:**

| What happens | What the system does |
|---|---|
| A stage crashes or hangs | Stopped at its time limit, tried again once, reported. The error is kept in `8- data/logs/crash_<date>.log` |
| Posts or stories don't arrive | The day stays open, and the hourly task collects only what's missing, up to 3 attempts |
| The text tables fail | The next run reads back to the same point, so no day's text is skipped |
| A login check, or Meta refusing access | Reported, and not repeated: a person must act. The browser covers what it can |
| A connection drops, or Meta reports a temporary error | Up to 3 tries, then the browser covers that bank |
| One item comes back empty: no stories up, nothing new found, no comments shown | Normal, not a failure. Posts where Instagram counts comments but shows none are counted in the run summary and visited again, up to 3 visits |
| Instagram changes what it sends | The run audit reports a whole kind of data missing. The raw responses are kept for comparison |
| A post is deleted or hidden | Recorded as no longer available, and not visited again. What's stored stays |
| A video can't be fetched | Tried while the post is under 14 days old |
| An image or video hangs or crashes the reader | Counted before reading, and given up on after 3 tries, so the others carry on |
| A download or save is interrupted | Files are replaced in one step, so half a file can't pass as a whole one |
| A run dies and leaves its browser open | Closed at the start of the next run |
| Excel has the file open | A dated copy is saved beside it, and the audit reports it |
| Text Excel can't hold | Characters it can't store are dropped, long text is cut at its limit of 32,767 characters, and a comment like `=)` stays text |
| Disk space is low, or Meta's token is about to expire | Reported before the run, at under 5 GB or 14 days |

- **Limits:** a change by Instagram can still need the collector updated, and a new kind of failure can still appear. The aim is that it's reported on the day by name, with the evidence kept, and doesn't lose stored data.
- **Proven by:** `test_offline.py` and `test_analysis.py` cover each row above that doesn't need a live failure, including a step that fails once, a step that fails twice, failed stories, and a check that crashes. Live on 2026-11-10: after a weekend of interrupted runs, the hourly task finished the day at its second attempt, with every stage through and 0 problems found by the audit.

### Run audit
- **What:** at the end of every run, and any time with `3- main.py --audit`, `pipeline/audit.py` checks the results. It covers whether a whole kind of data went missing, this run's text rows, their metadata and files, personal numbers, translations waiting, downloads, media reading, Haiku's answers and calls, intel, reports and Excel.
- **Why:** the same questions need answering after every run, so the system answers them itself, the same way each time.
- **Purpose:** what needs attention appears in the run summary and the alert. Nobody has to go looking.
- **Proven by:** `test_offline.py`; run on the live data of 2026-11-05 with 0 problems, and at the end of the runs of 2026-11-06 and 2026-11-10, also with 0. On 2026-11-10 an independent check agreed: no failed tasks, every raw file compressed, every image and video in range read, 0 personal numbers in the text rows.

### Data check
- **What:** after every run, `pipeline/integrity.py` confirms no key is stored twice and no row has lost its parent, and reports what repeats in the content.
- **Why:** a problem should surface in the run where it appears.
- **Purpose:** the team finds out from the system, not from a wrong report.
- **Proven by:** `test_offline.py`, which plants a loose row and expects it reported; clean across all 14 tables on 2026-11-04.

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
  - `--status` shows the state at any time;
  - the run summary records how long the run and each stage took.
- **Limits:** a machine that stays off all day can't run, and stories that expire meanwhile are lost. The team is told about a gap of over 26 hours, and `HEARTBEAT_URL` lets an outside monitor report a machine that is off.
- **Purpose:** the data has no gaps, without anyone having to remember.
- **Proven by:** `test_offline.py` simulates each case. On 2026-11-04 both tasks were registered with Windows Task Scheduler and fired: during a run in progress the task stopped cleanly, and with the day's run done it exited at once. On 2026-11-05 the schedule started the first run by itself at 09:00 UAE, and it went through the whole pipeline in 96 minutes.

### One Excel file
- **What:** `8- data/instagram_data.xlsx`, rewritten at the end of every run, with ten sheets. The text sheets hold the latest version of every piece, so a retried or quiet run can't shorten them. Posts and comments since set aside by the relevance check aren't shown.
- **Why:** readers shouldn't need the database to use the data.
- **Purpose:** everything in one click.
- **Proven by:** when the export was split into one function per sheet, every cell was compared before and after. Only one intended line of the guide differed.

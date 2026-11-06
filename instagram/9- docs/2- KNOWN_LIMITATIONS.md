# Known Limitations

What each collector can and can't get (and why there are two), and the limits of the analysis.

---

## What each collector provides

Meta's official API (Module 1) is the most reliable source, but it **deliberately leaves things out**. The browser (Module 2) fills exactly those holes. Rule: **API wherever it can, browser only where it can't.**

| Data | Module 1 — API | Module 2 — Browser | Used from |
|---|---|---|---|
| Posts, reels, carousels: caption, time, likes, comment count | ✅ | ✅ | API (browser as backup) |
| **Views** (reels/videos) | ✅ | ❌ | API only |
| **Reposts** | ❌ | ✅ | Browser only |
| **Comment text**, usernames, the bank's replies | ❌ Meta refuses the field for other accounts | ✅ | Browser only (§ 4) |
| **Video files with licensed music** | ❌ withheld (§ 1) | ✅ | Browser |
| **Stories** + their links, mentions, hashtags | ❌ | ✅ | Browser only (§ 2) |
| Age-gated accounts | ❌ | ✅ | Browser only |
| **Posts by others** (that tag or name a bank) | ❌ needs Meta's app review | ✅ | Browser only (§ 5) |
| Shares, saves, story views, reach | ❌ | ❌ | **Not public** for other accounts |
| People tagged, music, location, video length, size | ❌ / partly | ✅ | Browser (`posts.extras`), when Instagram sends them |

---

## 1. Meta withholds many video files

For videos with **licensed or Instagram-library music** (very common in bank reels), copyright-flagged videos, and reels with downloads turned off, Meta's API returns the post but **not the video file**. The crawler marks those videos `missing`, and the browser downloads them in the same run. A video already downloaded is never discarded. So the browser is **essential** for complete video data, not optional.

**Observed (first combined run, 2026-10-26):**

| Bank | Latest posts (API) | Videos withheld | Recovered by browser |
|---|---|---|---|
| ADIB | 25 | 3 | 3 |
| Emirates NBD | 25 | 11 | 11 |
| FAB | 25 | 13 | 13 |
| Mashreq | 25 | 7 | 7 |
| ADCB | 25 | 0 | — |
| **Total** | **125** | **34 (27%)** | **34 — none missing** |

## 2. Stories

- The API has no stories; they come only from the browser.
- Stories **expire after 24 hours**, so the crawler must run **at least once a day** (twice is safest).
- The bank can see the crawler's account in its story-viewer list. That's unavoidable when collecting stories.

## 3. Browser risks

- Automated browsing is **against Instagram's terms**, so the account can be challenged or restricted. The browser is kept to the minimum: a visit cap per run, random pauses, and it stops at any login check rather than trying to get past it.
- **Confirmation requests:** on 2026-11-04 Meta asked the account holder to confirm their identity because it had detected unusual activity. After confirming, API access returned. The cause wasn't stated; that day also had more browser visits than usual, while filling gaps. Catch-up work therefore stays within the normal limit of 50 visits per run.
- **Instagram can change what it sends.** The run audit reports a whole kind of data going missing, on the day, and the raw responses are kept for comparison. The collector may then need updating.
- **The browser's language must stay English:** the words "this page isn't available" and "load more comments" are read in English.
- By default it needs a visible browser window. Servers without a screen need `HEADLESS = True`, which Instagram treats with more suspicion.

## 4. Comments

- **One browser visit per post**, at 2 days old and again at 7 days, up to 200 comments per post (the bank's own replies are always kept, and real comments go ahead of ones that only tag a friend). Giveaway posts with thousands of comments are therefore sampled.
- After a gap or on a first run, more posts are due than one run's visit limit allows, so **the rest carries over** to the next run. Posts older than the first run, and the 14 days of history it collected, are not visited.
- **Instagram's format can change.** On 2026-11-04 it renamed the block holding comments; the visits were reported as failed under **Needs attention**, and the collector now reads both names. A format change shows across a whole run, which the run audit reports.
- **Instagram counts comments it doesn't show**, such as hidden ones: a post can show 3 comments and return none. That isn't a failure. The post is visited again, up to 3 visits. The run summary counts these posts (`Comments not shown by Instagram`), and they aren't an alert, since nobody can act on them.
- **Comment visits take time to catch up.** Each run allows 50 page visits in all, and about 30 went to comments on 2026-11-05. About 60 posts were due after that run, and new posts join them daily. The newest posts are visited first.
- **The same person can repeat a comment**, such as a contest entry written several times. Each is a separate comment with its own time, so all count: 156 such repeats on 2026-11-05.
- **Instagram has no comment search.** A comment that tags or names a bank can only be found on a post the crawler opens: the bank's own posts and the posts by others it has collected. A comment on any other post isn't reachable.
- Stored **with usernames** (personal data), to be filtered or anonymised later if required (see [4- PRODUCTION_ROADMAP.md](4-%20PRODUCTION_ROADMAP.md)).

## 5. Posts by others

- Meta's API only allows hashtag search and tagged posts for other accounts after an **app review** ("Instagram Public Content Access"), so the browser collects them.
- Instagram's search shows **top posts**, not every post, and the bank's Tagged tab shows what the bank lets appear there. So these are a sample of what people say, not a complete count.
- Posts by others are limited to the last 12 months.
- Noise is filtered in two steps. Fixed rules, while collecting, take out job adverts, places ("near ADCB metro"), other meanings of a name, trading adverts and the banks' business in other countries. Haiku then confirms each remaining post is about the bank; those naming it only in passing go to `mentions_not_about` with the reason. Comments on these posts get the same check. Without an Anthropic key, nothing is confirmed, so posts and comments by others aren't shown until there is one.
- **Hand check on 2026-11-04:** in random samples of 60 kept and 60 rejected posts, none of the kept ones was off-topic, and about 7 rejected ones were too strict, which led to a broader prompt that brought back 19 posts out of 199. In samples of comments, about 46 of 50 kept and about 34 of 35 set aside were judged correct. This is a judgement call, so occasional borderline cases remain. A post with no text, or a post that names a bank only inside its picture or video, can't be recognised, because the images and videos of posts by others aren't stored or read.

## 6. Engagement

- Numbers are tracked for **14 days** after posting (`ENGAGEMENT_TRACK_DAYS`); the last reading is kept as final.
- **Views** exist only for reels and videos.
- **Reposts:** Instagram sends the field empty when there are none, which is stored as 0. A blank means the browser hasn't seen the post yet.

## 7. Analysis

- **Text in images and videos** is read with OCR (Arabic + English). Decorative graphics produce misreads, so low-confidence lines are kept out of the stored text but saved for checking.
- **Translations:** a text that keeps failing the hard rule stays without its second language after 10 rejections. These are mostly lists of company names or misread image text. The run log counts what is waiting.
- **Video scenes:** at most 15 moments are read per video, spread across the whole video, so very busy videos can have more scenes than are captured. Reading is slow on a laptop: about 4 to 13 minutes per video including speech, and a laptop that sleeps pauses it, so a first run over many videos takes hours. Reading stops after 2 hours per run, newest first, and the rest carries over.
- **Speech on stories isn't read** (`READ_STORY_SPEECH` in `config.py`): something said only in a story isn't captured; its scenes and on-screen text are.
- **Speech-to-text** (Whisper `small`, local) works well on English and formal Arabic, but is rough on **Gulf dialect** and on English terms inside Arabic speech (e.g. "Budgeting Tool" heard as "Pudgeting Tool"). In the first 69 videos, 25 had speech. A bigger model (`WHISPER_MODEL` in `config.py`) is more accurate but slower. Music-only videos, videos with no sound track, filler words Whisper "hears" in music and unclear-language noise are stored as no speech, by fixed rules (see [6- analysis/1- README.md](../6-%20analysis/1-%20README.md)). A file that can't be read is marked `unreadable` with the reason instead of stopping the run.
- **Translation and scene descriptions** use Claude Haiku (first attempt). Machine translation can miss nuance, slang and banking terms (Islamic "covered card" vs "secured card"): a glossary in `2- label_rules.yaml` fixes known terms, and a review sheet (`2- text_tables.py --review`) measures quality. Every row records where its text comes from (`text_origin`, `translation_model`), and the original is always kept in the other table. Without an API key, translations wait (empty) until a run with a key.
- **Masking covers text, not pictures.** Personal numbers are masked in all text, but video screenshots go to the LLM as images. These are frames from the banks' public videos; numbers the LLM reads off them are masked in what is stored. Masking follows fixed number patterns, so it also masks a bank's own public phone number in the text tables (the collected data keeps it), and it doesn't mask names or usernames ([roadmap 1.4](4-%20PRODUCTION_ROADMAP.md#1-decisions-and-accounts-the-company)).
- **Language is told apart by alphabet:** Arabic script = Arabic, Latin letters = English. A comment in another Latin-alphabet language (e.g. Portuguese) is stored as "English" and isn't translated into English, only into Arabic.
- **Intel and comment insights use keyword rules, not AI.** They only see words that are in [`2- label_rules.yaml`](../2-%20label_rules.yaml). On 2026-11-05, **95%** of posts and stories got a campaign type; the rest have no usable words (logo-only stories, slogans). Quality is measured every run against hand-checked examples (see [6- analysis/1- README.md](../6-%20analysis/1-%20README.md)).
- **Reports are facts, not conclusions.** The SWOT section lists signals for an analyst to judge.

## 8. Prototype setup

- **API token:** lasts 60 days (expiry and renewal: [Module 1 SETUP.md](../4-%20module%201-%20Business%20Discovery/2-%20SETUP.md#token-expiry-and-renewal)). The crawler reports it 14 days ahead. When it expires, the browser collects everything except views until it's renewed.
- **One Instagram account** is used by both modules. If Instagram restricts it because of the browser, both stop. Production fix: [PRODUCTION_ROADMAP.md § 1](4-%20PRODUCTION_ROADMAP.md#1-decisions-and-accounts-the-company).
- **History:** a bank's first run goes back 14 days. Story highlights and follower lists aren't collected.

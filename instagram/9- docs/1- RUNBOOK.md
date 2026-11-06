# Runbook — running the Instagram crawler

Day-to-day operation: what to run, what the output means, and what to do when something goes wrong.
Setup comes first: [Module 1 SETUP.md](../4-%20module%201-%20Business%20Discovery/2-%20SETUP.md) and [Module 2 SETUP.md](../5-%20module%202-%20Browser/2-%20SETUP.md). On a new machine, read [8- HANDOVER.md](8-%20HANDOVER.md) first.

---

## The daily command
From the repo root:
```
python "instagram/3- main.py"
```
**Run it at least once a day.** Stories disappear 24 hours after posting, so runs more than 24 hours apart can miss stories. Twice a day is safest. To make it run by itself, see [The daily run](#the-daily-run).

### What happens
```mermaid
flowchart TD
    A["python instagram/3- main.py"] --> M1
    A --> M2
    subgraph together [Both at the same time]
        M1["Module 1 — API<br/>posts, likes, comment counts, views<br/>(last 14 days, every bank)"]
        M2["Module 2 — Browser<br/>1. login check<br/>2. stories<br/>3. profiles: reposts (+ backup for the API)<br/>4. missing videos<br/>5. posts by others<br/>6. comment text + bank replies"]
    end
    M1 --> X{Anything only known<br/>after the API finished?}
    M2 --> X
    X -->|withheld videos /<br/>API failed for a bank| P["Short browser pass<br/>(--after-api)"]
    X -->|no| S
    P --> S[Run summary]
    S --> R["Analysis 1: images, video<br/>scenes + speech → media_text"]
    R --> T["Analysis 2: English + Arabic<br/>→ text_en, text_ar"]
    T --> I["Analysis 3: intel +<br/>comment insights (seconds)"]
    I --> B["Analysis 4: per-bank reports<br/>8- data/reports/&lt;date&gt;/"]
    B --> Z["Data check, Excel, run audit,<br/>then a database backup"]
```
- **Module 1 and Module 2 run at the same time.** Without an API token, only the browser runs and it collects everything.
- Each run **re-reads every post from the last 14 days**, so likes, comment counts, views and reposts are tracked over time (every reading is kept), and continues until it reaches posts already saved, so a skipped day loses nothing.
- **Comment text** is collected when a post is 2 days old and again at 7 days. Posts missed since the first run (a failed visit, a gap between runs) stay due as a backlog, busiest first. Each run works through as many as the browser's visit limit allows and **the rest carries over** to the next run.
- **Posts by others** (that tag or name a bank) are searched by hashtag, English name and Arabic name, one search per bank per run in turn, plus the bank's Tagged tab. Only posts from the last 12 months that pass the noise rules are saved, and Haiku confirms each one is really about the bank.
- **Comments on posts by others** use 15 of the 50 visits per run. A comment is collected if it tags or names the bank, replies in such a thread, or is a real comment on a post about only that bank (`kept_because`). Haiku then checks each one, and only those saying something about the bank or banking are shown.
- **Images and videos** are read newest first, up to 2 hours per run (`ANALYSIS_MAX_HOURS`); the rest carries over. This covers posts since the first run, and the 14 days of history that run collected, so a gap between runs is filled.
- If the API fails for a bank, the browser covers that bank **in the same run**.
- A bank collected successfully in the last 2 hours is skipped, so running twice by accident does nothing.
- On 2026-11-05 collection took **24 minutes** and the whole run **96 minutes** on a laptop. Each run's times are in its summary.

After the summary come the four analysis steps (`6- analysis/3- code/`, in file order):
1. **Images and videos:** text inside new images; new videos broken into scenes and their speech transcribed. About 4–13 minutes per new video on a laptop, so **about 30–60 minutes on a normal day** (skipped if EasyOCR isn't installed).
2. **English + Arabic text tables:** this run's text in `text_en` and `text_ar`; Claude Haiku translates (skipped without `ANTHROPIC_API_KEY` in `instagram/.env`).
3. **Intel** and **comment insights** rebuilt for every post (seconds).
4. **Per-bank reports** (seconds).

A step that fails is tried again at once. If it fails again, the run reports it and carries on. Then come the data check, the Excel file and the run audit.

See [6- analysis/1- README.md](../6-%20analysis/1-%20README.md).

### The run summary
Every run ends with one line per bank, also saved to `8- data/logs/summary_<date>.log`:
```
Bank                       API         Browser     Stories   Comments   Mentions  New posts  New stories  Result
Abu Dhabi Islamic Bank     50 items    36 items    6 items   13 (4p)    53 items  3          4            OK
Emirates NBD               75 items    60 items    8 items   25 (8p)    24 items  5          8            OK
Abu Dhabi Commercial Bank  FAILED      24 items    0 items   —          37 items  2          0            OK (browser covered for API)
Needs attention:
  • Abu Dhabi Commercial Bank: API failed (...) — browser covered it; check if it repeats
```
- **API / Browser** = posts read by each collector (new and re-read)
- **Mentions** = candidate posts by others found (fixed rules applied; the analysis then sets aside what names a bank only in passing)
- **Comments** = comments collected (posts visited). The line `Comments not shown by Instagram` below the table counts posts that showed none of the comments Instagram counts
- `—` = not needed this run (e.g. stories already collected within 2 hours, no comments due)
- **New posts / New stories** = items seen for the first time in this run
- **Needs attention** lists anything to look at: API failures, posts not collected, failed stories, videos still missing, login or token problems. Stages after collecting, and the run audit, add theirs to **Needs attention after the analysis**.

### Running parts separately
| Command | Use |
|---|---|
| `python "instagram/4- module 1- Business Discovery/3- code/ig_graph_api.py" --check` | Test the API token only |
| `python "instagram/4- module 1- Business Discovery/3- code/ig_graph_api.py" adcb fab` | API for chosen banks |
| `python "instagram/5- module 2- Browser/3- code/ig_browser.py"` | Browser only (fills gaps) |
| `python "instagram/5- module 2- Browser/3- code/ig_browser.py" --profile adcb` | Force the browser to collect a bank's posts |
| `python "instagram/5- module 2- Browser/3- code/ig_browser.py" --stories adcb` | Force a stories collection |
| `python "instagram/5- module 2- Browser/3- code/ig_browser.py" --mentions adcb` | Force a search for posts by others |
| `python "instagram/5- module 2- Browser/3- code/ig_browser.py" --no-download` | Skip media downloads |
---

## The daily run
Once, on the machine that will run it:
```
python "instagram/3- main.py" --schedule     # registers it with the operating system (--unschedule removes it)
```
- It first checks the machine is ready and says exactly what is missing (packages, the Instagram login, keys).
- It uses Windows Task Scheduler, or cron on Linux and Mac, at `RUN_TIME_UAE` in `config.py` (09:00 UAE by default; the time is converted to the machine's clock).
- **It tries every hour until that day's run has finished** (`--if-due`, which does nothing once it has). A machine that was off, a restart in the middle of a run, or a crash therefore costs an hour, not a day. On Windows the machine also wakes for the 09:00 start and stays awake during the run.
- **The machine can be shut down at any time.** Everything saves as it goes; an interrupted run starts again at the next hourly try once the machine is back on, and carries on from where it stopped.
- A day stays open until every bank's posts and stories have arrived, so a failed collection is tried again the next hour. After 3 attempts in a day it stops for that day and alerts the team. A run stopped by a login check isn't repeated until the next day: Instagram must not see a login check retried.
- `python "instagram/3- main.py" --status` shows whether it is registered, when the last complete run was, and how today's is going.
- `python "instagram/3- main.py" --audit` checks the results of the latest run: see [One standard for every run](7-%20FEATURES.md#one-standard-for-every-run).
- If the last complete run is over 26 hours old, the team is told. **To be told when the machine itself is off**, set `HEARTBEAT_URL` in `instagram/.env` to a monitor such as healthchecks.io, which alerts when the call after each run doesn't arrive.
- **The machine must be on, with its user logged in**, because the browser opens a window. On a server with no screen, set `HEADLESS = True` in `config.py` and test one run first.
- Instagram stories last 24 hours. Runs exactly 24 hours apart can miss a story posted just after the browser visited that bank, if the next visit comes a few minutes later than the day before. To rule that out, schedule a second run from Task Scheduler or cron 12 hours later; the run lock keeps them from overlapping.

---

## Reviewing the data
```
python "instagram/7- export.py"            # everything collected
python "instagram/7- export.py" --days 7   # items posted in the last 7 days
python "instagram/6- analysis/3- code/1- read_media.py"     # read new images, video scenes + speech on its own (normally done by 3- main.py)
python "instagram/6- analysis/3- code/2- text_tables.py"    # English + Arabic text tables for the latest run (fills missing translations)
python "instagram/6- analysis/3- code/2- text_tables.py" --review   # translation review sheet → 8- data/reviews/ (for an Arabic speaker)
python "instagram/6- analysis/3- code/3- extract_intel.py"  # rebuild intel + comment insights, e.g. after editing 2- label_rules.yaml
python "instagram/6- analysis/3- code/4- bank_reports.py" --days 30   # reports for another period
```
Every run of `3- main.py` writes **`instagram/8- data/instagram_data.xlsx`**: always the same file, always the latest (running `7- export.py` by hand rewrites it too). If it's open in Excel at that moment, a dated copy is saved next to it instead. Sheets:
| Sheet | Contents |
|---|---|
| **Summary** | Per bank: posts by type, stories, comments collected, bank replies, newest post, last collection and status |
| **Posts** | One row per post/reel/carousel: UAE time, caption, likes, comments, **views, reposts**, comments collected, bank replies, hashtags, collaborators, Instagram link, media folder link |
| **Stories** | One row per story: posted/expiry time, real campaign links, mentions, hashtags, the post it shares, media folder link |
| *(Posts, intel columns)* | Campaign type, products, offer, call to action, customer segment, valid until, what customers bring up, customer questions, questions answered |
| **Comments** | Every collected comment: post, time, **username, text**, likes, comment or reply, **whether the bank wrote it** |
| **Posts by others** | Posts by other users about each bank (noise filtered out): who posted, when, what they post, products, offer, customer segment, likes, comments, Instagram link |
| **Comments on others' posts** | Comments kept on posts by others: who wrote them, the text, and why each was kept |
| **LLM calls** | Every call to the LLM: unique ID, input, output, model, tokens, cost and status |
| **Engagement history** | Every reading of every post's numbers (likes, comments, views, reposts), to see how each post grew |
| **Text (English)** / **Text (Arabic)** | The latest version of every piece in `text_en` / `text_ar`: every caption, text in an image, video scene, speech, comment and post by others, in that language, with its link, numbers, where the text came from (as written / bank's own version / translated) and a clickable image, video or scene screenshot |

---

## Where things are
| Path | Contents |
|---|---|
| `instagram/8- data/intel.db` | The database (tables: `posts`, `media`, `engagement`, `comments`, `mentions`, `runs`, plus the analysis tables; see [../0- README.md](../0-%20README.md#the-database)) |
| `instagram/8- data/media/<bank>/<shortcode>/` | Images (`image_N.jpg`) and videos (`video_N.mp4`) |
| `instagram/8- data/raw/browser/<bank>/<date>/` | Exactly what Instagram sent to the browser, compressed (`.json.gz`), for debugging and re-parsing |
| `instagram/8- data/logs/api_<date>.log`, `browser_<date>.log`, `analysis_<date>.log` | Run logs |
| `instagram/8- data/logs/summary_<date>.log` | The run summary: what was collected, what needs attention, runtime |
| `instagram/8- data/logs/crash_<date>.log` | The error of any script that crashed |
| `instagram/8- data/logs/*.png` | Screenshots taken when a collection found nothing |
| `instagram/8- data/instagram_data.xlsx` | All the data in one Excel file, rewritten at the end of every run |
| `instagram/8- data/backups/` | A copy of the database after every run; the newest 14 are kept (`BACKUPS_KEPT`). To restore, copy one back as `intel.db`. |

Logs and screenshots older than 90 days are deleted automatically (`LOGS_KEPT_DAYS`); the data itself never is.

---

## Reading the output
| Message | Meaning | Action |
|---|---|---|
| `✅ Token works — connected as @...` | API token OK | — |
| `adcb/api: 25 items` | API returned 25 posts (new ones saved, known ones updated) | — |
| `(N withheld videos → browser will fetch)` | Meta withheld video files, and the browser fetches them in the same run | — (see [2- KNOWN_LIMITATIONS.md](2-%20KNOWN_LIMITATIONS.md)) |
| `caught up and covered the last 14 days — stopping scroll` | Caught up with the last run, and re-read recent posts | — |
| `Comments <post>` → `69 comments (69 new, 1 by the bank)` | Comment text collected for that post | — |
| `Reference examples: 54/54 correct` | The keyword rules still give the hand-checked answers | If below N/N: the log lists what went wrong; fix the keywords (see [6- analysis/1- README.md](../6-%20analysis/1-%20README.md)) |
| `✅ Data check: no duplicates, no loose rows.` | The end of every run: every record is stored exactly once ([5- DEDUPLICATION.md](5-%20DEDUPLICATION.md)) | — |
| `Repeated content: N of N text rows unchanged …` | What repeats in the content this run ([5- DEDUPLICATION.md](5-%20DEDUPLICATION.md)) | A figure far from the usual: look at what changed |
| `Exact repeats removed: N in …` | Records identical in everything but their ID were reduced to one | Normally absent. If it appears often, report it with the log |
| `Run audit: N text rows (…), N problem(s).` | The run checked its own results. Any problems are listed under **Needs attention after the analysis** | Act on the line named |
| `… failed twice (exit code N)` | A stage failed and was tried again at once. The run carried on | See `8- data/logs/`, including `crash_<date>.log` |
| `Meta's token expires in N days` | Reported 14 days ahead | Renew `IG_ACCESS_TOKEN` in `instagram/.env` |
| `Runtime: N min in total (…)` | How long the run and each stage took (2026-11-05: 96 minutes) | A stage far longer than usual: check that stage's log |
| `⚠️ Data check found problems: …` | A duplicate key or a loose row was found; each problem is named | Report it with the log; the data itself is kept |
| `Text tables: N piece(s) saved … translations: N new, N reused, N waiting` | This run's text saved in `text_en` + `text_ar`; "waiting" = no translation yet | If "waiting" and "no ANTHROPIC_API_KEY": add the key (see [6- analysis/2- SETUP.md](../6-%20analysis/2-%20SETUP.md)) |
| `Haiku key rejected` | The Anthropic key in `instagram/.env` is wrong or no longer active | Fix the key in the Anthropic Console; the next run fills in what's missing |
| `2- label_rules.yaml: …` (warning) | The keyword file has an entry likely to cause wrong matches (e.g. an unquoted `off`) | Fix the line the warning names |
| `Visit limit (50) reached — remaining gaps carry over` | The browser's per-run limit was reached (normal after a gap, when many comments are due) | — the rest is done next run |
| `Comments not shown by Instagram: N post(s) …` | Instagram counts comments on these posts but showed none, for example hidden ones. Each is visited again, up to 3 visits | — nothing can be done about it, so it isn't an alert |
| `the post is no longer on Instagram` | The post was deleted or hidden. What's stored stays, and its comments aren't visited again | — |
| `no active stories` | The bank has no story up right now | — |
| `Gaps — stories: [] \| profiles: [] \| missing videos: 0 \| comments due: 0` + `0 page visits` | Nothing left for the browser to do | — |
| `adcb/api failed: ... → browser will cover it` | One bank failed via the API. The browser collects it this run. | Check the log if it repeats |
| `Meta rate limit reached` | Too many API calls. Remaining banks fall to the browser. | — |
| `⚠️ 0 items found` / `no story data was captured` | A profile or the story viewer returned nothing; a screenshot is saved in `8- data/logs/`. The run is marked failed and **retried next run**. | If it repeats, Instagram probably changed its data format: compare `8- data/raw/` with the parser in `ig_browser.py` |
| `🛑 Token problem` | API token expired or revoked | Renew it: [Module 1 SETUP.md](../4-%20module%201-%20Business%20Discovery/2-%20SETUP.md#token-expiry-and-renewal) |
| `🛑 STOPPED — Meta refused access (API error …)` | Meta's API turned down the app or token on the first check of the run. The browser collects every bank meanwhile. | Log in to Meta and complete any request it shows: on 2026-11-04, `API access blocked` was resolved by confirming the account holder's identity after Meta detected unusual activity. Otherwise, open the app in Meta for Developers and check its status and alerts; renew the token if needed ([Module 1 SETUP.md](../4-%20module%201-%20Business%20Discovery/2-%20SETUP.md#token-expiry-and-renewal)) |
| `🛑 STOPPED — Instagram needs a human` / `No saved login` | Browser logged out or Instagram wants verification | Run `save_session.py` and log in: [Module 2 SETUP.md](../5-%20module%202-%20Browser/2-%20SETUP.md#step-3--log-in-once) |
| `Another run is still in progress — this one stops.` | A scheduled run started while the previous one was still going (e.g. after a long gap) | — the next scheduled run carries on. A run that dies releases the lock by itself. |
| `Alert could not be sent` / `Database backup failed` | The alert webhook or the disk didn't respond | Check `ALERT_WEBHOOK_URL` in `instagram/.env`, or the free disk space; the run itself is unaffected |

**Alerts:** with `ALERT_WEBHOOK_URL` set in `instagram/.env` (a Teams or Slack incoming webhook), everything listed under **Needs attention**, and any data-check problem, is also sent to the team at the end of the run.

**Exit codes** (for schedulers): `0` = OK, `2` = a person needs to act (API access, token or Instagram login).

---

## Testing
Not part of daily use. These are for **after changing code**, or to **show the system works** (e.g. on a new machine).

### 1. Automated checks (offline)
```
python "instagram/10- initial tests/test_offline.py"     # Module 2 (browser) + database rules
python "instagram/10- initial tests/test_graph_api.py"   # Module 1 (API), with a fake API
python "instagram/10- initial tests/test_analysis.py"    # analysis + all hand-checked reference examples
```
They use sample data only: no login, no token, no internet, and the real database isn't touched. All three must print `ALL TESTS PASSED`. A `FAIL` line names what broke.

### 2. Live fallback test (real run, a few minutes)
```
python "instagram/3- main.py" --simulate-api-failure adcb
```
Makes the API **pretend to fail** for one bank (any id from `1- collection_rules.yaml`), so you can see the browser take that bank over in the same run. It collects real data, like a normal run.
**Pass:** that bank's line in the run summary reads `FAILED … OK (browser covered for API)`.
Passed on 2026-10-26.

In real use nothing needs switching on: if the API genuinely fails for a bank, the browser covers it automatically.

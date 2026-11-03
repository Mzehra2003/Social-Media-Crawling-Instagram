# Instagram Implementation Plan (original design)

> **Historical document, written 2026-10-22 before building.** It records the reasoning behind the design.
> The built system follows the same hybrid idea, but some details differ:
> - Collectors live in `module 1- Business Discovery/` and `module 2- Browser/`, not in a `collectors/` folder.
> - Processing (phases 6–8) uses OCR for text in images and video scenes, local speech-to-text, Claude Haiku for English + Arabic text tables, and keyword rules for intel, comment insights and reports. Running it on a schedule is set up as in [4- PRODUCTION_ROADMAP.md § 2](4-%20PRODUCTION_ROADMAP.md#2-set-up-on-the-production-machine-it).
> - The browser collects only new posts (no history backfill) and uses a permanent browser profile for its login.
>
> **For how the system works now, see [`../0- README.md`](../0-%20README.md).**

**Goal:** Track what competitor banks post on Instagram (posts, reels, carousels and stories) and turn it into short reports for each bank. It should be reliable and complete, efficient to run, and easy to scale from **5 banks now** to **hundreds of banks (including global ones) later**.

**Approach:** a **hybrid collector**. Instagram's official API (Business Discovery) does most of the work. A careful browser bot fills only the gaps the API can't cover. Both write to one shared database.

---

## Contents

1. [Why a hybrid approach](#1-why-a-hybrid-approach)
2. [System overview](#2-system-overview)
3. [The two collectors](#3-the-two-collectors)
4. [How the two collectors connect](#4-how-the-two-collectors-connect)
5. [Configuration: settings vs the bank list](#5-configuration-settings-vs-the-bank-list)
6. [Project layout](#6-project-layout)
7. [Data model](#7-data-model)
8. [Processing: turning posts into facts](#8-processing-turning-posts-into-facts)
9. [Reliability and completeness safeguards](#9-reliability-and-completeness-safeguards)
10. [Step-by-step build plan](#10-step-by-step-build-plan)
11. [Scaling from 5 to 500 banks](#11-scaling-from-5-to-500-banks)
12. [Risks and limitations](#12-risks-and-limitations)
13. [Open questions before building](#13-open-questions-before-building)

---

## 1. Why a hybrid approach

There are two ways to get Instagram data. Each has strengths the other lacks.

| | Official API (Business Discovery) | Browser bot (Playwright, LinkedIn-style) |
|---|---|---|
| Allowed by Instagram | ✅ Yes | ❌ Against terms of service |
| Breaks when Instagram redesigns | ✅ No | ⚠️ Can break |
| Work per bank | 1 API call per run | Many page visits per run |
| Scales to hundreds of banks | ✅ Easily (~200 calls/hour limit) | ❌ Needs many accounts and proxies |
| Exact post IDs and timestamps | ✅ | ✅ (if reading network data) |
| **Stories** | ❌ Not available | ✅ |
| **Video files with licensed music** | ❌ Link withheld by Meta | ✅ |
| Risk to the account used | None | Login checks, blocks, bans |

**Decision:** the API is the **main** collector. The browser is a **gap-filler** that handles only stories, withheld videos, and banks whose API run failed. Browser work stays small even as the bank list grows, so detection risk stays low.

### Why not use the browser for everything (like the LinkedIn code)?

The LinkedIn scraper isn't truly human-like. It's a visible, logged-in browser that scrolls and waits in the same fixed pattern every time. Instagram is stricter than LinkedIn:

- It looks for **automation fingerprints**, **repetitive behaviour**, **high volume per account**, **new accounts** and **cloud/VPN IP addresses**.
- Its page code uses **scrambled class names** (e.g. `x1lliihq x1n2onr6`) that change often, so reading data from the page is fragile.
- Detection usually escalates: *suspicious login check → temporary action block → disabled account*.

So when the browser *is* used, it should **read the data Instagram's own page downloads in the background** (structured JSON via network capture), not the page's HTML. It should also run at low volume with a dedicated account.

---

## 2. System overview

```mermaid
flowchart LR
    subgraph Config
        B[banks.yaml<br/>bank list]
        C[config.py<br/>settings]
        E[.env<br/>secrets]
    end

    subgraph Collect
        A[API collector<br/>Business Discovery]
        W[Browser collector<br/>Playwright + network capture]
    end

    subgraph Store
        DB[(Database<br/>SQLite → Postgres)]
        M[Media files<br/>local → cloud]
    end

    subgraph Process
        EN[Enrich<br/>OCR + speech-to-text<br/>local]
        EX[Extract<br/>1 AI call per post<br/>local model]
        IN[Insights<br/>per bank / region]
    end

    subgraph Output
        R[Reports]
        D[Dashboard]
        AL[Alerts]
    end

    Config --> A
    Config --> W
    A --> DB
    A --> M
    W --> DB
    W --> M
    DB --> EN --> EX --> IN
    IN --> R
    IN --> D
    IN --> AL
```

Like the LinkedIn prototype, the system is an **assembly line of separate stages**. Each stage can be run, fixed or re-run without redoing the others.

---

## 3. The two collectors

Both collectors follow the **same interface** (`collectors/base.py`) and output the **same standard post record**. Nothing after them knows or cares which collector produced a post.

### 3.1 API collector — `collectors/ig_graph_api.py` (main)

- Uses Meta's **Business Discovery** endpoint: our own Instagram Business account asks for public data about another Business/Creator account (the banks).
- Per post it returns: post ID, **permalink/shortcode**, exact **timestamp**, **caption**, media type, image/video link, thumbnail, **like and comment counts**, and **carousel children**.
- **One-time setup:**
  1. An Instagram **Business or Creator** account
  2. linked to a **Facebook Page**
  3. a **Meta developer app**
  4. permissions `instagram_basic`, `instagram_manage_insights` and `pages_read_engagement`
  5. a long-lived access token stored in `.env`
- **Known limits (from Meta's docs):** no stories; video link withheld for videos with licensed or library music, copyright-flagged videos, and reels with downloads disabled; age-gated accounts return nothing. About 200 calls/hour.

### 3.2 Browser collector — `collectors/ig_browser.py` (gap-filler)

- Playwright with a **saved login session**, the same idea as the LinkedIn `save_session.py`.
- **Reads network responses** (`page.on("response")`) to capture the JSON Instagram's page loads: post IDs, shortcodes, timestamps, captions, carousel items and **real video file links**.
- **Only visits the gaps list** (see section 4). It never re-collects what the API already has.
- **Careful behaviour:**
  - a **dedicated account** (never personal or company)
  - home/office internet, not cloud servers
  - randomised delays (`BROWSER_DELAY_RANGE`)
  - a cap on profiles per run (`BROWSER_MAX_PROFILES_PER_RUN`)
  - one run per day
- If Instagram shows a login check, the bot **stops and alerts a human**. It doesn't try to get around the check.

---

## 4. How the two collectors connect

Think of them as **two workers filling in the same spreadsheet**. The API worker goes first. The browser worker fills **only the empty cells**.

```mermaid
flowchart TD
    S([main.py starts]) --> L[Load active banks from banks.yaml]
    L --> API[Step 1: API collector<br/>for every bank]
    API -->|success| UP1[Upsert posts into DB<br/>keyed by shortcode]
    API -->|failure| LOG[Log failure for this bank]
    UP1 --> G[Step 2: find gaps]
    LOG --> G
    G --> G1[Posts with missing video file]
    G --> G2[Stories due for each bank]
    G --> G3[Banks whose API run failed]
    G1 --> BR[Step 3: Browser collector<br/>visits ONLY the gaps]
    G2 --> BR
    G3 --> BR
    BR --> UP2[Upsert into DB<br/>same shortcode key<br/>fills empty fields only]
    UP2 --> P[Step 4: processing<br/>enrich → extract → insights]
    P --> F([Run report + alerts])
```

### 4.1 The shared key: the shortcode

The API and the website use **different internal IDs** for the same post. Both include the post's **shortcode**, the part of the link `instagram.com/p/`**`C8xYz12AbCd`**`/`. The shortcode is the **join key** between the two sources.

### 4.2 Merge rules

| Situation | Rule |
|---|---|
| Field exists from both sources | **API wins** (official and consistent) |
| Field missing from API (video file, story) | **Browser fills it** |
| Same post collected twice | Record is **updated**, never duplicated (upsert on shortcode) |
| Every record | Stores **which source provided it** (`api` / `browser`) |

### 4.3 Automatic backup

- **API breaks for a bank** (expired token, rule change, account type changed): that bank goes on the gaps list, and the browser covers it until it's fixed.
- **Browser account blocked:** the API keeps collecting the core data. Only stories and withheld videos pause.

Either way, a single failure doesn't stop collection.

### 4.4 Sketch of `main.py`

```python
from config import BANKS
from collectors.ig_graph_api import GraphAPICollector
from collectors.ig_browser import BrowserCollector
from pipeline.store import Store

store   = Store()
api     = GraphAPICollector()
browser = BrowserCollector()

# Step 1 — API first, every bank
for bank in BANKS:
    try:
        posts = api.collect(bank, since=store.last_seen(bank["id"]))
        store.upsert(posts)                       # keyed by shortcode
    except Exception as e:
        store.log_failure(bank["id"], "api", e)   # this bank will go to the browser instead

# Step 2 — work out what's missing
gaps = store.find_gaps()   # missing video files + stories due + banks whose API run failed

# Step 3 — browser fills only the gaps (small, careful, randomised)
browser.fill(gaps)         # writes back via store.upsert() — same shortcode key

# Step 4 — processing (see section 8)
```

---

## 5. Configuration: settings vs the bank list

The LinkedIn `config.py` mixes two different kinds of information. For scaling, they are split:

| Kind | Examples | Changes | Changed by | Lives in |
|---|---|---|---|---|
| **Settings** | paths, rate limits, frame counts, AI model | Rarely | Developer | `config.py` |
| **Bank list** | names, handles, country, languages | Constantly as we scale | Anyone (incl. non-coders) | `banks.yaml` |
| **Secrets** | API token, account IDs | Rarely | Developer | `.env` (never committed) |

**Rule:** adding a bank means adding a few lines to `banks.yaml`. **No code changes.**

### 5.1 `banks.yaml`

```yaml
- id: adcb
  name: Abu Dhabi Commercial Bank
  country: AE
  region: MENA
  timezone: Asia/Dubai
  languages: [en, ar]
  active: true
  instagram:
    handle: adcb_official
  # later: linkedin, x, website...
```

`country`, `region`, `timezone` and `languages` are included from day one so that going global later needs no redesign.

### 5.2 `config.py` (same style as the LinkedIn version)

```python
# config.py  — same idea as the LinkedIn one, split for scaling
import os
import yaml
from dotenv import load_dotenv

load_dotenv()                                   # reads secrets from .env (never hard-coded)

# ── PATHS ────────────────────────────────────────────
BASE_DIR   = os.path.dirname(os.path.abspath(__file__))
DATA_DIR   = os.path.join(BASE_DIR, "data")
MEDIA_DIR  = os.path.join(DATA_DIR, "media")
DB_PATH    = os.path.join(DATA_DIR, "intel.db")
SESSION_FILE = os.path.join(BASE_DIR, "ig_session.json")   # absolute → works from any folder

# ── SECRETS (from .env) ──────────────────────────────
IG_ACCESS_TOKEN = os.getenv("IG_ACCESS_TOKEN")
IG_BUSINESS_ID  = os.getenv("IG_BUSINESS_ID")

# ── COLLECTOR SETTINGS ───────────────────────────────
API_CALLS_PER_HOUR    = 150      # stay under Meta's limit
BROWSER_MAX_PROFILES_PER_RUN = 10
BROWSER_DELAY_RANGE   = (4, 12)  # seconds, randomised

# ── MEDIA / AI SETTINGS ──────────────────────────────
MAX_VIDEO_FRAMES = 15
LOCAL_MODEL      = "qwen3-vl:4b"

# ── BANK REGISTRY (data, not code) ───────────────────
def load_banks(path=os.path.join(BASE_DIR, "banks.yaml")):
    with open(path, encoding="utf-8") as f:
        banks = yaml.safe_load(f)
    for b in banks:                              # fail loudly on a bad entry
        assert "id" in b and "instagram" in b, f"Bad bank entry: {b}"
    return [b for b in banks if b.get("active", True)]

BANKS = load_banks()
```

Improvements over the LinkedIn version:
- **Secrets come from `.env`**, never typed into the code.
- **All paths are absolute** (built from `BASE_DIR`), so the scripts work no matter which folder you run them from.
- **The bank list is validated**, so a bad entry fails loudly instead of silently.

---

## 6. Project layout

```
instagram/
  instagram implementation plan.md   # this document
  banks.yaml              # the bank list
  config.py               # settings (reads .env for secrets)
  .env                    # secrets — NOT committed
  main.py                 # one command: runs the whole pipeline
  save_session.py         # one-time manual login for the browser collector
  collectors/
    base.py               # shared interface every collector follows
    ig_graph_api.py       # main: official API
    ig_browser.py         # gap-filler: Playwright + network capture
  pipeline/
    store.py              # database + media file storage
    enrich.py             # OCR, speech-to-text, frame selection (local)
    extract.py            # one structured AI call per post (local model by default)
    insights.py           # per-bank / per-region reports
  data/                   # NOT committed
    intel.db              # SQLite now → Postgres later (same code)
    media/<bank>/<shortcode>/...
```

---

## 7. Data model

```mermaid
erDiagram
    BANKS ||--o{ POSTS : publishes
    POSTS ||--o{ MEDIA : contains
    POSTS ||--o| EXTRACTIONS : "analysed into"
    BANKS ||--o{ RUNS : "collected in"

    BANKS {
        string id PK
        string name
        string country
        string region
        string timezone
    }
    POSTS {
        string shortcode PK
        string bank_id FK
        string kind "post / reel / carousel / story"
        datetime posted_at_utc
        string caption
        int likes
        int comments
        string source "api / browser"
        datetime first_seen
        datetime last_updated
    }
    MEDIA {
        string id PK
        string shortcode FK
        string type "image / video"
        string remote_url
        string local_path
        bool missing "true = needs browser"
    }
    EXTRACTIONS {
        string shortcode PK
        string campaign_type
        string product
        string offer
        string cta
        string segment
        string key_message
        string ocr_text
        string transcript
    }
    RUNS {
        int id PK
        string bank_id FK
        string collector
        datetime started_at
        int posts_found
        string error
    }
```

- **`shortcode` is the unique key.** Re-running never creates duplicates, and a crashed run can simply be restarted.
- **All times are stored in UTC** and displayed in each bank's local timezone.
- The **`missing` flag** on media is how the gaps list is built.
- The **`RUNS` table** records every collection attempt and powers health alerts.

---

## 8. Processing: turning posts into facts

The LinkedIn prototype sent **every image and every video frame** to an AI model. Here, local tools do most of the work, and the AI is called **once per post**.

```mermaid
flowchart LR
    P[New post] --> R[1. Rules]
    R --> O[2. OCR<br/>text inside images<br/>local]
    O --> T[3. Speech-to-text<br/>video voiceover<br/>local]
    T --> X[4. ONE structured AI call<br/>local model via Ollama]
    X --> V[5. Validate<br/>schema check]
    V --> DB[(EXTRACTIONS)]
```

| Step | Tool | What it catches |
|---|---|---|
| 1. Rules | Python regex + keyword list | Amounts (`AED 800`), percentages, "cashback", CTAs ("apply now"), hashtags |
| 2. OCR | RapidOCR / PaddleOCR / Tesseract | Offers printed on images and video frames. Must support **Arabic + English**. |
| 3. Speech-to-text | `faster-whisper` (local) | Offers that are **spoken** in videos but never shown on screen |
| Frame selection | PySceneDetect / image fingerprints | Picks one frame per scene and drops near-duplicates. Fewer frames, fewer missed scenes. |
| 4. Extraction | Ollama + Qwen3-VL 4B (or 8B) | Turns caption + OCR + transcript + 1–2 key images into structured fields |
| 5. Validation | Pydantic schema | Guarantees correct fields and types. Ollama's JSON-schema mode removes "JSON parsing failed". |

**Processing rules:**
- Only **new** posts are processed.
- **One** AI call per post.
- Local model by default; a hosted model only as a fallback.

**Accuracy check:** hand-label 30–50 posts as "correct answers". Measure the pipeline against them before trusting it.

---

## 9. Reliability and completeness safeguards

- **Incremental collection:** remember the newest post per bank and fetch only newer ones. Missing a day loses nothing.
- **Each bank fails on its own:** one bank's error is logged and the run continues.
- **Health alerts:** if a bank that normally posts returns **0 posts**, or a collector errors, save a screenshot or response and alert.
- **Stories run daily:** stories disappear after 24 hours, so the browser collector must run at least once a day.
- **Source tracking:** every record notes whether it came from the API or the browser.
- **Logging:** a log file per run instead of `print`.
- **History is kept:** nothing is wiped between runs. Trends over months are the point.
- **Idempotent:** any step can be safely re-run.

---

## 10. Step-by-step build plan

```mermaid
gantt
    title Instagram prototype — build order
    dateFormat X
    axisFormat %s
    section Foundation
    Phase 0 Setup and accounts        :p0, 0, 1
    Phase 1 Config and bank list      :p1, after p0, 1
    Phase 2 Database and storage      :p2, after p1, 1
    section Collection
    Phase 3 API collector             :p3, after p2, 2
    Phase 4 Browser collector         :p4, after p3, 2
    Phase 5 Connect both (main.py)    :p5, after p4, 1
    section Processing
    Phase 6 Enrich (OCR + speech)     :p6, after p5, 2
    Phase 7 Extract (local AI)        :p7, after p6, 1
    Phase 8 Insights and reports      :p8, after p7, 1
    section Operations
    Phase 9 Scheduling and alerts     :p9, after p8, 1
    Phase 10 Dashboard (optional)     :p10, after p9, 2
```

*(Bars show relative effort and order, not calendar dates.)*

### Phase 0 — Setup and accounts
- [ ] Confirm the **5 starting banks** and their Instagram handles
- [ ] Create or convert an Instagram **Business/Creator** account and link it to a **Facebook Page**
- [ ] Create a **Meta developer app**, request the permissions and generate a long-lived token
- [ ] Create a **separate Instagram account** for the browser collector
- [ ] Python virtual environment + `requirements.txt` (playwright, requests, pyyaml, python-dotenv, pydantic, opencv-python, OCR library, faster-whisper)
- [ ] Install Ollama and pull the local model (size depends on available hardware)

**Done when:** a test API call returns data for one bank.

### Phase 1 — Config and bank list
- [ ] Write `banks.yaml` with the 5 banks (id, name, country, region, timezone, languages, handle)
- [ ] Write `config.py` (section 5.2) and `.env`
- [ ] Validation: bad entries fail loudly

**Done when:** `from config import BANKS` returns the 5 banks.

### Phase 2 — Database and storage (`pipeline/store.py`)
- [ ] Create the SQLite tables from section 7
- [ ] `upsert(posts)`: insert or update by shortcode, applying the merge rules (4.2)
- [ ] `last_seen(bank)`, `find_gaps()`, `log_failure()`, run logging
- [ ] Media saving to `data/media/<bank>/<shortcode>/`

**Done when:** inserting the same fake post twice leaves exactly one record.

### Phase 3 — API collector (`collectors/ig_graph_api.py`)
- [ ] Business Discovery request per bank: profile + recent media (incl. carousel children)
- [ ] Paging and incremental stop at `last_seen`
- [ ] Rate limiter (`API_CALLS_PER_HOUR`)
- [ ] Download images, thumbnails and available videos. Mark withheld videos as `missing`.
- [ ] Convert to the standard post record

**Done when:** all 5 banks' recent posts are in the database with exact timestamps.

### Phase 4 — Browser collector (`collectors/ig_browser.py`)
- [ ] `save_session.py`: one-time manual login (same idea as LinkedIn)
- [ ] Network capture of profile, post and story data (no HTML parsing)
- [ ] `fill(gaps)`: missing videos, stories, banks whose API run failed
- [ ] Careful behaviour: randomised delays, profile cap, stop and alert on login checks

**Done when:** a withheld video and today's stories for one bank are filled in the database.

### Phase 5 — Connect both (`main.py`)
- [ ] Implement the flow in section 4.4
- [ ] Per-bank error isolation and a run summary at the end

**Done when:** one command collects all 5 banks, and simulating an API failure for one bank makes the browser cover it.

### Phase 6 — Enrich (`pipeline/enrich.py`)
- [ ] Rules/regex extractor (amounts, %, CTAs, hashtags)
- [ ] Smart frame selection for videos
- [ ] OCR on images and frames (Arabic + English)
- [ ] Speech-to-text on video audio

### Phase 7 — Extract (`pipeline/extract.py`)
- [ ] One local AI call per new post with a fixed JSON schema
- [ ] Pydantic validation, saved to `EXTRACTIONS`
- [ ] Hand-label 30–50 posts and measure accuracy

### Phase 8 — Insights (`pipeline/insights.py`)
- [ ] Per-bank report (summary, highlights, business impact, what to monitor), same format as the LinkedIn reports
- [ ] Group by region, ready for when global banks are added

### Phase 9 — Scheduling and alerts
- [ ] Windows Task Scheduler: daily run (at least daily for stories)
- [ ] Alerts: 0 posts for an active bank, collector errors, login checks

### Phase 10 — Dashboard (optional for prototype)
- [ ] Streamlit (quick, Python) or Power BI (if the team uses Microsoft tools)

---

## 11. Scaling from 5 to 500 banks

| When | What changes | Code rewrite? |
|---|---|---|
| More banks | Add rows to `banks.yaml` | No |
| Many banks (50+) | Run API collection in parallel with a shared rate limiter | Small change in `main.py` |
| Lots of data | SQLite → Postgres (change the connection setting) | No |
| Lots of media | Local folder → cloud storage (S3/Azure) inside `store.py` | One module |
| Global banks | Already covered by `country`, `region`, `timezone`, `languages` | No |
| More platforms (LinkedIn, X, websites) | New collector under `collectors/` producing the same post record | No changes downstream |

**Why it scales:** the API needs one call per bank. The browser only handles gaps, so its workload (and detection risk) stays small as the bank list grows.

---

## 12. Risks and limitations

| Risk | Impact | Mitigation |
|---|---|---|
| Meta changes API rules or permissions | API collection stops | Browser covers banks automatically. Health alerts. |
| Browser account challenged or blocked | Stories and withheld videos pause | Dedicated account, low volume, stop and alert. API keeps core data flowing. |
| Instagram changes its internal data feeds | Browser collector breaks | Isolated in one file. Alerts on 0 results. |
| Stories missed if a daily run fails | Stories gone after 24h | Alerts on failed runs. Consider two runs per day. |
| Reels with licensed music have no file via API | Video analysis incomplete | Browser fills these gaps. Caption + thumbnail still captured. |
| OCR or local AI misreads offers | Wrong facts in reports | Validation, hand-labelled accuracy check, keep raw text for review |
| Browser scraping is against Instagram's terms | Account risk | Kept to the minimum needed; API is the main route |

---

## 13. Open questions before building

1. **The 5 banks:** names and Instagram handles.
2. **API account:** is there an Instagram Business/Creator account + Facebook Page to use, or should one be created?
3. **Stories:** are they in scope for the prototype? (Requires the daily browser run and a dedicated account.)
4. **Hardware:** does the machine have an NVIDIA GPU, and how much memory? This decides the local AI model size.

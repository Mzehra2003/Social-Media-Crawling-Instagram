# =========================================================
# INSTAGRAM — SHARED SETTINGS
# =========================================================
# Split for scaling:
#   settings → this file
#   rules    → 1- collection_rules.yaml (banks, noise rules) and 2- label_rules.yaml (labels)
#   secrets  → .env (never committed)
# =========================================================
import os
import sys
import traceback
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import yaml
from dotenv import load_dotenv


# =========================================================
# PATHS (absolute → scripts work from any folder)
# =========================================================
# Folders and files are numbered in the order they're needed. Every path is
# defined here only, so a rename never needs changes anywhere else.
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

COLLECTION_RULES_FILE = os.path.join(BASE_DIR, "1- collection_rules.yaml")   # read while collecting

LABEL_RULES_FILE = os.path.join(BASE_DIR, "2- label_rules.yaml")             # read by the analysis

MODULE_1_DIR = os.path.join(BASE_DIR, "4- module 1- Business Discovery")

BROWSER_DIR = os.path.join(BASE_DIR, "5- module 2- Browser")

ANALYSIS_DIR = os.path.join(BASE_DIR, "6- analysis")

CODE = "3- code"                                               # each module's code folder

MODULE_1_SCRIPT = os.path.join(MODULE_1_DIR, CODE, "ig_graph_api.py")

MODULE_2_SCRIPT = os.path.join(BROWSER_DIR, CODE, "ig_browser.py")

ANALYSIS_CODE_DIR = os.path.join(ANALYSIS_DIR, CODE)

# the analysis steps, in the order 3- main.py runs them
READ_MEDIA_SCRIPT = os.path.join(ANALYSIS_CODE_DIR, "1- read_media.py")       # images, video scenes, speech

TEXT_TABLES_SCRIPT = os.path.join(ANALYSIS_CODE_DIR, "2- text_tables.py")     # text_en / text_ar

EXTRACT_INTEL_SCRIPT = os.path.join(ANALYSIS_CODE_DIR, "3- extract_intel.py") # intel, comment insights

BANK_REPORTS_SCRIPT = os.path.join(ANALYSIS_CODE_DIR, "4- bank_reports.py")   # reports

EXPORT_SCRIPT = os.path.join(BASE_DIR, "7- export.py")                         # → 8- data/instagram_data.xlsx

EXAMPLES_FILE = os.path.join(ANALYSIS_DIR, "4- check_examples.yaml")         # hand-checked examples

DATA_DIR = os.path.join(BASE_DIR, "8- data")

MEDIA_DIR = os.path.join(DATA_DIR, "media")

RAW_DIR = os.path.join(DATA_DIR, "raw")

LOG_DIR = os.path.join(DATA_DIR, "logs")

DB_PATH = os.path.join(DATA_DIR, "intel.db")

EXPORT_FILE = os.path.join(DATA_DIR, "instagram_data.xlsx")   # the one file to open: rewritten every run

BACKUP_DIR = os.path.join(DATA_DIR, "backups")                 # a copy of the database after every run

RUN_LOCK_FILE = os.path.join(DATA_DIR, "run.lock")             # held by the run in progress, released if it dies

RUN_STATE_FILE = os.path.join(DATA_DIR, "run_state.json")      # last complete run, attempts at today's run

LOGIN_DIR = os.path.join(BROWSER_DIR, "4- login")              # never committed

SESSION_FILE = os.path.join(LOGIN_DIR, "ig_session.json")      # cookie backup

# permanent browser profile — Instagram sees the same "device" every run,
# which is what keeps a login alive without repeated verification codes
BROWSER_PROFILE_DIR = os.path.join(LOGIN_DIR, "ig_profile")

for folder in (DATA_DIR, MEDIA_DIR, RAW_DIR, LOG_DIR, LOGIN_DIR):
    os.makedirs(folder, exist_ok=True)


def log_crash(kind, error, trace):
    """A script that crashes leaves its error in 8- data/logs/crash_<date>.log: a scheduled run has no screen."""

    with open(os.path.join(LOG_DIR, f"crash_{datetime.now():%Y_%m_%d}.log"), "a", encoding="utf-8") as f:
        traceback.print_exception(kind, error, trace, file=f)

    sys.__excepthook__(kind, error, trace)


sys.excepthook = log_crash


# =========================================================
# RUN ID — when this run started (UTC). 3- main.py sets it for both
# collectors and the analysis, so everything from one run shares it;
# a script started on its own gets its own.
# =========================================================
RUN_ID = os.getenv("IG_RUN_ID") or datetime.now(timezone.utc).isoformat()


# =========================================================
# SHARED BY SEVERAL SCRIPTS
# =========================================================
UAE = ZoneInfo("Asia/Dubai")       # the run summary, reports and Excel export show UAE time

POST_URL = "https://www.instagram.com/p/{}/"   # a post's link, from its shortcode

NEEDS_HUMAN_EXIT_CODE = 2          # a collector exits with this when a person must act (token, login)


# =========================================================
# RUNNING UNATTENDED (scheduled runs)
# =========================================================
RUN_TIME_UAE = "09:00"             # the daily run, set up once with: 3- main.py --schedule

RUN_TIME_LIMIT_HOURS = 16          # the operating system stops a scheduled run still going after this long

RUN_GAP_ALERT_HOURS = 26           # the team is told when the last complete run is longer ago than this

RUN_ATTEMPTS_PER_DAY = 3           # a scheduled run that crashes is tried again the next hour, this many times

COLLECT_LIMIT_HOURS = 5            # a collector still going after this long has hung, and is stopped

ANALYSIS_STEP_LIMIT_HOURS = 3      # the same for each analysis step after media reading

BACKUPS_KEPT = 14                  # database copies kept in 8- data/backups/ (one per run, newest kept)

LOGS_KEPT_DAYS = 90                # log files and failure screenshots older than this are deleted

DISK_WARNING_GB = 5                # the team is told when less free space than this is left

TOKEN_WARNING_DAYS = 14            # the team is told this long before Meta's token expires


# =========================================================
# SECRETS (from .env)
# =========================================================
load_dotenv(os.path.join(BASE_DIR, ".env"))

IG_ACCESS_TOKEN = os.getenv("IG_ACCESS_TOKEN")

IG_BUSINESS_ID = os.getenv("IG_BUSINESS_ID")

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")   # Haiku: translation, video scene descriptions, relevance check

HEARTBEAT_URL = os.getenv("HEARTBEAT_URL")                  # optional: called after every complete run

ALERT_WEBHOOK_URL = os.getenv("ALERT_WEBHOOK_URL")   # optional: a Teams / Slack incoming webhook that
                                                     # receives a message when a run needs attention


# =========================================================
# COLLECTION RULES (both modules)
# =========================================================
ENGAGEMENT_TRACK_DAYS = 14         # every run re-reads posts from the last 14 days, so their
                                   # likes/comments/views/reposts are tracked over time
                                   # (and a new bank's first run goes back this far)

COMMENTS_FIRST_AFTER_DAYS = 2      # collect a post's comment text once it is 2 days old…
COMMENTS_FINAL_AFTER_DAYS = 7      # …and again at 7 days, when most comments are in

COMMENTS_MAX_PER_POST = 200        # cap per post (giveaway posts can have thousands): real comments
                                   # are kept ahead of ones that only tag a friend

COMMENT_LOAD_ROUNDS = 15           # "load more" clicks or scrolls per post

COMMENT_VISIT_ATTEMPTS = 3         # a post whose comments can't be read is given up on after this many visits

MENTION_COMMENT_VISITS = 15        # visits per run reserved for comments on posts by others

COMMENT_REPLY_EXPANSIONS = 30      # "View replies" clicks per post, busiest threads first

MENTIONS_EVERY_HOURS = 12          # search for other users' posts about each bank at most every 12h

MENTION_MAX_AGE_DAYS = 365          # posts by others older than this are not collected

MENTION_REPORT_DAYS = 30           # reports show mentions posted in the last 30 days
                                   # (Instagram search returns top posts, not just the newest)

PROFILE_FRESH_HOURS = 2          # a bank's posts collected (by either module) within this
                                   # many hours are skipped — stops accidental double runs

STORIES_EVERY_HOURS = 2            # stories collected within this many hours are skipped
                                   # (stories expire after 24h — run at least once a day)

DOWNLOAD_MEDIA = True              # Instagram media links expire → download when collected


# =========================================================
# MODULE 1 — BUSINESS DISCOVERY SETTINGS
# =========================================================
GRAPH_API_VERSION = "v26.0"        # Meta Graph API version (bump when Meta retires it)

API_PAGE_SIZE = 25                 # posts per request

API_MAX_PAGES_PER_BANK = 8         # safety cap per bank per run

API_CALLS_PER_HOUR = 150           # stay under Meta's ~200/hour


# =========================================================
# MODULE 2 — BROWSER SETTINGS
# =========================================================
HEADLESS = False                   # False = visible Chrome window (servers without a screen need True)

BROWSER_MAX_VISITS_PER_RUN = 50    # total page visits per run (stories, profiles, posts, mentions, comments)

BROWSER_DELAY_RANGE = (4, 12)      # seconds, randomised between actions

BROWSER_MAX_SCROLLS = 30           # safety cap per profile; normally stops much earlier

BROWSER_TRACKS_REPOSTS = True      # visit every bank's profile each run: repost counts are
                                   # only visible in the browser (takes 1 visit per bank)


# =========================================================
# ANALYSIS — reading text inside images and video frames
# (runs on this computer)
# =========================================================
OCR_LANGUAGES = ["ar", "en"]       # Arabic + English, read in the same pass

OCR_MIN_CONFIDENCE = 0.4           # lines read with less confidence are kept for checking
                                   # (media_text.lines_json) but left out of the clean text

OCR_IMAGE_MAX_SIDE = 1024          # images are shrunk to this size first (faster, same text)

VIDEO_FRAME_EVERY_SECONDS = 1      # look at one video frame per second; a new scene starts when…

VIDEO_SCENE_CHANGE = 20            # …the picture changed this much (0-255) since the last scene, or…

VIDEO_TEXT_CHECK = 0.02            # …this share of pixels changed since the last second (e.g. new text
                                   # on the same background) AND the text read there is different

VIDEO_MAX_READS = 15               # at most this many frames read per video, spread across the whole
                                   # video (reading is the slow part: ~3 s per frame on a laptop)

WHISPER_MODEL = "small"            # speech-to-text model (local): tiny / base / small / medium
                                   # — bigger is more accurate on Arabic but slower

READ_STORY_SPEECH = False          # speech-to-text is the slow part of a video; stories get scenes and text only

ANALYSIS_MAX_HOURS = 2             # media reading per run, newest first; the rest carries over to the next run

REPORT_DAYS = 7                    # bank reports cover the last 7 days

REPORTS_DIR = os.path.join(DATA_DIR, "reports")   # 8- data/reports/<date>/overview.md + <bank>.md


# =========================================================
# ANALYSIS — English + Arabic text tables (text_en / text_ar)
# (Anthropic's API: needs ANTHROPIC_API_KEY in .env — skipped without it)
# =========================================================
HAIKU_MODEL = "claude-haiku-5-5"   # first attempt: Claude Haiku translates Arabic ↔ English
                                   # describes video scenes, and checks relevance

HAIKU_PARALLEL_CALLS = 4           # requests sent at the same time

LLM_BATCH = 50                     # results saved after every this many requests (a stopped run keeps them)

# US dollars per million tokens (input, output), for the cost column of llm_calls.
# A model not listed here is logged with an empty cost.
LLM_PRICES = {"claude-haiku-5-5": (0.10, 0.50)}

REVIEWS_DIR = os.path.join(DATA_DIR, "reviews")   # translation review sheets for an Arabic speaker


# =========================================================
# COLLECTION RULES (1- collection_rules.yaml — banks, noise rules)
# =========================================================
def load_rules(path=COLLECTION_RULES_FILE):

    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_banks(rules):

    banks = rules.get("banks") or []

    for b in banks:

        # fail loudly on a bad entry
        assert b.get("id"), f"Bank entry missing 'id': {b}"

        assert (b.get("instagram") or {}).get("handle"), (
            f"Bank '{b['id']}' missing instagram.handle"
        )

        b["instagram"].setdefault("stories", True)

    return [b for b in banks if b.get("active", True)]


COLLECTION_RULES = load_rules()

BANKS = load_banks(COLLECTION_RULES)

MENTION_CONTEXT = COLLECTION_RULES["mention_context"]   # banking / UAE words for the noise rules

MENTION_REJECT = COLLECTION_RULES["mention_reject"]     # posts that are never about a bank

OTHER_COUNTRY = COLLECTION_RULES["other_country"]       # another country, unless the post has a UAE word

COMMENT_NOISE = COLLECTION_RULES["comment_noise"]       # adverts and empty praise in comments

BANKS_BY_ID = {b["id"]: b for b in BANKS}

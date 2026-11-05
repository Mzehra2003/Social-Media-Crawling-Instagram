# =========================================================
# INSTAGRAM BUSINESS DISCOVERY COLLECTOR (Module 1)
# =========================================================
# Uses Meta's official Instagram Graph API ("Business Discovery")
# to fetch banks' posts, reels and carousels — no browser.
#
# What it can't get (left for Module 2 — browser):
#   - stories (never available through the API)
#   - video files Meta withholds (licensed music, downloads off)
#     → saved with no file and flagged as a "missing video"
#
# Needs in instagram/.env:  IG_ACCESS_TOKEN, IG_BUSINESS_ID
#
# Usage:
#   python ig_graph_api.py              # all banks
#   python ig_graph_api.py adcb fab     # chosen banks
#   python ig_graph_api.py --check      # test the token, collect nothing
# =========================================================
import argparse
import logging
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone

import requests

# make the shared instagram/ folder importable (3- code/ → module folder → instagram/)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import config  # noqa: E402
from pipeline.media import download_record_media  # noqa: E402
from pipeline.logs import setup_logging  # noqa: E402
from pipeline.store import Store  # noqa: E402


log = logging.getLogger("ig_graph_api")

GRAPH_URL = f"https://graph.facebook.com/{config.GRAPH_API_VERSION}"

MEDIA_FIELDS = (
    "id,caption,media_type,media_product_type,media_url,permalink,thumbnail_url,"
    "timestamp,like_count,comments_count,view_count,"
    "children{media_type,media_url,thumbnail_url}"
)

TOKEN_ERROR_CODES = {190, 102}                 # token invalid / expired

RATE_LIMIT_CODES = {4, 17, 32, 613}            # too many calls

NEEDS_HUMAN_EXIT_CODE = config.NEEDS_HUMAN_EXIT_CODE

SHORTCODE = re.compile(r"instagram\.com/(?:p|reel|reels|tv)/([^/?#]+)")


class TokenError(Exception):
    """Token missing, invalid or expired — a human must fix .env."""


API_TRIES = 3

API_RETRY_SECONDS = 20


class RateLimited(Exception):
    """Meta says too many calls — stop; the browser covers the rest."""


class BankError(Exception):
    """This bank can't be collected via the API (e.g. not a Business account)."""


# =========================================================
# CONVERT API DATA → STANDARD POST RECORD
# =========================================================
def shortcode_from(permalink):

    match = SHORTCODE.search(permalink or "")

    return match.group(1) if match else None


def media_kind(m):

    if m.get("media_product_type") == "REELS":
        return "reel"

    return {
        "CAROUSEL_ALBUM": "carousel",
        "VIDEO": "video",
        "IMAGE": "image",
    }.get(m.get("media_type"), "image")


def media_item(m):
    """One image/video. Meta omits media_url for some videos → url None → flagged missing."""

    is_video = m.get("media_type") == "VIDEO"

    return {
        "type": "video" if is_video else "image",
        "url": m.get("media_url"),
        "thumbnail_url": m.get("thumbnail_url") or (None if is_video else m.get("media_url")),
    }


def to_record(m, bank_id):

    children = (m.get("children") or {}).get("data") or []

    timestamp = m.get("timestamp")   # e.g. 2026-10-25T13:51:02+0000

    posted = (
        datetime.strptime(timestamp, "%Y-%m-%dT%H:%M:%S%z").astimezone(timezone.utc).isoformat()
        if timestamp else None
    )

    return {
        "shortcode": shortcode_from(m.get("permalink")),
        "bank_id": bank_id,
        "instagram_id": m.get("id"),
        "kind": media_kind(m),
        "posted_at_utc": posted,
        "expires_at_utc": None,
        "caption": m.get("caption") or "",
        "likes": m.get("like_count"),          # absent if the bank hides likes
        "comments": m.get("comments_count"),
        "views": m.get("view_count"),          # reels/videos only
        "reposts": None,                       # not in the API — browser fills it
        "extras": None,
        "media": [media_item(c) for c in children] or [media_item(m)],
        "source": "api",
    }


# =========================================================
# THE COLLECTOR
# =========================================================
class GraphAPICollector:

    def __init__(self, store, download=config.DOWNLOAD_MEDIA, session=None):

        self.store = store

        self.download = download

        self.session = session or requests.Session()

        self.calls = 0

        self.started = time.monotonic()

    # -----------------------------------------------------
    # one API call, with error handling and rate limiting
    # -----------------------------------------------------
    def _get(self, path, params):

        if not config.IG_ACCESS_TOKEN or not config.IG_BUSINESS_ID:
            raise TokenError("IG_ACCESS_TOKEN / IG_BUSINESS_ID missing in instagram/.env")

        # spread calls so we never exceed API_CALLS_PER_HOUR
        min_gap = 3600 / config.API_CALLS_PER_HOUR

        elapsed = time.monotonic() - self.started

        if self.calls and elapsed < self.calls * min_gap:
            time.sleep(self.calls * min_gap - elapsed)

        self.calls += 1

        data = self._read(path, params)

        if "error" not in data:
            return data

        error = data["error"]

        code = error.get("code")

        message = error.get("message", "")

        if code in TOKEN_ERROR_CODES:
            raise TokenError(f"Token problem: {message} — update IG_ACCESS_TOKEN in instagram/.env")

        if code in RATE_LIMIT_CODES:
            raise RateLimited(message)

        raise BankError(f"API error {code}: {message}")

    def _read(self, path, params):
        """One request. A dropped connection, an answer that isn't JSON, or an error Meta calls
        temporary gets up to API_TRIES tries before it counts as a failure."""

        for attempt in range(1, API_TRIES + 1):

            try:
                data = self.session.get(f"{GRAPH_URL}/{path}", timeout=60,
                                        params={**params, "access_token": config.IG_ACCESS_TOKEN}).json()
            except (requests.RequestException, ValueError):
                if attempt == API_TRIES:
                    raise
            else:
                if attempt == API_TRIES or not (data.get("error") or {}).get("is_transient"):
                    return data

            time.sleep(API_RETRY_SECONDS * attempt)

    # -----------------------------------------------------
    # token check
    # -----------------------------------------------------
    def check(self):
        """First call of every run, on our own account. If Meta refuses it, nothing else will work:
        a person has to look at the app or token (it's not a problem with any one bank)."""

        try:
            data = self._get(config.IG_BUSINESS_ID, {"fields": "id,username"})
        except BankError as e:
            raise TokenError(f"Meta refused access ({e}) — check the app's status in Meta for Developers "
                             f"and the token in instagram/.env") from e

        log.info("✅ Token works — connected as @%s", data.get("username"))

        return data

    # -----------------------------------------------------
    # one bank
    # -----------------------------------------------------
    def collect_bank(self, bank):

        handle = bank["instagram"]["handle"]

        run_id = self.store.start_run(bank["id"], "api", "profile")

        try:

            # TEST ONLY — set by `3- main.py --simulate-api-failure <bank>`
            if os.getenv("IG_SIMULATE_API_FAILURE") == bank["id"]:
                raise BankError("simulated API failure (test run)")

            records = self._fetch_new_posts(bank, handle)

            if records and self.download:
                log.info("   found %d items — downloading media...", len(records))

            for record in records:

                if self.download:
                    download_record_media(record)

                self.store.upsert(record)

            # videos Meta withheld that we don't already have a file for
            missing = len(self.store.missing_videos({bank["id"]}))

            self.store.finish_run(run_id, len(records), True)

            log.info("   %s/api: %d items%s", bank["id"], len(records),
                     f" ({missing} withheld videos → browser will fetch)" if missing else "")

            return records

        except (TokenError, RateLimited) as e:

            self.store.finish_run(run_id, 0, False, str(e))

            raise

        except Exception as e:

            # this bank falls to the browser (Module 2) via the gaps list
            self.store.finish_run(run_id, 0, False, str(e))

            log.error("   %s/api failed: %s → browser will cover it", bank["id"], e)

            return []

    def _fetch_new_posts(self, bank, handle):
        """
        Page through posts, newest first, until BOTH:
        - posts older than ENGAGEMENT_TRACK_DAYS are reached (so every recent post's
          likes/comments/views are re-read → engagement over time), and
        - a post we already have is reached (so nothing new is ever skipped).
        A new bank (nothing stored yet) only needs the first condition.
        """

        log.info("API @%s", handle)

        first_visit = self.store.oldest_post(bank["id"]) is None

        known = set() if first_visit else self.store.known_shortcodes(bank["id"])

        cutoff = (
            datetime.now(timezone.utc) - timedelta(days=config.ENGAGEMENT_TRACK_DAYS)
        ).isoformat()

        reached_known = first_visit

        records = []

        after = None

        for _ in range(config.API_MAX_PAGES_PER_BANK):

            media_edge = f"media.limit({config.API_PAGE_SIZE})"

            if after:
                media_edge = f"media.limit({config.API_PAGE_SIZE}).after({after})"

            data = self._get(
                config.IG_BUSINESS_ID,
                {"fields": f"business_discovery.username({handle}){{{media_edge}{{{MEDIA_FIELDS}}}}}"},
            )

            media = (data.get("business_discovery") or {}).get("media") or {}

            page = [to_record(m, bank["id"]) for m in media.get("data") or []]

            page = [r for r in page if r["shortcode"]]

            records.extend(page)

            codes = {r["shortcode"] for r in page}

            dates = [r["posted_at_utc"] for r in page if r["posted_at_utc"]]

            reached_known = reached_known or bool(codes & known)

            if reached_known and dates and min(dates) < cutoff:
                break   # caught up AND covered the engagement window

            after = (media.get("paging") or {}).get("cursors", {}).get("after")

            if not after:
                break   # no more posts

        return records

    # -----------------------------------------------------
    # all banks
    # -----------------------------------------------------
    def run(self, banks):

        try:

            self.check()

            for bank in banks:
                self.collect_bank(bank)

        except TokenError as e:

            log.critical("🛑 STOPPED — %s. The browser covers the banks this run.", e)

            return NEEDS_HUMAN_EXIT_CODE

        except RateLimited as e:

            log.warning("Meta rate limit reached (%s) — remaining banks fall to the browser.", e)

        log.info("Done — %d API calls.", self.calls)

        return 0


# =========================================================
# RUN
# =========================================================
def main():

    parser = argparse.ArgumentParser(description="Instagram Business Discovery collector (Module 1)")

    parser.add_argument("banks", nargs="*", metavar="BANK_ID", help="only these banks (default: all)")

    parser.add_argument("--check", action="store_true", help="test the token and exit")

    parser.add_argument("--no-download", action="store_true", help="skip media downloads")

    args = parser.parse_args()

    setup_logging("API", "api")

    for bank_id in args.banks:
        if bank_id not in config.BANKS_BY_ID:
            parser.error(f"unknown bank id '{bank_id}' — see 1- collection_rules.yaml")

    store = Store()

    collector = GraphAPICollector(store, download=not args.no_download)

    if args.check:

        try:
            collector.check()
            sys.exit(0)
        except Exception as e:
            log.critical("🛑 %s", e)
            sys.exit(NEEDS_HUMAN_EXIT_CODE)

    banks = [config.BANKS_BY_ID[b] for b in args.banks] if args.banks else config.BANKS

    exit_code = collector.run(banks)

    store.close()

    sys.exit(exit_code)


if __name__ == "__main__":
    main()

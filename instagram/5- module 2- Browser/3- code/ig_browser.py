# =========================================================
# INSTAGRAM BROWSER COLLECTOR (Module 2)
# =========================================================
# Logs in with the saved session (from save_session.py) and
# collects what Business Discovery can't:
#   1. STORIES        — never available through the API
#   2. PROFILES       — banks the API hasn't collected recently
#                       (API failed / not set up yet)
#   3. MISSING VIDEOS — video files the API withheld
#                       (licensed music, downloads disabled)
#   4. MENTIONS       — posts by other users about the banks (search and
#                       each bank's Tagged tab; noise is never saved)
#   5. COMMENTS       — comment text and the bank's replies
#
# It reads the structured data Instagram's own page loads in
# the background (network capture) instead of the page HTML.
#
# Usage:
#   python ig_browser.py                      # daily: fill all gaps
#   python ig_browser.py --profile adcb       # force a profile collection
#   python ig_browser.py --stories adcb       # force a stories collection
#   python ig_browser.py --mentions adcb      # force a mentions search
#   python ig_browser.py --no-download        # skip media downloads
# =========================================================
import argparse
import asyncio
import gzip
import json
import logging
import os
import random
import re
import sys
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from urllib.parse import parse_qs, parse_qsl, quote, urlencode, urlsplit, urlunsplit

from playwright.async_api import async_playwright

# make the shared instagram/ folder importable (3- code/ → module folder → instagram/)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import config  # noqa: E402
from pipeline.media import download_record_media  # noqa: E402
from pipeline.logs import setup_logging  # noqa: E402
from pipeline.mention_filter import keep_reason, match, why_rejected  # noqa: E402
from pipeline.store import Store  # noqa: E402


log = logging.getLogger("ig_browser")


# =========================================================
# SAFETY: STOP IF INSTAGRAM WANTS A HUMAN
# =========================================================
BLOCK_URL_PATTERNS = (
    "/accounts/login",
    "/challenge",
    "/accounts/suspended",
    "/checkpoint",
)


class NeedsHumanError(Exception):
    """Instagram logged us out or asked for verification."""


class VisitBudgetSpent(Exception):
    """Reached BROWSER_MAX_VISITS_PER_RUN."""


def human_pause_ms():
    """Random wait so the bot doesn't act on a fixed rhythm."""
    return random.uniform(*config.BROWSER_DELAY_RANGE) * 1000


def check_not_blocked(page):

    if any(p in page.url for p in BLOCK_URL_PATTERNS):

        raise NeedsHumanError(
            f"Instagram needs a human at {page.url} — "
            f"run save_session.py and log in manually."
        )


# =========================================================
# FIND MEDIA IN CAPTURED JSON
# =========================================================
# Instagram's background data comes in a few shapes (older
# "graphql" style and newer "api/v1" style) and changes over
# time. Instead of relying on exact paths, we walk the whole
# JSON and pick out anything that looks like a post or story.
# =========================================================
def looks_like_media(d):

    # a post / story is identified by its posting time or its code
    # (posts on a Tagged tab arrive without a time)
    has_id = "taken_at" in d or "taken_at_timestamp" in d or "code" in d

    has_media = any(
        k in d
        for k in ("image_versions2", "video_versions", "display_url", "carousel_media")
    )

    return has_id and has_media


# Instagram's home-feed recommendations load on most pages — never wanted
SKIPPED_SECTIONS = ("feed__timeline__connection",)


def find_media(obj, found, reel_owner=None):

    if isinstance(obj, dict):

        if looks_like_media(obj):

            # story items don't name their owner — the surrounding "reel" does
            if reel_owner and not obj.get("user") and not obj.get("owner"):
                obj["_reel_owner"] = reel_owner

            found.append(obj)

            return   # don't descend: carousel slides belong to this post

        # a story reel: {"user": {...}, "items": [...]}
        if "items" in obj and isinstance(obj.get("user"), dict):
            reel_owner = obj["user"].get("username") or reel_owner

        for key, value in obj.items():
            if not any(s in key for s in SKIPPED_SECTIONS):
                find_media(value, found, reel_owner)

    elif isinstance(obj, list):

        for item in obj:
            find_media(item, found, reel_owner)


def best_image_url(m):

    candidates = (m.get("image_versions2") or {}).get("candidates") or []

    if candidates:
        return candidates[0].get("url")

    return m.get("display_url")


def best_video_url(m):

    versions = m.get("video_versions") or []

    if versions:
        return versions[0].get("url")

    return m.get("video_url")


def is_video(m):
    """True for videos even when the video link itself wasn't sent (e.g. profile grid)."""

    return bool(
        best_video_url(m)
        or m.get("media_type") == 2
        or m.get("is_video")
        or m.get("product_type") == "clips"
    )


def caption_text(m):

    caption = m.get("caption")

    if isinstance(caption, dict):
        return caption.get("text") or ""

    if isinstance(caption, str):
        return caption

    edges = (m.get("edge_media_to_caption") or {}).get("edges") or []

    return edges[0]["node"]["text"] if edges else ""


def media_kind(m):

    if m.get("expiring_at") or m.get("product_type") == "story":
        return "story"

    if m.get("product_type") == "clips":
        return "reel"

    if m.get("carousel_media") or m.get("edge_sidecar_to_children"):
        return "carousel"

    if is_video(m):
        return "video"

    return "image"


def owner_username(m):

    return (
        (m.get("user") or {}).get("username")
        or (m.get("owner") or {}).get("username")
        or m.get("_reel_owner")
    )


def clean_link(url):
    """
    Unwrap Instagram's redirect (l.instagram.com/?u=...) to the real address
    and drop Facebook's click-tracking id. Campaign tags (utm_*) are kept —
    they often name the campaign.
    """

    if not url:
        return url

    parts = urlsplit(url)

    if parts.netloc.endswith("l.instagram.com"):
        url = parse_qs(parts.query).get("u", [url])[0]
        parts = urlsplit(url)

    query = [(k, v) for k, v in parse_qsl(parts.query) if k != "fbclid"]

    return urlunsplit(parts._replace(query=urlencode(query)))


def music_of(m):
    """The song or original sound of a reel: "title — artist"."""

    clips = m.get("clips_metadata") or {}

    song = (clips.get("music_info") or {}).get("music_asset_info") or {}

    sound = clips.get("original_sound_info") or {}

    if song.get("title"):
        return " — ".join(filter(None, [song["title"], song.get("display_artist")]))

    return sound.get("original_audio_title")


def extras(m):
    """
    Structured extras Instagram stores as data (not pixels): story links, buttons, mentions,
    hashtags, shared posts, collaborators; and about the picture or video itself: people tagged,
    place, music, length, size, Instagram's description of each picture.
    Text drawn onto images/videos is NOT here — the analysis reads that.
    """

    def names(items, *path):
        out = []
        for item in items or []:
            for key in path:
                item = (item or {}).get(key) if isinstance(item, dict) else None
            if item:
                out.append(item)
        return out

    found = {
        "links": [clean_link(u) for u in names(m.get("story_link_stickers"), "story_link", "url")],
        "cta_links": [
            clean_link(link.get("webUri"))
            for cta in m.get("story_cta") or []
            for link in (cta or {}).get("links") or []
            if link.get("webUri")
        ],
        "mentions": names(m.get("reel_mentions"), "user", "username"),
        "hashtags": names(m.get("story_hashtags"), "hashtag", "name"),
        "shared_posts": names(m.get("story_feed_media"), "media_code"),
        "collaborators": names(m.get("coauthor_producers"), "username"),
        "tagged": names((m.get("usertags") or {}).get("in"), "user", "username"),
        "location": (m.get("location") or {}).get("name"),
        "music": music_of(m),
        "duration_s": m.get("video_duration"),
        "size": f"{m['original_width']}x{m['original_height']}" if m.get("original_width") else None,
        "picture_descriptions": [
            s["accessibility_caption"] for s in (m.get("carousel_media") or [m]) if s.get("accessibility_caption")
        ],
    }

    found = {k: v for k, v in found.items() if v}

    return json.dumps(found, ensure_ascii=False) if found else None


def belongs_to(m, handle):
    """Posted by the bank, or a collaboration post the bank co-authored."""

    handle = handle.lower()

    owner = owner_username(m)

    if not owner or owner.lower() == handle:
        return True

    coauthors = (m.get("coauthor_producers") or []) + (m.get("invited_coauthor_producers") or [])

    return any((u.get("username") or "").lower() == handle for u in coauthors)


def is_pinned(m):
    return bool(m.get("timeline_pinned_user_ids"))


def parse_json_body(text):
    """
    Instagram sends post data labelled as JSON *or* as JavaScript,
    sometimes with a 'for (;;);' prefix or as one JSON object per line.
    Returns the parsed data, or None if it isn't JSON.
    """

    text = text.strip()

    if text.startswith("for (;;);"):
        text = text[len("for (;;);"):]

    try:
        return json.loads(text)
    except ValueError:
        pass

    parts = []

    for line in text.splitlines():
        try:
            parts.append(json.loads(line))
        except ValueError:
            continue

    return parts or None


def first_number(*values):
    """First value that is a number — keeps a real 0 (unlike 'a or b')."""

    return next((v for v in values if isinstance(v, (int, float))), None)


def reposts_of(m):
    """Instagram sends the repost field as empty (null) when a post has 0 reposts."""

    if "media_repost_count" not in m:
        return None   # field not sent at all → unknown

    return first_number(m.get("media_repost_count")) or 0


def to_iso(ts):

    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat() if ts else None


def to_record(m, bank_id):
    """Convert one raw Instagram media object into the standard post record."""

    children = m.get("carousel_media") or [
        e["node"] for e in (m.get("edge_sidecar_to_children") or {}).get("edges", [])
    ]

    slides = children or [m]

    kind = media_kind(m)

    instagram_id = str(m.get("pk") or m.get("id") or "").split("_")[0]

    shortcode = m.get("code") or m.get("shortcode")

    if kind == "story" or not shortcode:
        shortcode = f"story_{instagram_id}" if instagram_id else None

    return {
        "shortcode": shortcode,
        "bank_id": bank_id,
        "instagram_id": instagram_id,
        "kind": kind,
        "posted_at_utc": to_iso(m.get("taken_at") or m.get("taken_at_timestamp")),
        "expires_at_utc": to_iso(m.get("expiring_at")),
        "caption": caption_text(m),
        "likes": first_number(
            m.get("like_count"), (m.get("edge_media_preview_like") or {}).get("count")
        ),
        "comments": first_number(
            m.get("comment_count"), (m.get("edge_media_to_comment") or {}).get("count")
        ),
        "views": None,                          # not visible in the browser — API only
        "reposts": reposts_of(m),
        "extras": extras(m),
        "media": [
            {
                "type": "video" if is_video(s) else "image",
                # a video without its link stays url=None → flagged as a missing video
                "url": best_video_url(s) if is_video(s) else best_image_url(s),
                "thumbnail_url": best_image_url(s),
            }
            for s in slides
        ],
        "source": "browser",
    }


def records_from_captured(captured, bank_id, handle, include_pinned=True):
    """All standard records found in captured responses that belong to this bank."""

    media_objects = []

    for c in captured:
        find_media(c["body"], media_objects)

    records = {}

    for m in media_objects:

        if not belongs_to(m, handle):
            continue   # skip suggested/recommended posts from other accounts

        if not include_pinned and is_pinned(m):
            continue

        record = to_record(m, bank_id)

        if record["shortcode"]:
            records[record["shortcode"]] = record

    return list(records.values())


def story_records(captured, bank):
    return [
        r for r in records_from_captured(captured, bank["id"], bank["instagram"]["handle"])
        if r["kind"] == "story"
    ]


# =========================================================
# MENTIONS — posts by OTHER users about a bank
# =========================================================
SEARCH_URL = "https://www.instagram.com/explore/search/keyword/?q="

SHORTCODE_LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"

INSTAGRAM_EPOCH_MS = 1314220021721   # the start of Instagram's post numbering


def date_from_shortcode(code):
    """When a post was published, from its shortcode: it encodes a number that starts with the time.
    Tagged-tab pages send no date. Returns None for anything that isn't a real shortcode."""

    if len(code or "") != 11 or set(code) - set(SHORTCODE_LETTERS):
        return None

    number = 0

    for letter in code:
        number = number * 64 + SHORTCODE_LETTERS.index(letter)

    return to_iso(((number >> 23) + INSTAGRAM_EPOCH_MS) / 1000)


def search_of_today(terms):
    """One search per bank per run, in turn, so the visit limit also leaves room for comments."""

    return [terms[date.today().toordinal() % len(terms)]] if terms else []


def tagged_accounts(m):
    """Accounts the post tags in the photo or names as co-author (lower-case usernames)."""

    tagged = [(t.get("user") or {}).get("username") for t in ((m.get("usertags") or {}).get("in") or [])]

    coauthors = [u.get("username") for u in m.get("coauthor_producers") or []]

    return sorted({(u or "").lower() for u in tagged + coauthors} - {""})


def mentions_from_captured(captured, found_via, page_bank):
    """
    Posts by other users on a search or Tagged-tab page, kept only for the banks they're
    really about (pipeline/mention_filter.py) — noise is never saved, and neither is a post
    older than MENTION_MAX_AGE_DAYS. A post found while searching one bank can be about
    another, so each post is checked against every bank. What was left out is counted in the log.
    """

    oldest = (datetime.now(timezone.utc) - timedelta(days=config.MENTION_MAX_AGE_DAYS)).isoformat()

    left_out = Counter()

    media = []

    for c in captured:
        find_media(c["body"], media)

    mentions = {}

    for m in media:

        author = (owner_username(m) or "").lower()

        if not m.get("code") or not author:
            continue

        # a post on a bank's Tagged tab tags that bank, even when the tag isn't in the data
        tagged = tagged_accounts(m) + ([page_bank["instagram"]["handle"].lower()] if found_via == "tagged" else [])

        post = {"author": author, "caption": caption_text(m), "tagged_accounts": tagged}

        posted = to_iso(m.get("taken_at")) or date_from_shortcode(m["code"])

        if posted and posted < oldest:
            left_out["older than the age limit"] += 1
            continue

        banks = [(bank, match(post, bank)) for bank in config.BANKS]

        if not any(matched for _, matched in banks):
            left_out[why_rejected(post)] += 1

        for bank, matched in banks:

            if not matched:
                continue

            record = to_record(m, bank["id"])

            mentions[(m["code"], bank["id"])] = {
                "shortcode": m["code"],
                "bank_id": bank["id"],
                "author": author,
                "found_via": found_via,
                "kind": record["kind"],
                "posted_at_utc": posted,
                "caption": post["caption"],
                "likes": record["likes"],
                "comments": record["comments"],
                "matched_on": matched,
            }

    if left_out:
        log.info("   left out: %s", ", ".join(f"{n} {why}" for why, n in left_out.most_common()))

    return list(mentions.values())


# =========================================================
# COMMENTS
# =========================================================
def looks_like_comment(d):

    return (
        isinstance(d.get("user"), dict)
        and "text" in d
        and "created_at" in d
        and ("pk" in d or "id" in d)
        and not looks_like_media(d)
    )


def find_comments(obj, found, in_comments=False):
    """Collect comment objects — only inside comment sections (so captions don't count)."""

    if isinstance(obj, dict):

        if in_comments and looks_like_comment(obj):
            found.append(obj)

        for key, value in obj.items():
            find_comments(value, found, in_comments or "comment" in key.lower())

    elif isinstance(obj, list):

        for item in obj:
            find_comments(item, found, in_comments)


def to_comment(c, handle):

    username = (c.get("user") or {}).get("username")

    parent = c.get("parent_comment_id")

    return {
        "comment_id": str(c.get("pk") or c.get("id")),
        "parent_id": str(parent) if parent else None,
        "username": username,
        "text": c.get("text"),
        "created_at_utc": to_iso(c.get("created_at")),
        "likes": first_number(c.get("comment_like_count")),
        "replies": first_number(c.get("child_comment_count")),
        "is_bank": (username or "").lower() == handle.lower(),
    }


def comments_from_captured(captured, handle):
    """All comments found, de-duplicated. Capped: the bank's own replies are always kept, and real
    comments go ahead of ones that only tag a friend (giveaway posts have thousands of those)."""

    found = []

    for c in captured:
        find_comments(c["body"], found)

    comments = {}

    for raw in found:
        comment = to_comment(raw, handle)
        comments[comment["comment_id"]] = comment

    comments = sorted(comments.values(), key=lambda c: c["created_at_utc"] or "")

    bank = [c for c in comments if c["is_bank"]]

    others = [c for c in comments if not c["is_bank"]]

    only_tags = lambda c: bool(re.fullmatch(r"(?:@[\w.]+\s*)+", (c["text"] or "").strip()))   # noqa: E731

    return sorted(others, key=only_tags)[: config.COMMENTS_MAX_PER_POST] + bank


def kept_comments(captured, bank, only_this_bank):
    """The comments on another user's post worth keeping for this bank, each with why."""

    comments = comments_from_captured(captured, bank["instagram"]["handle"])

    kept, parents = [], set()

    for c in sorted(comments, key=lambda c: bool(c["parent_id"])):   # threads before their replies

        reason = keep_reason(c, bank, only_this_bank, parents)

        if reason:
            kept.append(dict(c, kept_because=reason))
            parents.add(c["comment_id"])

    return kept


def comment_visit_order(due, others, visits_left):
    """
    Which comment visits to make, in order: recent bank posts, leaving MENTION_COMMENT_VISITS for
    posts by others; then those; then whatever fits of the rest (visits that don't fit carry over).
    """

    reserved = min(config.MENTION_COMMENT_VISITS, len(others))

    recent = [p for p in due if not p["backlog"]]

    backlog = [p for p in due if p["backlog"]]

    first = max(visits_left - reserved, 0)

    return recent[:first] + others[:reserved] + recent[first:] + backlog + others[reserved:]


def small_pause_ms():
    """Short random pause for in-page actions (clicks, scrolling a list)."""
    return random.uniform(1.5, 3.5) * 1000


async def load_more_comments(page, captured, handle):
    """Load more comments and open reply threads (where the bank's answers usually are)."""

    size = page.viewport_size or {"width": 1280, "height": 720}

    nothing_new = 0

    for _ in range(config.COMMENT_LOAD_ROUNDS):

        loaded = len(comments_from_captured(captured, handle))

        # enough, or the post's comments have all loaded: no need to keep scrolling
        if loaded >= config.COMMENTS_MAX_PER_POST or nothing_new >= 2:
            break

        more = page.get_by_role("button", name=re.compile("load more comments", re.I))

        try:
            if await more.count():
                await more.first.click(timeout=5000)
            else:
                # scroll the comment list (right-hand side of the post page)
                await page.mouse.move(size["width"] * 0.75, size["height"] * 0.5)
                await page.mouse.wheel(0, 1500)
        except Exception:
            pass

        await page.wait_for_timeout(small_pause_ms())

        nothing_new = 0 if len(comments_from_captured(captured, handle)) > loaded else nothing_new + 1

    replies = page.get_by_text(re.compile(r"view (all )?\d*\s*repl", re.I))

    labels = await replies.all_inner_texts()

    # the busiest threads first
    busiest = sorted(labels, key=lambda label: -int((re.search(r"\d+", label) or [0])[0]))

    for label in busiest[: config.COMMENT_REPLY_EXPANSIONS]:

        try:
            await page.get_by_text(label, exact=True).first.click(timeout=5000)
            await page.wait_for_timeout(small_pause_ms())
        except Exception:
            continue


async def capture_embedded(page, captured):
    """
    Some data (e.g. stories) is built into the page itself instead of being
    loaded in the background. Read those embedded JSON blocks too.
    """

    try:
        scripts = await page.eval_on_selector_all(
            'script[type="application/json"]', "els => els.map(e => e.textContent)"
        )
    except Exception:
        return

    for text in scripts:

        if not any(mark in (text or "") for mark in ("taken_at", "comments__connection", "comments_connection")):
            continue   # no post, story or comment data in this block

        body = parse_json_body(text)

        if body is not None:
            captured.append({"url": f"embedded:{page.url}", "body": body})


class PostGone(Exception):
    """Instagram shows "this page isn't available": deleted or hidden. Not a failure of the collector."""


async def stop_if_gone(page):

    if await page.get_by_text("Sorry, this page isn't available").count():
        raise PostGone()


VIEW_STORY_TEXT = re.compile(r"view stor(y|ies)", re.I)


async def click_view_story(page):
    """Click Instagram's 'View story' prompt, however it is built."""

    candidates = (
        page.get_by_role("button", name=VIEW_STORY_TEXT),
        page.get_by_role("link", name=VIEW_STORY_TEXT),
        page.get_by_text(VIEW_STORY_TEXT),
    )

    for locator in candidates:

        try:

            if await locator.count():

                await locator.first.click(timeout=5000)

                await page.wait_for_timeout(human_pause_ms())

                return True

        except Exception:
            continue

    log.info("   no 'View story' prompt found — continuing")

    return False


# =========================================================
# THE COLLECTOR
# =========================================================
class BrowserCollector:

    def __init__(self, store, download=config.DOWNLOAD_MEDIA):

        self.store = store

        self.download = download

        self.visits = 0

        self.context = None

    # -----------------------------------------------------
    # one page visit with network capture
    # -----------------------------------------------------
    async def _visit(self, url, scrolls=0, stop_shortcodes=None, bank=None, cutoff=None):

        if self.visits >= config.BROWSER_MAX_VISITS_PER_RUN:
            raise VisitBudgetSpent()

        self.visits += 1

        captured = []

        async def on_response(response):

            if "instagram.com" not in response.url:
                return

            if "/api/" not in response.url and "/graphql" not in response.url:
                return

            content_type = response.headers.get("content-type") or ""

            # post data arrives labelled as JSON *or* JavaScript
            if "json" not in content_type and "javascript" not in content_type:
                return

            try:
                body = parse_json_body(await response.text())
            except Exception:
                return   # some responses close before they can be read

            if body is not None:
                captured.append({"url": response.url, "body": body})

        page = await self.context.new_page()

        page.on("response", on_response)

        try:

            await page.goto(url, wait_until="domcontentloaded", timeout=120000)

            await page.wait_for_timeout(human_pause_ms())

            check_not_blocked(page)

            await capture_embedded(page, captured)

            previous_count = -1

            no_new_posts = 0

            for _ in range(scrolls):

                if bank:

                    # pinned posts are old but sit at the top — ignore them here
                    loaded = records_from_captured(
                        captured, bank["id"], bank["instagram"]["handle"],
                        include_pinned=False,
                    )

                    seen = {r["shortcode"] for r in loaded}

                    dates = [r["posted_at_utc"] for r in loaded if r["posted_at_utc"]]

                    # stop once BOTH: posts already saved are reached (nothing new is
                    # skipped) AND the engagement window is covered (recent posts re-read)
                    reached_known = stop_shortcodes is None or bool(seen & stop_shortcodes)

                    covered_window = cutoff is None or (dates and min(dates) < cutoff)

                    if reached_known and covered_window:
                        log.info("   caught up and covered the last %d days — stopping scroll",
                                 config.ENGAGEMENT_TRACK_DAYS)
                        break

                    # end of profile (nothing new after several scrolls)
                    no_new_posts = no_new_posts + 1 if len(seen) == previous_count else 0

                    if no_new_posts >= 3:
                        log.info("   no more posts loading — stopping scroll")
                        break

                    previous_count = len(seen)

                await page.mouse.wheel(0, random.randint(1500, 3500))

                # make sure we reach the true bottom so the next batch loads
                await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")

                await page.wait_for_timeout(human_pause_ms())

            return captured, page

        except Exception:

            await page.close()

            raise

    # -----------------------------------------------------
    # save raw responses + records, log the run
    # -----------------------------------------------------
    def _save(self, bank, task, captured):

        self._save_raw(bank, task, captured)

        records = records_from_captured(captured, bank["id"], bank["instagram"]["handle"])

        if task == "stories":
            records = [r for r in records if r["kind"] == "story"]
        else:
            records = [r for r in records if r["kind"] != "story"]

        if records and self.download:
            log.info("   found %d items — downloading media...", len(records))

        for n, record in enumerate(records, start=1):

            if self.download:

                download_record_media(record)

                if n % 10 == 0 or n == len(records):
                    log.info("   downloaded %d/%d", n, len(records))

            self.store.upsert(record)

        return records

    def _save_raw(self, bank, task, captured):
        """Keep exactly what Instagram sent, compressed (8- data/raw/browser/<bank>/<date>/)."""

        raw_folder = os.path.join(config.RAW_DIR, "browser", bank["id"], datetime.now().strftime("%Y_%m_%d"))

        os.makedirs(raw_folder, exist_ok=True)

        with gzip.open(os.path.join(raw_folder, f"{task}_{datetime.now():%H%M%S}.json.gz"), "wt", encoding="utf-8") as f:
            json.dump(captured, f, ensure_ascii=False)

    async def _debug_screenshot(self, page, bank, task):
        """Save what the browser was showing, to diagnose 0-result runs."""

        path = os.path.join(
            config.LOG_DIR, f"{bank['id']}_{task}_{datetime.now():%Y_%m_%d_%H%M%S}.png"
        )

        try:
            await page.screenshot(path=path)
            log.warning("   screenshot saved -> %s", path)
        except Exception as e:
            log.warning("   screenshot failed: %s", e)

    async def _run_task(self, bank, task, coro_factory):

        # visit limit reached → don't start (and don't log a "failed" run); carries over
        if self.visits >= config.BROWSER_MAX_VISITS_PER_RUN:
            raise VisitBudgetSpent()

        run_id = self.store.start_run(bank["id"], "browser", task)

        try:

            records = await coro_factory()

            # 0 posts on a profile usually means something broke. 0 stories, mentions or comments
            # can be normal: Instagram counts comments it hides. A format change is caught run-wide (pipeline/audit.py)
            ok = bool(records) or task in ("stories", "mentions", "comments", "mention_comments")

            error = None if ok else "0 items found — check account or data format"

            self.store.finish_run(run_id, len(records), ok, error)

            level = logging.INFO if ok else logging.WARNING

            log.log(level, "   %s/%s: %d items%s", bank["id"], task, len(records),
                    "" if ok else "  ⚠️  " + error)

            return records

        except (NeedsHumanError, VisitBudgetSpent) as e:

            self.store.finish_run(run_id, 0, False, type(e).__name__)

            raise

        except PostGone:

            self.store.finish_run(run_id, 0, True, "PostGone")

            log.info("   the post is no longer on Instagram: its comments won't be visited again")

            return []

        except Exception as e:

            self.store.finish_run(run_id, 0, False, str(e))

            log.error("   %s/%s failed: %s", bank["id"], task, e)   # move on to the next bank

            return []

    # -----------------------------------------------------
    # tasks
    # -----------------------------------------------------
    async def collect_profile(self, bank):

        async def work():

            log.info("Profile @%s", bank["instagram"]["handle"])

            first_visit = self.store.oldest_post(bank["id"]) is None

            # scroll back over the last ENGAGEMENT_TRACK_DAYS (re-reads likes/reposts)
            # and, for a known bank, until posts already saved are reached
            cutoff = (
                datetime.now(timezone.utc) - timedelta(days=config.ENGAGEMENT_TRACK_DAYS)
            ).isoformat()

            stop_shortcodes = None if first_visit else self.store.known_shortcodes(bank["id"])

            captured, page = await self._visit(
                f"https://www.instagram.com/{bank['instagram']['handle']}/",
                scrolls=config.BROWSER_MAX_SCROLLS,
                stop_shortcodes=stop_shortcodes,
                bank=bank,
                cutoff=cutoff,
            )

            records = self._save(bank, "profile", captured)

            if not records:
                await self._debug_screenshot(page, bank, "profile")

            await page.close()

            return records

        return await self._run_task(bank, "profile", work)

    async def collect_stories(self, bank):

        handle = bank["instagram"]["handle"]

        async def work():

            log.info("Stories @%s", handle)

            captured, page = await self._visit(f"https://www.instagram.com/stories/{handle}/")

            try:

                # no active stories → Instagram sends us back to the profile
                if "/stories/" not in page.url:
                    log.info("   no active stories")
                    return []

                # Instagram asks "View story?" before playing — click it
                if not story_records(captured, bank):
                    await click_view_story(page)

                # wait for the story data to arrive (background or built into the page)
                for _ in range(30):

                    if story_records(captured, bank):
                        break

                    await capture_embedded(page, captured)

                    await page.wait_for_timeout(500)

                records = self._save(bank, "stories", captured)

                if not records:

                    await self._debug_screenshot(page, bank, "stories")

                    # a story ring was there but nothing was captured → retry next run
                    raise RuntimeError("story viewer opened but no story data was captured")

                return records

            finally:

                await page.close()

        return await self._run_task(bank, "stories", work)

    async def collect_post(self, bank, shortcode):

        async def work():

            log.info("Post %s (@%s)", shortcode, bank["instagram"]["handle"])

            captured, page = await self._visit(config.POST_URL.format(shortcode))

            await page.close()

            records = self._save(bank, "post", captured)

            return [r for r in records if r["shortcode"] == shortcode]

        return await self._run_task(bank, "post", work)

    async def collect_mentions(self, bank):
        """Posts by other users about the bank: Instagram search + the bank's Tagged tab."""

        ig = bank["instagram"]

        async def work():

            pages = [("search", SEARCH_URL + quote(q), 2)
                     for q in search_of_today((ig.get("mentions") or {}).get("search"))]

            pages.append(("tagged", f"https://www.instagram.com/{ig['handle']}/tagged/", 0))

            found = {}

            for found_via, url, scrolls in pages:

                log.info("Mentions: %s", url)

                captured, page = await self._visit(url, scrolls=scrolls)

                await page.close()

                self._save_raw(bank, "mentions", captured)

                for m in mentions_from_captured(captured, found_via, bank):
                    found.setdefault((m["shortcode"], m["bank_id"]), m)

                await asyncio.sleep(human_pause_ms() / 1000)

            new = self.store.save_mentions(list(found.values()))

            log.info("   %d posts by others about the banks found via @%s's pages (%d new)", len(found), ig["handle"], new)

            return list(found.values())

        return await self._run_task(bank, "mentions", work)

    async def collect_comments(self, bank, shortcode):
        """Comment text of one post (customer responses + the bank's own replies)."""

        handle = bank["instagram"]["handle"]

        async def work():

            log.info("Comments %s (@%s)", shortcode, handle)

            captured, page = await self._visit(config.POST_URL.format(shortcode))

            self.store.comment_visit_started("posts", shortcode)

            try:

                try:
                    await stop_if_gone(page)
                except PostGone:
                    self.store.post_is_gone("posts", shortcode)
                    raise

                await load_more_comments(page, captured, handle)

                self._save(bank, "comments", captured)   # raw data + refreshed post numbers

                comments = comments_from_captured(captured, handle)

                if not comments:   # not marked as done, so the visit is tried again, up to COMMENT_VISIT_ATTEMPTS
                    log.info("   Instagram showed none of this post's comments (hidden or removed)")
                    return []

                new = self.store.save_comments(shortcode, bank["id"], comments)

                bank_replies = sum(1 for c in comments if c["is_bank"])

                log.info("   %d comments (%d new, %d by the bank)", len(comments), new, bank_replies)

                return comments

            finally:

                await page.close()

        return await self._run_task(bank, "comments", work)

    async def collect_mention_comments(self, post):
        """Comments on a post by another user, kept per bank by the noise rules (pipeline/mention_filter.py)."""

        shortcode = post["shortcode"]

        banks = [config.BANKS_BY_ID[b] for b in self.store.banks_of_mention(shortcode)]

        async def work():

            log.info("Comments on a post by others: %s (%s)", shortcode, ", ".join(b["id"] for b in banks))

            captured, page = await self._visit(config.POST_URL.format(shortcode))

            self.store.comment_visit_started("mentions", shortcode)

            try:

                try:
                    await stop_if_gone(page)
                except PostGone:
                    self.store.post_is_gone("mentions", shortcode)
                    raise

                await load_more_comments(page, captured, banks[0]["instagram"]["handle"])

            finally:

                await page.close()

            self._save_raw(banks[0], "mention_comments", captured)

            kept = {b["id"]: kept_comments(captured, b, len(banks) == 1) for b in banks}

            found = comments_from_captured(captured, banks[0]["instagram"]["handle"])

            if found:   # nothing found: not marked as done, so the visit is tried again
                new = self.store.save_mention_comments(shortcode, kept)
                log.info("   %d comments read, %d kept (%d new)", len(found), sum(map(len, kept.values())), new)

            return [c for comments in kept.values() for c in comments]

        return await self._run_task(banks[0], "mention_comments", work)

    # -----------------------------------------------------
    # session check
    # -----------------------------------------------------
    async def ensure_logged_in(self):

        page = await self.context.new_page()

        try:

            await page.goto("https://www.instagram.com/", wait_until="domcontentloaded",
                            timeout=120000)

            await page.wait_for_timeout(human_pause_ms())

            check_not_blocked(page)

            cookies = await self.context.cookies("https://www.instagram.com")

            if not any(c["name"] == "sessionid" for c in cookies):
                raise NeedsHumanError("Session expired — run save_session.py again.")

        finally:

            await page.close()

    # -----------------------------------------------------
    # main entry: fill the gaps (priority order)
    # -----------------------------------------------------
    async def fill(self, banks, gaps, steps=("stories", "profiles", "videos", "mentions", "comments")):

        by_id = {b["id"]: b for b in banks}

        # 1. stories first — they disappear after 24h
        for bank_id in gaps["stories"]:
            await self.collect_stories(by_id[bank_id])
            await asyncio.sleep(human_pause_ms() / 1000)

        # 2. banks with no recent profile collection
        for bank_id in gaps["profiles"]:
            await self.collect_profile(by_id[bank_id])
            await asyncio.sleep(human_pause_ms() / 1000)

        # 3. withheld videos — re-checked now, since profile visits
        #    may have filled some and flagged new ones
        if "videos" in steps:
            for gap in self.store.missing_videos(set(by_id)):
                await self.collect_post(by_id[gap["bank_id"]], gap["shortcode"])
                await asyncio.sleep(human_pause_ms() / 1000)

        # 4. what other users post about the bank (the API can't search other users)
        if "mentions" in steps:
            for bank_id in gaps.get("mentions", []):
                await self.collect_mentions(by_id[bank_id])
                await asyncio.sleep(human_pause_ms() / 1000)

        # 5. comment text — the API never provides it (checked again now,
        #    since this run may have updated comment counts)
        if "comments" not in steps:
            return

        visits = comment_visit_order(self.store.posts_needing_comments(set(by_id)),
                                     self.store.mentions_needing_comments(set(by_id)),
                                     config.BROWSER_MAX_VISITS_PER_RUN - self.visits)

        for post in visits:

            if "bank_ids" in post:
                await self.collect_mention_comments(post)
            else:
                await self.collect_comments(by_id[post["bank_id"]], post["shortcode"])

            await asyncio.sleep(human_pause_ms() / 1000)

    async def open_browser(self, p):
        """
        Open the permanent browser profile. On the very first run, copy the
        login from the old cookie file into it, so no new login is needed.
        """

        first_time = not os.path.isdir(config.BROWSER_PROFILE_DIR)

        if first_time and not os.path.exists(config.SESSION_FILE):
            return None

        self.context = await p.chromium.launch_persistent_context(
            config.BROWSER_PROFILE_DIR, headless=config.HEADLESS
        )

        if first_time:

            with open(config.SESSION_FILE, encoding="utf-8") as f:
                cookies = json.load(f).get("cookies", [])

            await self.context.add_cookies(cookies)

            log.info("Copied saved login into the permanent browser profile.")

        return self.context

    async def run(self, banks, gaps, steps=("stories", "profiles", "videos", "mentions", "comments")):

        async with async_playwright() as p:

            if await self.open_browser(p) is None:

                log.error("❌ No saved login. Run save_session.py once first.")

                return config.NEEDS_HUMAN_EXIT_CODE

            exit_code = 0

            try:

                await self.ensure_logged_in()

                await self.fill(banks, gaps, steps)

            except NeedsHumanError as e:

                log.critical("🛑 STOPPED — %s", e)   # never push past a login check

                exit_code = config.NEEDS_HUMAN_EXIT_CODE

            except VisitBudgetSpent:

                log.warning("Visit limit (%d) reached — remaining gaps carry over to next run.",
                            config.BROWSER_MAX_VISITS_PER_RUN)

            # the profile keeps the login automatically; also refresh the cookie backup
            if exit_code == 0:
                await self.context.storage_state(path=config.SESSION_FILE)

            await self.context.close()

        log.info("Done — %d page visits.", self.visits)

        return exit_code


# =========================================================
# RUN
# =========================================================
def main():

    parser = argparse.ArgumentParser(description="Instagram browser collector (Module 2)")

    parser.add_argument("--profile", nargs="+", metavar="BANK_ID",
                        help="force profile collection for these banks")

    parser.add_argument("--stories", nargs="+", metavar="BANK_ID",
                        help="force stories collection for these banks")

    parser.add_argument("--mentions", nargs="+", metavar="BANK_ID",
                        help="force a mentions search for these banks")

    parser.add_argument("--no-download", action="store_true", help="skip media downloads")

    parser.add_argument("--after-api", action="store_true",
                        help="only what's known once the API has run: withheld videos "
                             "and banks the API just failed on (3- main.py runs this last)")

    args = parser.parse_args()

    setup_logging("Browser", "browser")

    store = Store()

    banks = config.BANKS

    for bank_id in (args.profile or []) + (args.stories or []) + (args.mentions or []):

        if bank_id not in config.BANKS_BY_ID:
            parser.error(f"unknown bank id '{bank_id}' — see 1- collection_rules.yaml")

    if args.profile or args.stories or args.mentions:

        steps = ("stories", "profiles", "mentions")

        gaps = {"stories": args.stories or [], "profiles": args.profile or [], "videos": [],
                "mentions": args.mentions or [], "comments": []}

    elif args.after_api:

        steps = ("profiles", "videos")

        gaps = {"stories": [], "profiles": store.banks_api_just_failed(banks),
                "videos": store.missing_videos({b["id"] for b in banks}), "mentions": [], "comments": []}

    else:

        steps = ("stories", "profiles", "videos", "mentions", "comments")

        gaps = store.find_gaps(banks)

    log.info("Gaps — stories: %s | profiles: %s | missing videos: %d | mentions: %s | comments due: %d",
             gaps["stories"], gaps["profiles"], len(gaps["videos"]), gaps["mentions"], len(gaps["comments"]))

    collector = BrowserCollector(store, download=not args.no_download)

    exit_code = asyncio.run(collector.run(banks, gaps, steps))

    store.close()

    sys.exit(exit_code)


if __name__ == "__main__":
    main()

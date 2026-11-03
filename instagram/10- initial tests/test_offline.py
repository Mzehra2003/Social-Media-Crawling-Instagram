# =========================================================
# OFFLINE TESTS — no Instagram login or internet needed
# =========================================================
# Run:  python "10- initial tests/test_offline.py"
# Checks the database merge rules, gap finding and the
# browser collector's parsing, using sample Instagram data.
# =========================================================
import asyncio
import importlib.util
import json
import os
import sys
import tempfile

sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # Windows console

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import config  # noqa: E402
from pipeline.store import Store  # noqa: E402

spec = importlib.util.spec_from_file_location(
    "ig_browser", config.MODULE_2_SCRIPT
)
ig_browser = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ig_browser)


TMP = tempfile.mkdtemp()
config.RAW_DIR = os.path.join(TMP, "raw")

BANK = {"id": "adcb", "instagram": {"handle": "adcb_official", "stories": True}}


# ---------------------------------------------------------
# sample Instagram responses (both data formats)
# ---------------------------------------------------------
V1_PROFILE = {"items": [
    {"code": "REEL1", "pk": 1, "taken_at": 1790000000, "product_type": "clips",
     "caption": {"text": "AED 800 cashback"}, "like_count": 5, "comment_count": 1,
     "user": {"username": "adcb_official"},
     "image_versions2": {"candidates": [{"url": "http://cover"}]}},          # grid: no video link
    {"code": "CAR1", "pk": 2, "taken_at": 1790000100, "media_type": 8,
     "user": {"username": "adcb_official"},
     "image_versions2": {"candidates": [{"url": "http://cover2"}]},
     "carousel_media": [
         {"taken_at": 1, "media_type": 1, "image_versions2": {"candidates": [{"url": "http://s1"}]}},
         {"taken_at": 1, "media_type": 2, "video_versions": [{"url": "http://s2.mp4"}],
          "image_versions2": {"candidates": [{"url": "http://s2.jpg"}]}}]},
    {"code": "OTHER", "pk": 3, "taken_at": 1790000200, "user": {"username": "someone_else"},
     "image_versions2": {"candidates": [{"url": "x"}]}},
]}

GRAPHQL_PROFILE = {"data": {"user": {"edge_owner_to_timeline_media": {"edges": [{"node": {
    "shortcode": "OLD1", "id": "9", "taken_at_timestamp": 1780000000, "display_url": "http://d",
    "owner": {"username": "adcb_official"},
    "edge_media_to_caption": {"edges": [{"node": {"text": "Youth package"}}]},
    "edge_media_preview_like": {"count": 42}}}]}}}}

STORIES = {"reels": {"1": {"items": [
    {"pk": 77, "id": "77_1", "taken_at": 1790000300, "expiring_at": 1790086700,
     "image_versions2": {"candidates": [{"url": "http://story"}]}}]}}}

POST_PAGE = {"items": [
    {"code": "REEL1", "pk": 1, "taken_at": 1790000000, "product_type": "clips",
     "user": {"username": "adcb_official"},
     "video_versions": [{"url": "http://reel1.mp4"}],
     "image_versions2": {"candidates": [{"url": "http://cover"}]}}]}


def captured(*bodies):
    return [{"url": "https://www.instagram.com/api/v1/x", "body": b} for b in bodies]


def check(name, condition):
    print(("PASS  " if condition else "FAIL  ") + name)
    if not condition:
        check.failed = True


check.failed = False


# =========================================================
# 1. PARSING
# =========================================================
records = {r["shortcode"]: r for r in ig_browser.records_from_captured(
    captured(V1_PROFILE, GRAPHQL_PROFILE, STORIES), "adcb", "adcb_official")}

check("other accounts' posts are skipped", "OTHER" not in records)
check("both data formats parsed", {"REEL1", "CAR1", "OLD1"} <= set(records))
check("story keyed as story_<id>", "story_77" in records and records["story_77"]["kind"] == "story")
check("reel detected", records["REEL1"]["kind"] == "reel")
check("reel without video link → url None", records["REEL1"]["media"][0]["url"] is None)
check("carousel has 2 slides (image + video)",
      [m["type"] for m in records["CAR1"]["media"]] == ["image", "video"])
check("graphql caption + likes", records["OLD1"]["caption"] == "Youth package"
      and records["OLD1"]["likes"] == 42)
zero = ig_browser.to_record({"code": "Z", "taken_at": 1, "like_count": 0, "comment_count": 0,
                             "image_versions2": {"candidates": [{"url": "x"}]}}, "adcb")
check("0 likes / 0 comments stay 0 (not blank)", zero["likes"] == 0 and zero["comments"] == 0)
check("timestamps are UTC ISO", records["REEL1"]["posted_at_utc"].endswith("+00:00"))


COLLAB = {"items": [
    {"code": "COLLAB1", "pk": 5, "taken_at": 1790000400, "media_type": 2,
     "user": {"username": "mclaren_abudhabi"},
     "coauthor_producers": [{"username": "adcb_official"}],
     "video_versions": [{"url": "http://collab.mp4"}],
     "image_versions2": {"candidates": [{"url": "http://c"}]}},
    {"code": "PINNED1", "pk": 6, "taken_at": 1700000000, "media_type": 1,
     "timeline_pinned_user_ids": [123], "user": {"username": "adcb_official"},
     "image_versions2": {"candidates": [{"url": "http://p"}]}},
]}

collab = {r["shortcode"] for r in ig_browser.records_from_captured(
    captured(COLLAB), "adcb", "adcb_official")}
check("collaboration posts co-authored by the bank are kept", "COLLAB1" in collab)

no_pinned = {r["shortcode"] for r in ig_browser.records_from_captured(
    captured(COLLAB), "adcb", "adcb_official", include_pinned=False)}
check("pinned posts can be excluded (scroll-stop check)", "PINNED1" not in no_pinned
      and "PINNED1" in collab)

TRAY = {"reels_media": [
    {"user": {"username": "adcb_official"}, "items": [
        {"pk": 81, "taken_at": 1790000500, "expiring_at": 1790086900, "media_type": 2,
         "video_versions": [{"url": "http://s.mp4"}],
         "story_link_stickers": [{"story_link": {"url": "https://adcb.com/offer"}}],
         "reel_mentions": [{"user": {"username": "partner"}}],
         "story_feed_media": [{"media_code": "REEL1"}]}]},
    {"user": {"username": "random_account"}, "items": [
        {"pk": 82, "taken_at": 1790000600, "expiring_at": 1790087000,
         "image_versions2": {"candidates": [{"url": "http://other"}]}}]},
]}

tray = {r["shortcode"]: r for r in ig_browser.records_from_captured(
    captured(TRAY), "adcb", "adcb_official")}
check("story from the bank kept", "story_81" in tray)
check("other accounts' stories (viewer auto-advance) skipped", "story_82" not in tray)
check("story video captured", tray["story_81"]["media"][0] == {
    "type": "video", "url": "http://s.mp4", "thumbnail_url": None})
check("story extras: link, mention, shared reel", json.loads(tray["story_81"]["extras"]) == {
    "links": ["https://adcb.com/offer"], "mentions": ["partner"], "shared_posts": ["REEL1"]})
check("collab post extras list collaborators",
      json.loads(next(r for r in ig_browser.records_from_captured(
          captured(COLLAB), "adcb", "adcb_official") if r["shortcode"] == "COLLAB1")["extras"])
      == {"collaborators": ["adcb_official"]})

check("Instagram redirect links unwrapped, tracking id dropped, campaign tags kept",
      ig_browser.clean_link(
          "https://l.instagram.com/?u=https%3A%2F%2Fwww.emiratesnbd.com%2Fen%2Fcampaigns%2Fmega-cashback"
          "%3Futm_campaign%3Dmega%26fbclid%3DXYZ&e=ABC")
      == "https://www.emiratesnbd.com/en/campaigns/mega-cashback?utm_campaign=mega")

check("JSON body parsed", ig_browser.parse_json_body('{"a": 1}') == {"a": 1})
check("'for (;;);' prefix stripped", ig_browser.parse_json_body('for (;;);{"a": 1}') == {"a": 1})
check("one-object-per-line parsed", ig_browser.parse_json_body('{"a":1}\n{"b":2}') == [{"a": 1}, {"b": 2}])
check("non-JSON ignored", ig_browser.parse_json_body("console.log('x')") is None)


# =========================================================
# 2. STORE — merge rules
# =========================================================
store = Store(os.path.join(TMP, "test.db"))

store.upsert(records["REEL1"])
store.upsert(records["REEL1"])
count = store.db.execute("SELECT COUNT(*) FROM posts WHERE shortcode='REEL1'").fetchone()[0]
check("saving twice keeps one record", count == 1)

check("reel without video link is a missing-video gap",
      [g["shortcode"] for g in store.missing_videos()] == ["REEL1"])

api_record = dict(records["REEL1"], source="api", caption="API caption", likes=999, media=[])
store.upsert(api_record)
row = store.db.execute("SELECT * FROM posts WHERE shortcode='REEL1'").fetchone()
check("API overwrites caption and likes", row["caption"] == "API caption" and row["likes"] == 999)
check("sources tracks both collectors", row["sources"] == "api,browser")

browser_again = dict(records["REEL1"], caption="browser caption", likes=1)
store.upsert(browser_again)
row = store.db.execute("SELECT * FROM posts WHERE shortcode='REEL1'").fetchone()
check("browser never overwrites API values", row["caption"] == "API caption" and row["likes"] == 999)

store.upsert({"shortcode": "APIONLY", "bank_id": "adcb", "kind": "reel", "source": "api",
              "caption": "withheld video", "media": [{"type": "video", "url": None,
                                                     "thumbnail_url": "http://t"}]})
store.upsert({"shortcode": "APIONLY", "bank_id": "adcb", "source": "browser",
              "caption": "ignored", "media": [{"type": "video", "url": "http://real.mp4"}]})
media = store.db.execute("SELECT * FROM media WHERE shortcode='APIONLY'").fetchone()
post = store.db.execute("SELECT * FROM posts WHERE shortcode='APIONLY'").fetchone()
check("browser fills API's missing video", media["url"] == "http://real.mp4" and media["missing"] == 0)
check("…but keeps API caption", post["caption"] == "withheld video")
check("media source shows both", media["source"] == "api,browser")


# =========================================================
# 3. STORE — gaps and run log
# =========================================================
gaps = store.find_gaps([BANK])
check("new bank needs stories + profile", gaps["stories"] == ["adcb"] and gaps["profiles"] == ["adcb"])

run = store.start_run("adcb", "api", "profile")
store.finish_run(run, 10, True)
config.BROWSER_TRACKS_REPOSTS = False
gaps = store.find_gaps([BANK])
check("recent API run → no profile gap (repost tracking off)", gaps["profiles"] == [])
config.BROWSER_TRACKS_REPOSTS = True
check("repost tracking on → browser still visits the profile (reposts are browser-only)",
      store.find_gaps([BANK])["profiles"] == ["adcb"])
browser_run = store.start_run("adcb", "browser", "profile")
store.finish_run(browser_run, 12, True)
check("…but not again within 2 hours", store.find_gaps([BANK])["profiles"] == [])
check("stories still a gap (API never provides them)", gaps["stories"] == ["adcb"])

run = store.start_run("adcb", "browser", "stories")
store.finish_run(run, 0, True)
check("stories collected → no stories gap", store.find_gaps([BANK])["stories"] == [])

FAILED_BANK = {"id": "fab", "instagram": {"handle": "fab", "stories": False}}
run = store.start_run("fab", "api", "profile")
store.finish_run(run, 0, False, "token expired")
check("failed API run → bank goes to browser", store.find_gaps([FAILED_BANK])["profiles"] == ["fab"])


# =========================================================
# 4. BROWSER COLLECTOR — save + fill order (browser faked)
# =========================================================
store2 = Store(os.path.join(TMP, "test2.db"))
collector = ig_browser.BrowserCollector(store2, download=False)

saved = collector._save(BANK, "profile", captured(V1_PROFILE, STORIES))
check("profile task saves posts only (no stories)",
      all(r["kind"] != "story" for r in saved) and len(saved) == 2)

saved = collector._save(BANK, "stories", captured(V1_PROFILE, STORIES))
check("stories task saves stories only", [r["kind"] for r in saved] == ["story"])

order = []


class FakePage:

    def __init__(self, url):
        self.url = url

    def get_by_role(self, *a, **k):
        return self

    def get_by_text(self, *a, **k):
        return self

    async def count(self):
        return 0

    async def wait_for_timeout(self, ms):
        pass

    async def screenshot(self, path):
        pass

    async def close(self):
        pass


STORY_BODY = STORIES


async def fake_visit(url, **kwargs):
    order.append(url)
    body = POST_PAGE if "/p/" in url else STORY_BODY if "/stories/" in url else V1_PROFILE
    return captured(body), FakePage(url)


async def no_sleep(_):
    pass


collector._visit = fake_visit
ig_browser.asyncio.sleep = no_sleep
ig_browser.human_pause_ms = lambda: 0

store3 = Store(os.path.join(TMP, "test3.db"))
collector.store = store3
asyncio.run(collector.fill([BANK], store3.find_gaps([BANK])))

check("fill order: stories → profile → missing video",
      order == ["https://www.instagram.com/stories/adcb_official/",
                "https://www.instagram.com/adcb_official/",
                "https://www.instagram.com/p/REEL1/"])
check("missing video filled from post page", store3.missing_videos() == [])

runs = store3.db.execute("SELECT task, ok FROM runs ORDER BY id").fetchall()
check("every task logged as a run", [(r["task"], r["ok"]) for r in runs]
      == [("stories", 1), ("profile", 1), ("post", 1)])


# stories: ring present but no story data → failure (retried next run)
config.LOG_DIR = TMP
store4 = Store(os.path.join(TMP, "test4.db"))
collector.store = store4
STORY_BODY = {"nothing": "here"}
asyncio.run(collector.collect_stories(BANK))
run = store4.db.execute("SELECT ok, error FROM runs").fetchone()
check("story ring but no data → run marked failed", run["ok"] == 0 and "no story data" in run["error"])
check("…so stories stay a gap for the next run", store4.find_gaps([BANK])["stories"] == ["adcb"])


# stories: no active stories (Instagram redirects to the profile) → OK, 0 items
async def redirect_visit(url, **kwargs):
    return captured({}), FakePage("https://www.instagram.com/adcb_official/")

collector._visit = redirect_visit
store5 = Store(os.path.join(TMP, "test5.db"))
collector.store = store5
asyncio.run(collector.collect_stories(BANK))
run = store5.db.execute("SELECT ok, items_found FROM runs").fetchone()
check("no active stories → OK with 0 items", run["ok"] == 1 and run["items_found"] == 0)


# =========================================================
# 5. ENGAGEMENT, REPOSTS, COMMENTS
# =========================================================
from datetime import datetime, timedelta, timezone  # noqa: E402

store6 = Store(os.path.join(TMP, "test6.db"))


def iso_days_ago(n):
    return (datetime.now(timezone.utc) - timedelta(days=n)).isoformat()


base = {"bank_id": "adcb", "kind": "reel", "media": []}
store6.upsert(dict(base, shortcode="P1", source="api", likes=10, comments=3, views=900,
                   posted_at_utc=iso_days_ago(3)))
store6.upsert(dict(base, shortcode="P1", source="browser", likes=11, comments=3, reposts=7))
row = store6.db.execute("SELECT likes, views, reposts FROM posts WHERE shortcode='P1'").fetchone()
check("API keeps likes/views; browser supplies reposts", tuple(row) == (10, 900, 7))
store6.upsert(dict(base, shortcode="P1", source="browser", reposts=9))
check("browser keeps reposts up to date (only source for them)",
      store6.db.execute("SELECT reposts FROM posts WHERE shortcode='P1'").fetchone()[0] == 9)
check("engagement: one reading per collector per run (the browser's second reading replaced its first)",
      [tuple(r) for r in store6.db.execute("SELECT source, reposts FROM engagement WHERE shortcode='P1' ORDER BY source")]
      == [("api", None), ("browser", 9)])
config.RUN_ID = "next-run"
store6.upsert(dict(base, shortcode="P1", source="browser", reposts=12))
check("engagement: every run's reading kept as history",
      store6.db.execute("SELECT COUNT(*) FROM engagement WHERE shortcode='P1'").fetchone()[0] == 3)
store6.upsert(dict(base, shortcode="S1", kind="story", source="browser"))
check("stories have no engagement rows",
      store6.db.execute("SELECT COUNT(*) FROM engagement WHERE shortcode='S1'").fetchone()[0] == 0)

# which posts need comment text
store6.upsert(dict(base, shortcode="NEWPOST", source="api", comments=5, posted_at_utc=iso_days_ago(1)))
store6.upsert(dict(base, shortcode="NOCOMM", source="api", comments=0, posted_at_utc=iso_days_ago(4)))
store6.upsert(dict(base, shortcode="TOOOLD", source="api", comments=9, posted_at_utc=iso_days_ago(30)))
due = [p["shortcode"] for p in store6.posts_needing_comments({"adcb"})]
check("comments due: 2+ days old, has comments, within 14 days", due == ["P1"])
store6.save_comments("P1", "adcb", [])
check("…not due again right after collecting", store6.posts_needing_comments({"adcb"}) == [])
store6.db.execute("UPDATE posts SET posted_at_utc=?, comments_checked_at_utc=? WHERE shortcode='P1'",
                  (iso_days_ago(8), iso_days_ago(5)))
check("…due again for the final check at 7 days",
      [p["shortcode"] for p in store6.posts_needing_comments({"adcb"})] == ["P1"])

# parsing comments the way Instagram sends them (shape taken from a real post page)
COMMENT_PAGE = {"require": [{"__bbox": {"result": {"data": {
    "xdt_api__v1__media__media_id__comments__connection": {"edges": [
        {"node": {"pk": "c1", "text": "Is this card available for expats?", "created_at": 1793056366,
                  "comment_like_count": 8, "child_comment_count": 1, "parent_comment_id": None,
                  "user": {"username": "customer_a"}}},
        {"node": {"pk": "c2", "text": "Worst app update ever", "created_at": 1793056400,
                  "comment_like_count": 2, "child_comment_count": 0, "parent_comment_id": None,
                  "user": {"username": "customer_b"}}}]}}}}}],
    "caption": {"pk": "cap", "text": "AED 800 cashback", "created_at": 1, "user": {"username": "adcb_official"}}}
REPLIES = {"data": {"xdt_api__v1__media__media_id__comments__parent_comment_id__child_comments__connection": {
    "edges": [{"node": {"pk": "c3", "text": "Yes! DM us for details", "created_at": 1793056500,
                        "comment_like_count": 0, "parent_comment_id": "c1",
                        "user": {"username": "adcb_official"}}}]}}}

parsed = {c["comment_id"]: c for c in ig_browser.comments_from_captured(
    captured(COMMENT_PAGE, REPLIES), "adcb_official")}
check("comments found (top-level + reply)", set(parsed) == {"c1", "c2", "c3"})
check("the post caption is not mistaken for a comment", "cap" not in parsed)
check("reply linked to its parent comment", parsed["c3"]["parent_id"] == "c1")
check("bank's own reply recognised", parsed["c3"]["is_bank"] and not parsed["c1"]["is_bank"])
check("comment fields: text, username, likes, time",
      parsed["c1"]["text"].startswith("Is this card") and parsed["c1"]["username"] == "customer_a"
      and parsed["c1"]["likes"] == 8 and parsed["c1"]["created_at_utc"].endswith("+00:00"))
new_count = store6.save_comments("P1", "adcb", list(parsed.values()))
again = store6.save_comments("P1", "adcb", list(parsed.values()))
check("comments saved once (re-collecting doesn't duplicate)", new_count == 3 and again == 0 and
      store6.db.execute("SELECT COUNT(*) FROM comments").fetchone()[0] == 3)

browser_rec = ig_browser.to_record({"code": "R", "taken_at": 1, "media_repost_count": 12,
                                    "image_versions2": {"candidates": [{"url": "x"}]}}, "adcb")
check("browser reads repost count", browser_rec["reposts"] == 12)


zero_reposts = ig_browser.to_record({"code": "Z", "taken_at": 1, "media_repost_count": None,
                                     "image_versions2": {"candidates": [{"url": "x"}]}}, "adcb")
no_field = ig_browser.to_record({"code": "N", "taken_at": 1,
                                 "image_versions2": {"candidates": [{"url": "x"}]}}, "adcb")
check("repost field sent empty → 0 reposts; field missing → unknown",
      zero_reposts["reposts"] == 0 and no_field["reposts"] is None)


# =========================================================
# 6. MENTIONS — posts by other users about a bank
# =========================================================
MBANK = {"id": "adcb", "instagram": {
    "handle": "adcb", "own_accounts": ["adcb_careers"],
    "mentions": {"search": ["#adcb"], "words": ["adcb", "abu dhabi commercial bank", "بنك أبوظبي التجاري"]}}}

SEARCH = {"data": {"xdt_fbsearch__top_serp_graphql": {"edges": [
    {"node": {"code": "RUN1", "taken_at": 1793000000, "user": {"username": "runner_x"},
              "caption": {"text": "ADCB Pink Run 2026 done ✅ loved it"},
              "image_versions2": {"candidates": [{"url": "u"}]}, "like_count": 40, "comment_count": 2}},
    {"node": {"code": "NOISE", "taken_at": 1793000000, "user": {"username": "someone"},
              "caption": {"text": "Sunset at the beach #dubai #uae"}, "image_versions2": {"candidates": [{"url": "u"}]}}},
    {"node": {"code": "OWN", "taken_at": 1793000000, "user": {"username": "adcb"},
              "caption": {"text": "ADCB news"}, "image_versions2": {"candidates": [{"url": "u"}]}}},
    {"node": {"code": "SUB", "taken_at": 1793000000, "user": {"username": "adcb_careers"},
              "caption": {"text": "Join ADCB"}, "image_versions2": {"candidates": [{"url": "u"}]}}},
    {"node": {"code": "TAG1", "taken_at": 1793000000, "user": {"username": "partner_co"},
              "caption": {"text": "Great evening"}, "usertags": {"in": [{"user": {"username": "adcb"}}]},
              "image_versions2": {"candidates": [{"url": "u"}]}}},
]}},
    "xdt_api__v1__feed__timeline__connection": {"edges": [{"node": {"media": {
        "code": "FEED", "taken_at": 1, "user": {"username": "random"}, "caption": {"text": "ADCB"},
        "image_versions2": {"candidates": [{"url": "u"}]}}}}]}}
TAGGED = {"data": {"xdt_api__v1__usertags__user_id__feed_connection": {"edges": [
    {"node": {"code": "OLDTAG", "user": {"username": "abudhabigp"}, "caption": {"text": "Partnership!"},
              "image_versions2": {"candidates": [{"url": "u"}]}, "like_count": 339}}]}}}

# the collector saves only posts that pass the noise rules (pipeline/mention_filter.py;
# the rules themselves are checked on real cases in 6- analysis/4- check_examples.yaml)
real_banks = config.BANKS
config.BANKS = [MBANK]
found = {m["shortcode"]: m for m in ig_browser.mentions_from_captured(captured(SEARCH), "search", MBANK)}
tagged = ig_browser.mentions_from_captured(captured(TAGGED), "tagged", MBANK)
config.BANKS = real_banks
check("a post that names the bank is saved", "RUN1" in found and found["RUN1"]["author"] == "runner_x")
check("noise is never saved", "NOISE" not in found)
check("the bank's own posts and sub-brand accounts are not 'others'", "OWN" not in found and "SUB" not in found)
check("a post that tags the bank is saved even without naming it", "TAG1" in found)
check("home-feed recommendations are ignored", "FEED" not in found)
check("Tagged tab: posts there count as tagging the bank, even without a posting time",
      [m["shortcode"] for m in tagged] == ["OLDTAG"] and tagged[0]["posted_at_utc"] is None
      and tagged[0]["likes"] == 339 and tagged[0]["found_via"] == "tagged")

store7 = Store(os.path.join(TMP, "test7.db"))
check("posts by others saved once; re-saving only refreshes numbers",
      store7.save_mentions(list(found.values())) == 2 and store7.save_mentions(list(found.values())) == 0
      and store7.db.execute("SELECT COUNT(*) FROM mentions").fetchone()[0] == 2)
MBANK["instagram"]["stories"] = False
check("a bank with mentions configured is due for a search", store7.find_gaps([MBANK])["mentions"] == ["adcb"])
run = store7.start_run("adcb", "browser", "mentions")
store7.finish_run(run, 2, True)
check("…and not again within 12 hours", store7.find_gaps([MBANK])["mentions"] == [])


# ---------------------------------------------------------
# NO DUPLICATES (9- docs/5- DEDUPLICATION.md)
# ---------------------------------------------------------
import sqlite3  # noqa: E402
import threading  # noqa: E402

from pipeline import integrity  # noqa: E402

DEDUP_DB = os.path.join(TMP, "dedup.db")
Store(DEDUP_DB).close()

# two collectors writing the same posts at the same moment (separate connections, like the two processes)
errors = []


def collector(source):
    own = Store(DEDUP_DB)
    try:
        for n in range(30):
            own.upsert({"shortcode": f"RACE{n}", "bank_id": "adcb", "kind": "image", "source": source,
                        "likes": n, "media": [{"type": "image", "url": f"u{n}"}]})
            own.save_comments(f"RACE{n}", "adcb", [{"comment_id": f"c{n}", "text": "hi"}])
    except Exception as e:
        errors.append(e)
    own.close()


threads = [threading.Thread(target=collector, args=(s,)) for s in ("api", "browser")]
[t.start() for t in threads]
[t.join() for t in threads]
dedup = Store(DEDUP_DB)
check("two collectors writing the same posts at once: no errors, one row per post / media item / comment",
      not errors and [dedup.db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("posts", "media", "comments")]
      == [30, 30, 30])
check("…and one engagement reading per post per collector in this run",
      dedup.db.execute("SELECT COUNT(*) FROM engagement").fetchone()[0] == 60)

check("comments seen again: refreshed, not added again",
      dedup.save_comments("RACE0", "adcb", [{"comment_id": "c0", "text": "hi", "likes": 5}]) == 0
      and dedup.db.execute("SELECT likes FROM comments WHERE comment_id = 'c0'").fetchone()[0] == 5)

mention = {"shortcode": "RACE1", "bank_id": "adcb", "author": "forbes", "found_via": "search", "kind": "image",
           "posted_at_utc": None, "caption": "x", "likes": 1, "comments": 0}
check("a bank's own post (e.g. a collaboration) is not saved again as a post by others",
      dedup.save_mentions([mention]) == 0
      and dedup.db.execute("SELECT COUNT(*) FROM mentions").fetchone()[0] == 0)
dedup.save_mentions([dict(mention, shortcode="LATER")])
dedup.upsert({"shortcode": "LATER", "bank_id": "adcb", "kind": "image", "source": "browser", "media": []})
check("…and if the post by others came first, collecting the bank's post removes it",
      dedup.db.execute("SELECT COUNT(*) FROM mentions").fetchone()[0] == 0)

check("data check: clean database → no problems", integrity.problems(dedup.db) == [])
dedup.db.execute("INSERT INTO media (shortcode, position, type) VALUES ('GHOST', 0, 'image')")
check("data check: a loose row is reported", integrity.problems(dedup.db) == ["1 media without its post"])
dedup.close()

# databases from before run ids: repeated readings from one run collapse, then the key is enforced
OLD_DB = os.path.join(TMP, "old.db")
old = sqlite3.connect(OLD_DB)
old.executescript("""CREATE TABLE engagement (shortcode TEXT NOT NULL, collected_at_utc TEXT NOT NULL,
                         source TEXT, likes INTEGER, comments INTEGER, views INTEGER, reposts INTEGER);
                     INSERT INTO engagement VALUES ('P', '2026-10-27T05:30:00+00:00', 'browser', 1, 0, 0, 0);
                     INSERT INTO engagement VALUES ('P', '2026-10-27T05:40:00+00:00', 'browser', 2, 0, 0, 0);
                     INSERT INTO engagement VALUES ('P', '2026-10-28T05:30:00+00:00', 'browser', 3, 0, 0, 0);""")
old.commit()
old.close()
upgraded = Store(OLD_DB)
check("older database upgraded: 2 readings 10 min apart (one run) → 1, next day's reading kept",
      [r[0] for r in upgraded.db.execute("SELECT likes FROM engagement ORDER BY collected_at_utc")] == [2, 3])
try:
    upgraded.db.execute("INSERT INTO engagement (shortcode, collected_at_utc, run_id, source) "
                        "VALUES ('P', 'x', '2026-10-28T05:30:00+00:00', 'browser')")
    check("…and the database itself now refuses a duplicate reading", False)
except sqlite3.IntegrityError:
    check("…and the database itself now refuses a duplicate reading", True)
upgraded.close()


# ---------------------------------------------------------
# RUNNING UNATTENDED (pipeline/unattended.py) — in a temporary folder
# ---------------------------------------------------------
import time  # noqa: E402

from pipeline import unattended  # noqa: E402

config.RUN_LOCK_FILE = os.path.join(TMP, "run.lock")
config.BACKUP_DIR = os.path.join(TMP, "backups")
config.DB_PATH = DEDUP_DB
config.LOG_DIR = os.path.join(TMP, "logs")
os.makedirs(config.LOG_DIR, exist_ok=True)

with unattended.run_lock():
    try:
        with unattended.run_lock():
            check("run lock: a second run while one is in progress stops", False)
    except SystemExit as e:
        check("run lock: a second run while one is in progress stops", e.code == 0)
check("run lock: released when the run ends", not os.path.exists(config.RUN_LOCK_FILE))

open(config.RUN_LOCK_FILE, "w").close()
old = time.time() - (config.RUN_LOCK_HOURS + 1) * 3600
os.utime(config.RUN_LOCK_FILE, (old, old))
with unattended.run_lock():
    taken_over = True
check("run lock: a lock left by a run that died is taken over", taken_over)

config.BACKUPS_KEPT = 2
for minute in range(3):
    os.makedirs(config.BACKUP_DIR, exist_ok=True)
    open(os.path.join(config.BACKUP_DIR, f"intel_2026_01_01_00{minute:02d}.db"), "w").close()
unattended.backup_database()
backups = sorted(os.listdir(config.BACKUP_DIR))
check("backup: a readable copy of the database, only the newest kept",
      len(backups) == 2 and sqlite3.connect(os.path.join(config.BACKUP_DIR, backups[-1]))
      .execute("SELECT COUNT(*) FROM posts").fetchone()[0] > 0)

for name, age_days in (("old.log", config.LOGS_KEPT_DAYS + 1), ("new.log", 1)):
    path = os.path.join(config.LOG_DIR, name)
    open(path, "w").close()
    stamp = time.time() - age_days * 86400
    os.utime(path, (stamp, stamp))
unattended.delete_old_files()
check("old logs deleted, recent ones kept", os.listdir(config.LOG_DIR) == ["new.log"])

config.ALERT_WEBHOOK_URL = None
unattended.alert(["something"])                                 # no URL: nothing sent, no error
config.ALERT_WEBHOOK_URL = "http://127.0.0.1:9/unreachable"
unattended.alert(["something"])                                 # unreachable: reported, never raised
check("alert: no address set or unreachable → the run carries on", True)

# ---------------------------------------------------------
# THE DAILY RUN — what would be registered (nothing is registered by the tests)
# ---------------------------------------------------------
config.RUN_TIME_UAE = "09:00"
script = unattended.windows_task_script(r"C:\\py\\python.exe", r"C:\\repo's\\3- main.py", r"C:\\repo's", 9, 5)
check("schedule, Windows: daily at the set time, catches up if the machine was off, wakes it, never runs twice",
      "-Daily -At 09:05" in script and "-StartWhenAvailable" in script and "-WakeToRun" in script
      and "-MultipleInstances IgnoreNew" in script and "repo''s" in script)
line = unattended.cron_line("/usr/bin/python3", "/opt/repo/instagram/3- main.py", "/opt/repo", 5, 0)
check("schedule, Linux / Mac: daily at the set time", line.startswith("0 5 * * * cd ") and unattended.CRON_TAG in line)
other = "15 3 * * * /usr/bin/other-job"
check("schedule: other cron jobs are kept, ours is replaced, not repeated",
      unattended.crontab_with(f"{other}\n{line}\n", line) == f"{other}\n{line}\n"
      and unattended.crontab_with(f"{other}\n{line}\n") == f"{other}\n")
hour, minute = unattended.local_run_time()
expected = datetime.now(config.UAE).replace(hour=9, minute=0).astimezone()
check("schedule: the UAE time is converted to the machine's clock", (hour, minute) == (expected.hour, expected.minute))
config.BROWSER_PROFILE_DIR = os.path.join(TMP, "no-login-yet")
must_fix, _ = unattended.setup_problems()
check("schedule: a machine with no Instagram login is told what to do, and isn't scheduled",
      any("save_session.py" in p for p in must_fix) and unattended.install_schedule() == 1)


print("\nALL TESTS PASSED" if not check.failed else "\nSOME TESTS FAILED")
sys.exit(1 if check.failed else 0)

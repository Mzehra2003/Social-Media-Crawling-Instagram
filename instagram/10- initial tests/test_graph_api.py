# =========================================================
# MODULE 1 TESTS — no token or internet needed (fake API)
# =========================================================
# Run:  python "10- initial tests/test_graph_api.py"
# =========================================================
import importlib.util
import os
import sys
import tempfile

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import config  # noqa: E402
from pipeline.store import Store  # noqa: E402

spec = importlib.util.spec_from_file_location(
    "ig_graph_api", config.MODULE_1_SCRIPT
)
api = importlib.util.module_from_spec(spec)
spec.loader.exec_module(api)

config.IG_ACCESS_TOKEN = "fake"
config.IG_BUSINESS_ID = "1784"
config.API_CALLS_PER_HOUR = 10 ** 9   # no waiting in tests

TMP = tempfile.mkdtemp()
BANK = {"id": "adcb", "instagram": {"handle": "adcb", "stories": True}}


def check(name, condition):
    print(("PASS  " if condition else "FAIL  ") + name)
    if not condition:
        check.failed = True


check.failed = False


from datetime import datetime, timedelta, timezone  # noqa: E402


def days_ago(n):
    """Graph-API-style timestamp n days before now (tests don't depend on today's date)."""
    return (datetime.now(timezone.utc) - timedelta(days=n)).strftime("%Y-%m-%dT%H:%M:%S+0000")


config.BROWSER_TRACKS_REPOSTS = False   # profile-visit-for-reposts is tested in test_offline.py


def post(code, ts, **extra):
    return {"id": f"id_{code}", "permalink": f"https://www.instagram.com/p/{code}/",
            "timestamp": ts, "media_type": "IMAGE", "media_url": f"http://{code}.jpg",
            "caption": f"caption {code}", "like_count": 5, "comments_count": 0, **extra}


PAGE_1 = {"business_discovery": {"media": {
    "data": [
        post("REEL", days_ago(1), media_type="VIDEO", media_product_type="REELS",
             media_url=None, thumbnail_url="http://thumb.jpg", view_count=3063),                     # withheld video
        post("CAR", days_ago(2), media_type="CAROUSEL_ALBUM",
             children={"data": [{"media_type": "IMAGE", "media_url": "http://s1.jpg"},
                                {"media_type": "VIDEO", "media_url": "http://s2.mp4",
                                 "thumbnail_url": "http://s2.jpg"}]}),
    ],
    "paging": {"cursors": {"after": "CURSOR2"}}}}}

PAGE_2 = {"business_discovery": {"media": {
    "data": [post("OLD", days_ago(20))],
    "paging": {"cursors": {"after": "CURSOR3"}}}}}


class FakeSession:

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, params, timeout):
        self.calls.append(params.get("fields", ""))
        body = self.responses.pop(0)

        class R:
            def json(self_inner):
                return body
        return R()


ME = {"id": "1784", "username": "research_acct"}


# ---------------------------------------------------------
# conversion
# ---------------------------------------------------------
rec = {r["shortcode"]: r for r in (api.to_record(m, "adcb") for m in PAGE_1["business_discovery"]["media"]["data"])}
check("shortcode taken from permalink", set(rec) == {"REEL", "CAR"})
check("reel detected", rec["REEL"]["kind"] == "reel")
check("withheld video → url None", rec["REEL"]["media"][0] == {"type": "video", "url": None,
                                                               "thumbnail_url": "http://thumb.jpg"})
check("carousel slides kept in order", [m["type"] for m in rec["CAR"]["media"]] == ["image", "video"])
check("timestamp converted to UTC ISO", rec["REEL"]["posted_at_utc"].endswith("+00:00"))
check("view count read from the API", rec["REEL"]["views"] == 3063)
check("0 comments stays 0", rec["CAR"]["comments"] == 0)
check("source is api", rec["REEL"]["source"] == "api")
check("reel permalink /reel/ also works", api.shortcode_from("https://www.instagram.com/reel/XYZ/") == "XYZ")


# ---------------------------------------------------------
# full collection (first visit goes back ENGAGEMENT_TRACK_DAYS = 14 days)
# ---------------------------------------------------------
store = Store(os.path.join(TMP, "a.db"))
session = FakeSession([ME, PAGE_1, PAGE_2])
collector = api.GraphAPICollector(store, download=False, session=session)
check("run succeeds", collector.run([BANK]) == 0)
check("first visit: pages back until a post older than 14 days, then stops",
      store.db.execute("SELECT COUNT(*) FROM posts").fetchone()[0] == 3 and len(session.calls) == 3)
check("withheld video becomes a browser gap", [g["shortcode"] for g in store.missing_videos()] == ["REEL"])
gaps = store.find_gaps([BANK])
check("API collected → no profile gap for the browser", gaps["profiles"] == [])
check("stories still a gap (API never has them)", gaps["stories"] == ["adcb"])


# ---------------------------------------------------------
# second run: pages until it reaches known posts AND covers the last 14 days
# ---------------------------------------------------------
NEW_PAGE = {"business_discovery": {"media": {
    "data": [post("NEW", days_ago(0)), post("REEL", days_ago(1), like_count=40, view_count=5000)],
    "paging": {"cursors": {"after": "C"}}}}}
OLDER_PAGE = {"business_discovery": {"media": {
    "data": [post("CAR", days_ago(2)), post("OLD", days_ago(20))],
    "paging": {"cursors": {"after": "D"}}}}}
session = FakeSession([ME, NEW_PAGE, OLDER_PAGE])
collector = api.GraphAPICollector(store, download=False, session=session)
config.RUN_ID = "second-run"
collector.run([BANK])
check("second run re-reads the last 14 days, then stops (2 pages)", len(session.calls) == 3)
history = store.db.execute(
    "SELECT likes, views FROM engagement WHERE shortcode='REEL' ORDER BY rowid").fetchall()
check("engagement history kept: one reading per run, not overwritten",
      [tuple(h) for h in history] == [(5, 3063), (40, 5000)])
check("latest numbers on the post itself", tuple(store.db.execute(
    "SELECT likes, views FROM posts WHERE shortcode='REEL'").fetchone()) == (40, 5000))
check("new post added", store.db.execute("SELECT COUNT(*) FROM posts WHERE shortcode='NEW'").fetchone()[0] == 1)


# ---------------------------------------------------------
# errors
# ---------------------------------------------------------
store2 = Store(os.path.join(TMP, "b.db"))
session = FakeSession([{"error": {"code": 190, "message": "token expired"}}])
code = api.GraphAPICollector(store2, download=False, session=session).run([BANK])
check("expired token → exit code 2 (needs a human)", code == 2)

session = FakeSession([{"error": {"code": 200, "message": "API access blocked."}}])
code = api.GraphAPICollector(store2, download=False, session=session).run([BANK])
check("Meta refuses access on the first check → clean stop, exit code 2 (needs a human), no crash", code == 2)

store3 = Store(os.path.join(TMP, "c.db"))
session = FakeSession([ME, {"error": {"code": 110, "message": "not a business account"}}])
api.GraphAPICollector(store3, download=False, session=session).run([BANK])
check("bank error → run marked failed", store3.db.execute("SELECT ok FROM runs").fetchone()[0] == 0)
check("…so the browser collects that bank", store3.find_gaps([BANK])["profiles"] == ["adcb"])

# API succeeded earlier, then fails now → browser must cover it in THIS run
store3b = Store(os.path.join(TMP, "c2.db"))
ok_run = store3b.start_run("adcb", "api", "profile")
store3b.finish_run(ok_run, 25, True)
fail_run = store3b.start_run("adcb", "api", "profile")
store3b.finish_run(fail_run, 0, False, "boom")
check("latest API attempt failed → browser covers it now, despite an earlier success",
      store3b.find_gaps([BANK])["profiles"] == ["adcb"])
cover = store3b.start_run("adcb", "browser", "profile")
store3b.finish_run(cover, 12, True)
check("…and once the browser has covered it, no gap", store3b.find_gaps([BANK])["profiles"] == [])

import os as _os
_os.environ["IG_SIMULATE_API_FAILURE"] = "adcb"
store3c = Store(os.path.join(TMP, "c3.db"))
api.GraphAPICollector(store3c, download=False, session=FakeSession([ME])).run([BANK])
check("--simulate-api-failure makes the API fail for that bank",
      store3c.db.execute("SELECT ok, error FROM runs").fetchone()[1] == "simulated API failure (test run)")
del _os.environ["IG_SIMULATE_API_FAILURE"]

store4 = Store(os.path.join(TMP, "d.db"))
BANK2 = {"id": "fab", "instagram": {"handle": "fabconnects", "stories": True}}
session = FakeSession([ME, {"error": {"code": 4, "message": "rate limit"}}])
code = api.GraphAPICollector(store4, download=False, session=session).run([BANK, BANK2])
check("rate limit → stops politely (exit 0)", code == 0 and len(session.calls) == 2)
check("…remaining banks fall to the browser", store4.find_gaps([BANK, BANK2])["profiles"] == ["adcb", "fab"])


# ---------------------------------------------------------
# merge with browser data already in the database
# ---------------------------------------------------------
store5 = Store(os.path.join(TMP, "e.db"))
store5.upsert({"shortcode": "REEL", "bank_id": "adcb", "kind": "reel", "source": "browser",
               "caption": "browser caption", "likes": 1,
               "media": [{"type": "video", "url": "http://b.mp4", "local_path": "media/adcb/REEL/video_1.mp4"}]})
store5.upsert(rec["REEL"])
row = store5.db.execute("SELECT caption, likes, sources FROM posts").fetchone()
m = store5.db.execute("SELECT url, local_path, missing FROM media").fetchone()
check("API caption/likes win over browser", row[0] == "caption REEL" and row[1] == 5)
check("browser's downloaded video kept when API withholds it", m[0] == "http://b.mp4" and m[2] == 0)
check("sources shows both", row[2] == "api,browser")


print("\nALL TESTS PASSED" if not check.failed else "\nSOME TESTS FAILED")
sys.exit(1 if check.failed else 0)

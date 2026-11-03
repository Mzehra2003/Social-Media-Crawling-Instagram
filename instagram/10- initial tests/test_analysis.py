# =========================================================
# ANALYSIS TESTS — reading media (no OCR model needed: fake reader)
# =========================================================
# Run:  python "10- initial tests/test_analysis.py"
# =========================================================
import importlib.util
import json
import os
import sys
import tempfile

import cv2
import numpy as np

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import config  # noqa: E402
from pipeline.store import Store  # noqa: E402

spec = importlib.util.spec_from_file_location(
    "read_media", config.READ_MEDIA_SCRIPT
)
rm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rm)


def check(name, condition):
    print(("PASS  " if condition else "FAIL  ") + name)
    if not condition:
        check.failed = True


check.failed = False

TMP = tempfile.mkdtemp()
config.DATA_DIR = TMP


# ---------------------------------------------------------
# cleaning OCR lines
# ---------------------------------------------------------
lines = [
    {"text": "15% off on total bill", "confidence": 0.95},
    {"text": "15%  OFF on total bill", "confidence": 0.90},     # repeat (other frame)
    {"text": "٦٢١٤", "confidence": 0.01},                       # decorative junk
    {"text": "x", "confidence": 0.99},                          # fragment
    {"text": "إعفاء من المرابحة", "confidence": 0.82},
]
check("low-confidence junk, fragments and repeats removed",
      rm.clean_lines(lines) == ["15% off on total bill", "إعفاء من المرابحة"])


# ---------------------------------------------------------
# videos → scenes: a new scene when the picture OR the text on screen changes
# ---------------------------------------------------------
def line(text):
    return {"text": text, "confidence": 0.9}


def write_video(path, frames_per_second):
    writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"mp4v"), 10, (200, 200))
    for frame in frames_per_second:
        for _ in range(10):
            writer.write(frame)
    writer.release()


video = os.path.join(TMP, "v.mp4")
write_video(video, [np.full((200, 200, 3), c, np.uint8) for c in (0, 0, 0, 255, 255, 255, 120, 120)])
reads, scenes = rm.video_scenes(video, lambda frame, at: [line("AED 800 cashback")])
check("video: one scene per picture change (3 pictures → 3 scenes, 3 reads)",
      [at for at, _, _ in scenes] == [0.0, 3.0, 6.0] and reads == 3)


def with_text(text):
    frame = np.full((200, 200, 3), 40, np.uint8)
    cv2.putText(frame, text, (10, 110), cv2.FONT_HERSHEY_SIMPLEX, 1.5, (255, 255, 255), 3)
    return frame


text_video = os.path.join(TMP, "t.mp4")
write_video(text_video, [with_text("AED 800")] * 2 + [with_text("Apply")] * 2)   # same background, new text
_, scenes = rm.video_scenes(text_video, lambda frame, at: [line("AED 800 cashback" if at < 2 else "Apply now today")])
check("video: new scene when only the text changes (same background)", [at for at, _, _ in scenes] == [0.0, 2.0])

check("text change: small misreads of the same text don't count",
      not rm.text_changed([line("AED 800 cashback on cards")], [line("AED 8OO cashback on cards")]))
check("text change: different words count", rm.text_changed([line("Apply now today")], [line("AED 800 cashback")]))

config.VIDEO_MAX_READS = 2
reads, scenes = rm.video_scenes(video, lambda frame, at: [])
check("video: read cap respected, reads spread across the video",
      reads == 2 and [at for at, _, _ in scenes] == [0.0, 3.0])
config.VIDEO_MAX_READS = 15

picture = np.zeros((400, 400, 3), np.uint8)
cv2.putText(picture, "AED 800", (20, 220), cv2.FONT_HERSHEY_SIMPLEX, 3, (255, 255, 255), 8)
other = np.zeros((400, 400, 3), np.uint8)
cv2.circle(other, (300, 100), 80, (255, 255, 255), -1)
same_resized = cv2.resize(picture, (180, 180))
check("picture fingerprint: the same picture resized matches, a different picture doesn't",
      rm.picture_hash(picture) == rm.picture_hash(same_resized) and rm.picture_hash(picture) != rm.picture_hash(other))

big = np.zeros((2000, 1000, 3), np.uint8)
check("large images shrunk before reading", max(rm.shrink(big).shape[:2]) == config.OCR_IMAGE_MAX_SIDE)


# ---------------------------------------------------------
# full run with a fake OCR reader
# ---------------------------------------------------------
class FakeOCR:
    calls = 0

    def readtext(self, img):
        FakeOCR.calls += 1
        return [(None, "AED 800 cashback", 0.97), (None, "noise", 0.1)]


class FakeSpeech:
    def transcribe(self, path):
        return "احصل على استرداد نقدي", "ar", None


os.makedirs(os.path.join(TMP, "media"), exist_ok=True)
cv2.imwrite(os.path.join(TMP, "media", "img.jpg"), np.full((50, 50, 3), 200, np.uint8))
os.replace(video, os.path.join(TMP, "media", "v.mp4"))

store = Store(os.path.join(TMP, "t.db"))
from datetime import datetime, timezone  # noqa: E402
now = datetime.now(timezone.utc).isoformat()
run_1 = now
store.upsert({"shortcode": "P1", "bank_id": "adcb", "kind": "carousel", "source": "api", "posted_at_utc": now,
              "media": [{"type": "image", "url": "u", "local_path": os.path.join("media", "img.jpg")},
                        {"type": "video", "url": "v", "local_path": os.path.join("media", "v.mp4")},
                        {"type": "video", "url": None}]})                       # no file → skipped

reader = rm.MediaReader(store, ocr=FakeOCR(), speech=FakeSpeech())
check("only items with a downloaded file are pending", len(reader.pending()) == 2)
reader.run()
rows = {r["position"]: r for r in store.db.execute("SELECT * FROM media_text")}
check("image read once, video read per scene", rows[0]["frames_read"] == 1 and rows[1]["frames_read"] == 3)
check("clean text keeps confident lines only (and no repeats across frames)",
      rows[0]["text"] == "AED 800 cashback" and rows[1]["text"] == "AED 800 cashback")
check("every line kept for checking, with confidence and frame time",
      len(json.loads(rows[1]["lines_json"])) == 6 and "frame_at_s" in json.loads(rows[1]["lines_json"])[0])
video_scenes = json.loads(rows[1]["scenes_json"])
check("video scenes saved: time, text and a screenshot file each",
      [s["at_s"] for s in video_scenes] == [0.0, 3.0, 6.0] and video_scenes[0]["text"] == "AED 800 cashback"
      and all(os.path.exists(os.path.join(TMP, s["screenshot"])) for s in video_scenes))
check("video speech saved, with its language", rows[1]["speech"] == "احصل على استرداد نقدي"
      and rows[1]["speech_language"] == "ar" and rows[0]["speech"] is None)
before = FakeOCR.calls
reader.run()
check("already-read media is not read again", FakeOCR.calls == before and reader.pending() == [])
check("collected data untouched", store.db.execute("SELECT COUNT(*) FROM media").fetchone()[0] == 3)


# ---------------------------------------------------------
# HARD RULES — bad files and failures never crash the run
# ---------------------------------------------------------
check("speech rules: filler words, too few words and an unclear language are not speech",
      rm.real_speech("You.", 0.9)[0] == "" and rm.real_speech("Thank you for watching!", 0.9)[0] == ""
      and rm.real_speech("ترجمة نانسي قنقر", 0.9)[0] == "" and rm.real_speech("Hello there", 0.9)[0] == ""
      and rm.real_speech("words that are just noise", 0.2)[0] == ""
      and rm.real_speech("Apply today for the new card", 0.95) == ("Apply today for the new card", None))

rules_store = Store(os.path.join(TMP, "rules.db"))   # its own database, so the checks below stay exact
open(os.path.join(TMP, "media", "empty.mp4"), "wb").close()
with open(os.path.join(TMP, "media", "broken.mp4"), "wb") as f:
    f.write(b"not a video at all")
rules_store.upsert({"shortcode": "BAD", "bank_id": "adcb", "kind": "carousel", "source": "api", "posted_at_utc": now,
              "media": [{"type": "video", "url": "a", "local_path": os.path.join("media", "empty.mp4")},
                        {"type": "video", "url": "b", "local_path": os.path.join("media", "broken.mp4")},
                        {"type": "video", "url": "c", "local_path": os.path.join("media", "gone.mp4")}]})
rules_reader = rm.MediaReader(rules_store, ocr=FakeOCR(), speech=FakeSpeech())
rules_reader.run()
bad = {r["position"]: r for r in rules_store.db.execute("SELECT * FROM media_text WHERE shortcode = 'BAD'")}
check("bad files: checked before reading, marked unreadable with the reason, no crash",
      [bad[i]["status"] for i in range(3)] == ["unreadable"] * 3
      and [bad[i]["notes"] for i in range(3)] == ["file is empty", "video can't be decoded", "file missing"])
check("unreadable files are never tried again", rules_reader.pending() == [])


class BrokenOCR:
    def readtext(self, img):
        raise RuntimeError("reader crashed")


rules_store.upsert({"shortcode": "ERR", "bank_id": "adcb", "kind": "image", "source": "api", "posted_at_utc": now,
                    "media": [{"type": "image", "url": "u", "local_path": os.path.join("media", "img.jpg")}]})
broken = rm.MediaReader(rules_store, ocr=BrokenOCR(), speech=FakeSpeech())
broken.run()
row = rules_store.db.execute("SELECT * FROM media_text WHERE shortcode = 'ERR'").fetchone()
check("unexpected error: saved as failed, retried next run", row["status"] == "failed" and row["attempts"] == 1
      and len(broken.pending()) == 1)
broken.run()
broken.run()
row = rules_store.db.execute("SELECT * FROM media_text WHERE shortcode = 'ERR'").fetchone()
check(f"…and given up after {rm.MAX_ATTEMPTS} failed runs", row["status"] == "unreadable" and broken.pending() == [])


class BrokenSpeech:
    def transcribe(self, path):
        raise RuntimeError("audio decoder crashed")


rules_store.upsert({"shortcode": "MUTE", "bank_id": "adcb", "kind": "reel", "source": "api", "posted_at_utc": now,
                    "media": [{"type": "video", "url": "v", "local_path": os.path.join("media", "v.mp4")}]})
rm.MediaReader(rules_store, ocr=FakeOCR(), speech=BrokenSpeech()).run()
row = rules_store.db.execute("SELECT * FROM media_text WHERE shortcode = 'MUTE'").fetchone()
check("speech fails → the video's scenes are still kept, the speech failure noted",
      row["status"] == "ok" and len(json.loads(row["scenes_json"])) == 3 and row["notes"].startswith("speech failed"))


# =========================================================
# TEXT TABLES (English + Arabic) — fake Haiku, no key needed
# =========================================================
spec3 = importlib.util.spec_from_file_location(
    "text_tables", config.TEXT_TABLES_SCRIPT)
tt = importlib.util.module_from_spec(spec3)
spec3.loader.exec_module(tt)

check("language: English / Arabic / mixed / no words",
      [tt.language(t) for t in ("Get AED 800 cashback", "احصل على استرداد نقدي", "Apply now قدّم الآن واحصل",
                                "@friend1 @friend2 🔥")] == ["en", "ar", "mixed", "none"])
check("language: English hashtags don't make an Arabic caption mixed",
      tt.language("احصل على استرداد نقدي اليوم #ADCB #cashback") == "ar")
check("bank's own versions: an English part and an Arabic part are split, not translated",
      tt.bank_versions("Get 5% cashback today 🎉\nاحصل على استرداد نقدي ٥٪ اليوم\n#ADCB")
      == ("Get 5% cashback today 🎉\n#ADCB", "احصل على استرداد نقدي ٥٪ اليوم\n#ADCB"))
check("bank's own versions: an Arabic line naming an English brand stays with the Arabic",
      tt.bank_versions("Earn miles with the new Marriott Bonvoy card\nاكسب الأميال مع بطاقة Marriott Bonvoy الجديدة")
      == ("Earn miles with the new Marriott Bonvoy card", "اكسب الأميال مع بطاقة Marriott Bonvoy الجديدة"))
check("bank's own versions: not when one part is only a few words, or it's one mixed line",
      tt.bank_versions("Apply now قدّم الآن واحصل") is None
      and tt.bank_versions("Get up to 5% cashback on all your card spend this month\nقدّم الآن") is None)
scene = "A woman in a black abaya speaks into a microphone in a studio podcast set. Text on screen: زود تقوم على ثلاث"
check("translation hard rule: each side in its language, nothing dropped compared with the original",
      tt.translation_problem("Get 5% cashback on your card today", "Get 5% cashback on your card today",
                             "احصل على استرداد نقدي ٥٪ على بطاقتك اليوم") is None
      and tt.translation_problem("Predict the score and win an iPhone", "Predict the score and win an iPhone",
                                 "Predict the score and win an iPhone") == "the Arabic side is in English"
      and tt.translation_problem(*["اللهم صل وسلم على سيدنا محمد وعلى آله وأصحابه أجمعين"] * 3)
      == "the English side is in Arabic"
      and tt.translation_problem(scene, scene, "زود تقوم على ثلاث")
      == "a side is much shorter than the original (a part was dropped)"
      and tt.translation_problem(scene, "Zawd rests on three", "زود تقوم على ثلاث")      # both sides cut short
      == "a side is much shorter than the original (a part was dropped)")
check("translation hard rule: names, slang and image-text scraps may stay unchanged",
      tt.translation_problem("Isaac del toro 🔥🔥🔥", "Isaac del toro 🔥🔥🔥", "Isaac del toro 🔥🔥🔥") is None
      and tt.translation_problem("ADIB\n٥٢", "ADIB\n52", "ADIB\n٥٢") is None)
check("translation follows the banking glossary in 2- label_rules.yaml",
      "بطاقة مغطاة = covered card" in tt.glossary_prompt() and "السموحة منك = we apologise" in tt.glossary_prompt())


class FakeHaiku:
    translations = descriptions = 0

    def translate(self, text):
        FakeHaiku.translations += 1
        return f"EN({text})", f"AR({text})"

    def describe(self, screenshot, bank):
        FakeHaiku.descriptions += 1
        return "A credit card on a table. Text on screen: AED 800 cashback"


def collect(likes):
    """One collection run: the post, its comments and a post by someone else."""
    store.upsert({"shortcode": "P1", "bank_id": "adcb", "kind": "carousel", "source": "api",
                  "posted_at_utc": now, "caption": "Get AED 800 cashback 🎉", "likes": likes})
    store.save_comments("P1", "adcb", [
        {"comment_id": "c1", "username": "sara", "text": "كم الرسوم؟", "likes": 2},
        {"comment_id": "c2", "username": "adcb", "text": "Please DM us for details\nيرجى مراسلتنا للتفاصيل",
         "is_bank": 1, "parent_id": "c1"},
        {"comment_id": "c3", "username": "omar", "text": "Apply now قدّم الآن واحصل", "likes": 0}])
    store.save_mentions([{"shortcode": "M1", "bank_id": "adcb", "author": "ali", "found_via": "search",
                          "kind": "image", "posted_at_utc": now, "caption": "My new ADCB card 🔥",
                          "likes": 5, "comments": 0}])


def rows_of(table, run):
    return {(r["source"], r["item_ref"]): dict(r)
            for r in store.db.execute(f"SELECT * FROM {table} WHERE run_id = ?", (run,))}


collect(likes=120)
tt.TextTables(store).run(run_1)                                       # no key
en, ar = rows_of("text_en", run_1), rows_of("text_ar", run_1)
check("every piece saved once, in BOTH tables",
      set(en) == set(ar) == {("caption", ""), ("image_text", "0"), ("video_scene", "1@0.0s"),
                             ("video_scene", "1@3.0s"), ("video_scene", "1@6.0s"), ("video_speech", "1"),
                             ("comment", "c1"), ("comment", "c2"), ("comment", "c3"), ("mention_caption", "")})
check("without a key: original text kept, the other language waits (NULL)",
      en[("caption", "")]["text_eng"] == "Get AED 800 cashback 🎉" and ar[("caption", "")]["text_ar"] is None
      and ar[("comment", "c1")]["text_ar"] == "كم الرسوم؟" and en[("comment", "c1")]["text_eng"] is None)
meta = json.loads(en[("caption", "")]["metadata"])
check("metadata: a snapshot of the post's numbers and link", meta["likes"] == 120 and meta["link"].endswith("/p/P1/"))
scene_meta = json.loads(en[("video_scene", "1@3.0s")]["metadata"])
check("metadata: the post's stored files on every row; a scene row names its screenshot, an image row its image",
      meta["files"] == [os.path.join("media", "img.jpg"), os.path.join("media", "v.mp4")]
      and scene_meta["file"].endswith("1_3.0s.jpg") and scene_meta["at_s"] == 3.0
      and json.loads(en[("image_text", "0")]["metadata"])["file"] == os.path.join("media", "img.jpg")
      and json.loads(en[("comment", "c1")]["metadata"])["link"].endswith("/p/P1/"))
check("who wrote it: the bank, a customer, someone else",
      en[("caption", "")]["is_bank"] == 1 and en[("comment", "c1")]["is_bank"] == 0
      and en[("comment", "c2")]["is_bank"] == 1 and en[("mention_caption", "")]["author"] == "ali")

tt.TextTables(store, FakeHaiku()).run(run_1)                          # key added later
en, ar = rows_of("text_en", run_1), rows_of("text_ar", run_1)
check("with a key: each video scene described once, and the description used",
      FakeHaiku.descriptions == 3 and en[("video_scene", "1@0.0s")]["text_eng"].startswith("A credit card"))
check("with a key: every gap filled, each different text translated once (7 texts; 3 scenes share one)",
      FakeHaiku.translations == 7 and all(r["text_eng"] for r in en.values()) and all(r["text_ar"] for r in ar.values()))
check("where each text comes from: original / translated, and by which model",
      ar[("caption", "")]["text_ar"] == "AR(Get AED 800 cashback 🎉)" and ar[("caption", "")]["text_origin"] == "translated"
      and ar[("caption", "")]["translation_model"] == config.HAIKU_MODEL and en[("caption", "")]["text_origin"] == "original")
check("the bank's bilingual reply: its own versions, no translation",
      en[("comment", "c2")]["text_eng"] == "Please DM us for details" and ar[("comment", "c2")]["text_ar"] == "يرجى مراسلتنا للتفاصيل"
      and en[("comment", "c2")]["text_origin"] == "bank_version" and en[("comment", "c2")]["translation_model"] is None)
check("mixed text: translated into both languages",
      en[("comment", "c3")]["text_eng"].startswith("EN(") and ar[("comment", "c3")]["text_ar"].startswith("AR("))

run_2 = datetime.now(timezone.utc).isoformat()
collect(likes=150)
before = FakeHaiku.translations
tt.TextTables(store, FakeHaiku()).run(run_2)
en2 = rows_of("text_en", run_2)
check("next run: a new snapshot with the new numbers, nothing translated again",
      json.loads(en2[("caption", "")]["metadata"])["likes"] == 150 and FakeHaiku.translations == before
      and en2[("comment", "c1")]["text_eng"] == "EN(كم الرسوم؟)")
check("each run kept as its own snapshot", store.db.execute("SELECT COUNT(DISTINCT run_id) FROM text_en").fetchone()[0] == 2)
tt.TextTables(store, FakeHaiku()).run(run_2)
check("running the same run again: no duplicates, nothing translated again",
      FakeHaiku.translations == before and len(rows_of("text_en", run_2)) == len(en2)
      and rows_of("text_ar", run_2)[("caption", "")]["text_ar"] == "AR(Get AED 800 cashback 🎉)")

from openpyxl import load_workbook  # noqa: E402
config.REVIEWS_DIR = os.path.join(TMP, "reviews")
sheet = load_workbook(tt.TextTables(store).review_sheet()).active
check("review sheet: each translated text once, Arabic and English side by side, IDs as text, a verdict column",
      sheet.max_row - 1 == 7 and sheet["H1"].value == "Arabic" and sheet["I1"].value == "English"
      and sheet["J1"].value.startswith("Correct?") and sheet["A2"].number_format == "@")


# =========================================================
# INTEL EXTRACTION (rules) — pure functions, real-style examples
# =========================================================
spec2 = importlib.util.spec_from_file_location(
    "extract_intel", config.EXTRACT_INTEL_SCRIPT)
ei = importlib.util.module_from_spec(spec2)
spec2.loader.exec_module(ei)
kw = ei.load_keywords()


def intel(caption, media_text="", extras=None, kind="carousel"):
    post = {"shortcode": "X", "bank_id": "adcb", "kind": kind, "caption": caption,
            "extras": json.dumps(extras) if extras else None}
    return ei.extract(post, media_text, kw, "Abu Dhabi Commercial Bank", "adcb")


youth = intel("Introducing the Emirati Youth Package 🇦🇪 Enjoy 100% cashback up to AED 800 on streaming "
              "subscriptions. Welcome Bonus of up to AED 700. Discover more: adcb.com/eyt #ADCB")
check("offer sentences found, with amounts", any("AED 800" in o for o in youth["offers"])
      and "AED 800".lower() in [a.lower() for a in youth["amounts"]])
check("segment found (Emirati youth)", {"Emiratis / nationals", "youth / students"} <= set(youth["segments"]))
check("call to action + link found", youth["cta"] and "adcb.com/eyt" in youth["links"])
check("promotion and launch both recognised", {"promotion / offer", "product launch"} <= set(youth["campaign_types"]))

results = intel("ADCB reports record profit before tax of AED 11.670 bn in 9M'26, up 28% YoY.")
check("profit numbers are NOT an offer", results["offers"] == []
      and results["campaign_type"] == "financial results / corporate news")

story = intel("", media_text="Emirati Package\n15% off on total bill\nOffer is valid until 31/10/2026", kind="story")
check("story read from image text only: offer, discount, end date",
      story["campaign_type"] == "promotion / offer" and "15%" in story["amounts"]
      and story["valid_until"] == ["31/10/2026"] and story["used_media_text"] == 1)

arabic = intel("احصل على استرداد نقدي يصل إلى ٨٠٠ درهم مع بطاقة الائتمان. قدّم الآن")
check("Arabic: offer, product, CTA (incl. Arabic digits and spelling variants)",
      arabic["offers"] and "credit card" in arabic["products"] and arabic["cta"] and arabic["language"] == "ar")

collab = intel("Proud partners at Yas Marina Circuit @mclaren_abudhabi @adcb",
               extras={"collaborators": ["mclaren_abudhabi"]})
check("partners: mentions + collaborators, bank itself excluded", collab["partners"] == ["mclaren_abudhabi"])

caption = "Make an impact with every deposit. Open a Sustainable Deposit today."
friday = "Jumu'ah Mubarak from all of us — may your Friday be blessed."
posts_for_reposts = [
    {"shortcode": "A", "bank_id": "enbd", "caption": caption, "posted_at_utc": "2026-10-08"},
    {"shortcode": "B", "bank_id": "enbd", "caption": caption, "posted_at_utc": "2026-10-16"},   # same picture
    {"shortcode": "C", "bank_id": "adib", "caption": friday, "posted_at_utc": "2026-10-09"},
    {"shortcode": "D", "bank_id": "adib", "caption": friday, "posted_at_utc": "2026-10-16"},    # new picture
    {"shortcode": "E", "bank_id": "fab", "caption": caption, "posted_at_utc": "2026-10-17"},    # other bank
]
fingerprints = {"A": "ff00ff00ff00ff00", "B": "ff00ff00ff00ff01", "C": "0f0f0f0f0f0f0f0f",
                "D": "f0f0f0f0f0f0f0f0", "E": "ff00ff00ff00ff00"}
check("reposts: same bank + same caption + same picture is linked to the earlier post; "
      "a weekly caption with a new picture or another bank's post is not",
      ei.repost_links(posts_for_reposts, fingerprints) == {"B": "A"})

check("every result explains itself (evidence)", "cashback" in youth["evidence"]["campaign_types"]["promotion / offer"])

# comments
comments = [
    {"comment_id": "1", "parent_id": None, "text": "Can I get this credit card as a student?", "is_bank": 0},
    {"comment_id": "2", "parent_id": None, "text": "Is this card available for expats?", "is_bank": 0},
    {"comment_id": "3", "parent_id": None, "text": "The new app design is so much easier to use", "is_bank": 0},
    {"comment_id": "4", "parent_id": None, "text": "@friend1 @friend2", "is_bank": 0},
    {"comment_id": "5", "parent_id": "1", "text": "Yes! Please DM us for details", "is_bank": 1},
]
ci = ei.comment_insight("P", "adcb", comments, kw)
check("comments: questions / tag-only counted, the bank's own excluded",
      (ci["questions"], ci["tags_only"], ci["comments_analysed"]) == (2, 1, 4))
check("comments: products customers bring up", ci["topics"].get("credit card") == 1)
check("bank responsiveness: replies and questions answered",
      ci["bank_replies"] == 1 and ci["questions_answered"] == 1)
check("questions kept verbatim", ci["examples"][0] == "Can I get this credit card as a student?")


check("'0%' doesn't match inside '20%' (IPO share listing is not an offer)",
      intel("DIP Holding announced its intention to list 20% of its share capital")["offers"] == [])
check("short Arabic word 'كم' doesn't match inside 'يعطيكم' (not a question)",
      "question" not in ei.classify_comment("يعطيكم العافية", kw))
check("…but still matches as a whole word", "question" in ei.classify_comment("كم الرسوم", kw))


# =========================================================
# BUILT-IN QUALITY CHECKS
# =========================================================
import yaml  # noqa: E402

correct, total, failures = ei.check_examples(kw)
check(f"every hand-checked reference example is still correct ({correct}/{total})", not failures)
for f in failures:
    print("      ✖", f)

raw = yaml.safe_load(open(ei.KEYWORDS_FILE, encoding="utf-8"))
check("the real keyword file passes the keyword check", ei.check_keywords(raw) == [])

bad = yaml.safe_load("""
products:
  credit card: [credit card, cc]
  debit card: [debit card, credit card]
segments: {youth: [youth]}
campaign_types: {promotion: [offer]}
cta: [apply now]
offer_words: [cashback, off]
not_offer_words: [profit, cashback]
validity_words: [until]
question: [how]
""")
problems = " | ".join(ei.check_keywords(bad))
check("keyword check catches: unquoted off (read as false)", "read as bool" in problems)
check("keyword check catches: too-short English keyword", "'cc' is too short" in problems)
check("keyword check catches: same keyword under two names", "listed under both" in problems)
check("keyword check catches: word in both offer and not-offer lists", "in both offer_words and not_offer_words" in problems)


# posts by others (noise rules are checked by the reference examples above)
mention = intel("Got my ADCB credit card today and the 5% cashback on groceries is great")
check("posts by others get the same fields: products and offers",
      "credit card" in mention["products"] and mention["offers"])


print("\nALL TESTS PASSED" if not check.failed else "\nSOME TESTS FAILED")
sys.exit(1 if check.failed else 0)

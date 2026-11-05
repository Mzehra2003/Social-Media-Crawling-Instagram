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
# OCR lines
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


story_reader = rm.MediaReader(rules_store, ocr=FakeOCR(), speech=None)
story_reader._speech = type("NoSpeechCalls", (), {"transcribe": lambda self, path: 1 / 0})()
story_file = next(os.path.join(root, f) for root, _, files in os.walk(TMP) for f in files if f.endswith(".mp4") and os.path.getsize(os.path.join(root, f)) > 1000)
story_result = story_reader.read_item({"type": "video", "kind": "story", "position": 0,
                                       "local_path": os.path.relpath(story_file, config.DATA_DIR)})
check("stories: scenes and text are read, speech isn't", story_result["speech"] == ""
      and story_result["notes"] == "speech isn't read on stories" and story_result["scenes"] is not None)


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

    def is_about(self, bank, caption):
        return True, "About the bank."

    def comment_counts(self, bank, caption, comment):
        return "prayer" not in comment, "Checked."

    translations = descriptions = 0
    calls = []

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
    store.db.execute("UPDATE mentions SET relevance_checked_at_utc = ?", (now,))   # confirmed by Haiku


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

# ---------------------------------------------------------
# PRIVACY — personal numbers masked before anything is stored or sent
# ---------------------------------------------------------
from pipeline import integrity, privacy  # noqa: E402

for raw_text, expected in {
    "my card 4111 1111 1111 1111 was blocked": "my card [masked card] was blocked",
    "IBAN AE070331234567890123456 please check": "IBAN [masked iban] please check",
    "Emirates ID 784-1990-1234567-1": "Emirates ID [masked emirates_id]",
    "call me on 050 123 4567": "call me on [masked phone]",
    "اتصلوا على ٠٥٠١٢٣٤٥٦٧": "اتصلوا على [masked phone]",
    "account 0123456789012 frozen": "account [masked account] frozen",
}.items():
    check(f"privacy: {expected}", privacy.mask(raw_text) == (expected, 1))
kept = "Win AED 200,000 by 3 November 2026 https://www.instagram.com/p/4016952195635022113/"
check("privacy: links, amounts and dates are kept", privacy.mask(kept) == (kept, 0))
check("privacy: a mask placeholder isn't counted as English words",
      tt.language("اتصلوا علينا اليوم للحصول على البطاقة [masked phone]") == "ar")

mask_store = Store(os.path.join(TMP, "mask.db"))
mask_store.upsert({"shortcode": "M2", "bank_id": "adcb", "kind": "image", "source": "api", "posted_at_utc": now,
                   "caption": "Call 050 123 4567 today for the new card", "media": []})
sent = []


class SendingHaiku(FakeHaiku):
    def translate(self, text):
        sent.append(text)
        return super().translate(text)


run_3 = "2020-01-01T00:00:00+00:00"
tt.TextTables(mask_store, SendingHaiku()).run(run_3)
row = mask_store.db.execute("SELECT * FROM text_en WHERE post_id = 'M2'").fetchone()
check("privacy: masked in the text table, with the count", row["text_eng"] == "Call [masked phone] today for the new card"
      and row["masked_items"] == 1)
check("privacy: masked in what goes to the LLM", sent == ["Call [masked phone] today for the new card"])
check("privacy: the collected data keeps the original",
      "050 123 4567" in mask_store.db.execute("SELECT caption FROM posts WHERE shortcode = 'M2'").fetchone()[0])


# ---------------------------------------------------------
# LLM CALL LOG — one row per call: unique ID, input, output, model, tokens, cost
# ---------------------------------------------------------
import anthropic  # noqa: E402
import httpx  # noqa: E402


class FakeReply:
    def __init__(self, text, stop_reason="end_turn"):
        self.content = [type("Block", (), {"type": "text", "text": text})()]
        self.stop_reason = stop_reason
        self.usage = type("Usage", (), {"input_tokens": 1000, "output_tokens": 500})()


class FakeClient:
    def __init__(self, replies):
        self.replies, self.requests = list(replies), []
        self.messages = self

    def create(self, **request):
        self.requests.append(request)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def real_haiku(replies):
    haiku = tt.Haiku.__new__(tt.Haiku)
    haiku.errors, haiku.client, haiku.translate_prompt, haiku.calls = anthropic, FakeClient(replies), "prompt", []
    return haiku


GOOD = json.dumps({"english": "Call [masked phone] for the card", "arabic": "اتصل على [masked phone] للحصول على البطاقة"})
haiku = real_haiku([FakeReply(GOOD)])
result = haiku.translate("Call 050 123 4567 for the card")
call = haiku.calls[0]
check("LLM log: the API receives masked text", haiku.client.requests[0]["messages"][0]["content"]
      == "Call [masked phone] for the card" and result[0] == "Call [masked phone] for the card")
check("LLM log: unique ID, input, output, model, tokens, status",
      len(call["call_id"]) == 32 and call["input"] == "Call [masked phone] for the card" and call["output"] == GOOD
      and call["model"] == config.HAIKU_MODEL and call["purpose"] == "translation"
      and (call["input_tokens"], call["output_tokens"]) == (1000, 500) and call["status"] == "ok")
check("LLM log: cost from the tokens and the model's prices", abs(call["cost_usd"] - 0.00035) < 1e-9)

haiku = real_haiku([FakeReply(json.dumps({"english": "Apply for the new card today", "arabic": "Apply for the new card today"}))] * 2)
check("LLM log: a rejected translation isn't used; each try is its own row, with the reason",
      haiku.translate("Apply for the new card today please") is None and len(haiku.calls) == 2
      and haiku.calls[0]["call_id"] != haiku.calls[1]["call_id"] and haiku.calls[0]["status"].startswith("rejected"))

long_text = "This frame announces the key dates for the trading period of new shares, with the logo at the top"
haiku = real_haiku([FakeReply(json.dumps({"english": "Key dates", "arabic": "تواريخ"})),
                   FakeReply(json.dumps({"english": long_text, "arabic": "يعلن هذا الإطار عن التواريخ المهمة لفترة تداول الأسهم الجديدة مع وجود الشعار في الأعلى"}))])
check("a rejected translation: the next try is told what was wrong",
      haiku.translate(long_text) is not None and "rejected" not in haiku.client.requests[0]["system"]
      and "rejected" in haiku.client.requests[1]["system"])

haiku = real_haiku([anthropic.APIConnectionError(request=httpx.Request("POST", "http://x"))] * 2)
check("LLM log: a failed call is logged too", haiku.translate("Apply today") is None
      and haiku.calls[0]["status"].startswith("failed") and haiku.calls[0]["cost_usd"] is None)

cv2.imwrite(os.path.join(TMP, "shot.jpg"), np.zeros((20, 20, 3), np.uint8))
haiku = real_haiku([FakeReply(json.dumps({"about_the_bank": False, "why": "Only an address."}))])
check("relevance: Haiku's answer read, personal numbers masked before sending and in the log",
      haiku.is_about("ADCB", "Flat near ADCB, call 050 123 4567") == (False, "Only an address.")
      and "050 123 4567" not in str(haiku.client.requests[0]) and haiku.calls[0]["purpose"] == "relevance"
      and "050 123 4567" not in haiku.calls[0]["input"])
haiku = real_haiku([FakeReply(json.dumps({"about_the_bank": True, "why": "A complaint."}))])
check("comment check: the question reaches Haiku with the post for context, number masked",
      haiku.comment_counts("ADCB", "ADCB card post", "They kept my 050 123 4567") == (True, "A complaint.")
      and "ADCB card post" in haiku.calls[0]["input"] and "050 123 4567" not in haiku.calls[0]["input"])
haiku = real_haiku([FakeReply("not json")])
check("relevance: an unusable answer leaves the post to be checked next run", haiku.is_about("ADCB", "ADCB card") is None)
haiku = real_haiku([FakeReply("A card ad. Text on screen: 050 123 4567")])
os.makedirs(os.path.join(TMP, "story_4021324039766275336"), exist_ok=True)
cv2.imwrite(os.path.join(TMP, "story_4021324039766275336", "s.jpg"), np.zeros((20, 20, 3), np.uint8))
story_haiku = real_haiku([FakeReply("A card ad.")])
story_haiku.describe(os.path.join("story_4021324039766275336", "s.jpg"), "ADCB")
check("LLM log: a story's file path is logged whole, so each screenshot can be told apart",
      "story_4021324039766275336" in story_haiku.calls[0]["input"])
check("LLM log: a scene description is masked, and logged by its image file",
      haiku.describe("shot.jpg", "ADCB") == "A card ad. Text on screen: [masked phone]"
      and haiku.calls[0]["input"] == "[image: shot.jpg]" and haiku.calls[0]["purpose"] == "scene_description"
      and "[masked phone]" in haiku.calls[0]["output"])

log_store = Store(os.path.join(TMP, "log.db"))
log_store.upsert({"shortcode": "L1", "bank_id": "adcb", "kind": "image", "source": "api", "posted_at_utc": now,
                  "caption": "Apply for the new card today", "media": []})
haiku = real_haiku([FakeReply(json.dumps({"english": "Apply for the new card today", "arabic": "قدّم على البطاقة الجديدة اليوم"}))])
tt.TextTables(log_store, haiku).run("2020-01-01T00:00:00+00:00")
rows = log_store.db.execute("SELECT * FROM llm_calls").fetchall()
check("text tables: a run after a failed one reads back to where that one began, under its own label",
      tt.TextTables(log_store, real_haiku([])).run("2030-01-01T00:00:00+00:00", "2020-01-01T00:00:00+00:00") == 0
      and log_store.db.execute("SELECT COUNT(*) FROM text_en WHERE run_id = '2030-01-01T00:00:00+00:00'").fetchone()[0] == 1)
log_store.db.execute("DELETE FROM text_en WHERE run_id = '2030-01-01T00:00:00+00:00'")
log_store.db.execute("DELETE FROM text_ar WHERE run_id = '2030-01-01T00:00:00+00:00'")
log_store.db.commit()
check("LLM log: saved in the llm_calls table, nothing left waiting",
      len(rows) == 1 and rows[0]["cost_usd"] > 0 and haiku.calls == [])
check("LLM log: the data check covers it", "llm_calls" in integrity.UNIQUE_KEYS and integrity.problems(log_store.db) == [])

given_up_store = Store(os.path.join(TMP, "given_up.db"))
given_up_store.upsert({"shortcode": "G1", "bank_id": "adcb", "kind": "image", "source": "api", "posted_at_utc": now,
                       "caption": "Apply for the new card today", "media": []})
for n in range(tt.TRANSLATION_MAX_REJECTED):
    given_up_store.db.execute("INSERT INTO llm_calls (call_id, purpose, input, status) VALUES (?, 'translation', ?, 'rejected: test')",
                              (f"c{n}", "Apply for the new card today"))
haiku = real_haiku([])
tt.TextTables(given_up_store, haiku).run("2020-01-01T00:00:00+00:00")
check("a text rejected too often isn't sent again, and stays waiting",
      haiku.calls == [] and given_up_store.db.execute("SELECT COUNT(*) FROM text_ar WHERE text_ar IS NULL").fetchone()[0] == 1)

config.LLM_BATCH = 1
stop_store = Store(os.path.join(TMP, "stop.db"))
for code in ("S1", "S2"):
    stop_store.upsert({"shortcode": code, "bank_id": "adcb", "kind": "image", "source": "api", "posted_at_utc": now,
                       "caption": f"Apply for the new {code} card today", "media": []})
reply = json.dumps({"english": "Apply for the new card today", "arabic": "قدّم على البطاقة الجديدة اليوم"})
denied = anthropic.AuthenticationError("refused", response=httpx.Response(401, request=httpx.Request("POST", "http://x")), body=None)
haiku = real_haiku([FakeReply(reply), denied])
tt.TextTables(stop_store, haiku).run("2020-01-01T00:00:00+00:00")
check("a run that stops part-way keeps every translation and log row already done",
      stop_store.db.execute("SELECT COUNT(*) FROM text_ar WHERE text_origin = 'translated'").fetchone()[0] == 1
      and stop_store.db.execute("SELECT COUNT(*) FROM llm_calls").fetchone()[0] == 2)
config.LLM_BATCH = 50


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
stories = [{"shortcode": s, "bank_id": b, "caption": None, "posted_at_utc": d} for s, b, d in (
    ("S1", "adib", "2026-10-08"), ("S2", "adib", "2026-10-09"), ("S3", "adib", "2026-10-10"), ("S4", "adib", "2026-10-11"))]
story_pictures = {"S1": "ff00ff00ff00ff00", "S2": "ff00ff00ff00ff00", "S3": "ff00ff00ff00ff00", "S4": "ff00ff00ff00ff00"}
offer = "Get 5% cashback with your new card today"
check("reposts: a story with the same picture and the same text in it is linked; a different text, or none, is not",
      ei.repost_links(stories, story_pictures, {"S1": offer, "S2": offer, "S3": "Another offer entirely, for students"}) == {"S2": "S1"})

export_spec = importlib.util.spec_from_file_location("export_script", config.EXPORT_SCRIPT)
export_script = importlib.util.module_from_spec(export_spec)
export_spec.loader.exec_module(export_script)
from openpyxl import Workbook, load_workbook  # noqa: E402
sheet_book = Workbook()
export_script.write_sheet(sheet_book.active, ["A", "B"], [[("=)", None), ("bad\x01char", "x" * 3000)], [("y" * 40000, None), (5, None)]], [10, 10])
sheet_path = os.path.join(TMP, "sheet.xlsx")
sheet_book.save(sheet_path)
sheet = load_workbook(sheet_path).active
check("Excel: a comment like =) stays text, a character Excel can't hold is dropped, long text and links fit its limits",
      sheet["A2"].value == "=)" and sheet["A2"].data_type == "s" and sheet["B2"].value == "badchar"
      and sheet["B2"].hyperlink is None and len(sheet["A3"].value) == 32767)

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

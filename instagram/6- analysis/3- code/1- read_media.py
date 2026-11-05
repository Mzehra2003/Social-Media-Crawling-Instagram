# =========================================================
# READ MEDIA — text inside images, video scenes and video speech
# =========================================================
# Runs AFTER collection. Reads every collected image and video
# that hasn't been read yet, and saves into the media_text table:
#   images → the text inside them (Arabic + English)
#   videos → broken into SCENES: a new scene starts when the picture
#            changes or the text on screen changes. Each scene gets a
#            screenshot (saved next to the video, in scenes/) and its text.
#            Plus what is SAID in the video (speech-to-text).
#
# Local: EasyOCR (text) and Whisper (speech) on this computer's
# processor. Never changes the collected data.
#
# HARD RULES — whatever file Instagram gave us, the run never crashes:
#   - each file is checked BEFORE reading (missing, empty, can't be decoded)
#     → "unreadable", with the reason, and never tried again
#   - anything unexpected → "failed", retried next run, given up after
#     MAX_ATTEMPTS (→ "unreadable"); the other items carry on
#   - nonsense frame rates / lengths → safe defaults; videos looked at ≤ 10 min
#   - speech: no sound track, music only, filler words Whisper "hears" in
#     music, or an unclear language → stored as no speech, with the reason;
#     if speech fails, the video's scenes are still kept
#   Every item ends with a status (ok / failed / unreadable) and notes.
#
# Usage (from the repo folder):
#   python "instagram/6- analysis/3- code/1- read_media.py"              # last 14 days, not read yet
#   python "instagram/6- analysis/3- code/1- read_media.py" --all        # everything not read yet
#   python "instagram/6- analysis/3- code/1- read_media.py" --limit 20   # at most 20 media items
# =========================================================
import argparse
import importlib.util
import json
import logging
import os
import re
import sys
import time

import cv2

# make the shared instagram/ folder importable (3- code/ → 6- analysis/ → instagram/)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import config  # noqa: E402
from pipeline.logs import setup_logging  # noqa: E402
from pipeline.store import Store, utcnow  # noqa: E402


log = logging.getLogger("read_media")


# =========================================================
# PICTURES
# =========================================================
def shrink(img, max_side=None):
    """Smaller image = much faster OCR, same text."""

    max_side = max_side or config.OCR_IMAGE_MAX_SIDE

    h, w = img.shape[:2]

    scale = max_side / max(h, w)

    if scale >= 1:
        return img

    return cv2.resize(img, (int(w * scale), int(h * scale)))


def changed_enough(frame, previous):
    """True if a video frame looks different from the last scene (the picture changed)."""

    small = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (64, 64))

    prev_small = cv2.resize(cv2.cvtColor(previous, cv2.COLOR_BGR2GRAY), (64, 64))

    return cv2.absdiff(small, prev_small).mean() >= config.VIDEO_SCENE_CHANGE


def picture_hash(img):
    """
    64-bit fingerprint of a picture (an "average hash"): shrunk to 8×8 grey, each cell 1 if
    brighter than average. The same picture resized or re-compressed gives (almost) the same
    value, so reposts of the same creative can be recognised. Returned as 16 hex characters.
    """

    small = cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (8, 8), interpolation=cv2.INTER_AREA)

    bits = "".join("1" if cell else "0" for cell in (small > small.mean()).flatten())

    return f"{int(bits, 2):016x}"


def first_picture(path, kind):
    """The picture a post opens with: the image itself, or a video's frame at 1 second
    (the very first frame is often a black fade-in)."""

    if kind != "video":
        return cv2.imread(path)

    cap = cv2.VideoCapture(path)

    frame = frame_at(cap, int(frame_rate(cap))) if cap.isOpened() else None

    if frame is None and cap.isOpened():
        frame = frame_at(cap, 0)

    cap.release()

    return frame


def fingerprint_of(path, kind):
    """picture_hash of the picture a post opens with, or None if there's no picture."""

    picture = first_picture(path, kind)

    return None if picture is None else picture_hash(picture)


def pixels_changed(frame, previous):
    """Share of pixels that changed — small but sharp changes, like new text on the same background."""

    small = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (160, 160))

    prev_small = cv2.resize(cv2.cvtColor(previous, cv2.COLOR_BGR2GRAY), (160, 160))

    return (cv2.absdiff(small, prev_small) > 40).mean()


# =========================================================
# TEXT
# =========================================================
def clean_lines(lines):
    """
    Keep lines read with enough confidence, drop near-empty fragments and repeats
    (the same caption often appears on several video frames).
    """

    kept, seen = [], set()

    for line in lines:

        text = " ".join(line["text"].split())

        key = text.lower()

        if line["confidence"] < config.OCR_MIN_CONFIDENCE or len(text) < 2 or key in seen:
            continue

        seen.add(key)

        kept.append(text)

    return kept


def text_changed(lines, previous_lines):
    """True if the text on screen is different from the last scene's
    (small misreads of the same text don't count)."""

    words = set(" ".join(clean_lines(lines)).lower().split())

    previous = set(" ".join(clean_lines(previous_lines)).lower().split())

    if not words and not previous:
        return False

    return len(words ^ previous) / len(words | previous) > 0.4


# =========================================================
# VIDEOS → SCENES
# =========================================================
MAX_LOOK_SECONDS = 600    # videos are looked at up to 10 minutes in (Instagram's longest reels)


def frame_rate(cap):
    """Frames per second, or 30 when the video reports nonsense (0, missing, absurd)."""

    fps = cap.get(cv2.CAP_PROP_FPS)

    return fps if fps and 1 <= fps <= 240 else 30


def frame_at(cap, index):

    cap.set(cv2.CAP_PROP_POS_FRAMES, index)

    ok, frame = cap.read()

    return frame if ok and frame is not None and frame.size else None


def check_file(path, kind):
    """Problems that make a file impossible to read — found BEFORE reading it.
    Returns the reason, or None if the file looks fine."""

    if not os.path.exists(path):
        return "file missing"

    if os.path.getsize(path) == 0:
        return "file is empty"

    if kind == "video":

        cap = cv2.VideoCapture(path)

        readable = cap.isOpened() and frame_at(cap, 0) is not None

        cap.release()

        return None if readable else "video can't be decoded"

    return None if cv2.imread(path) is not None else "image can't be decoded"


def video_scenes(path, read):
    """
    Break a video into scenes, in two passes:
    1. quick look (no reading): one frame per second; mark the moments where the picture
       changed, or something small but sharp changed (e.g. new text on the same background)
    2. read those moments — at most VIDEO_MAX_READS, spread across the whole video — and
       keep a moment as a new scene if its picture or its text differs from the last scene
    read(frame, at_s) returns the lines read in a frame.
    Returns (frames_read, [(at_s, frame, lines), …]).
    """

    cap = cv2.VideoCapture(path)

    fps = frame_rate(cap)

    step = max(1, int(round(fps * config.VIDEO_FRAME_EVERY_SECONDS)))

    last = int(fps * MAX_LOOK_SECONDS)   # never look further than this (broken length data)

    # ---- 1. quick look ----
    moments, marked, previous, index = [], None, None, 0

    while index <= last and (frame := frame_at(cap, index)) is not None:

        if marked is None or changed_enough(frame, marked) or pixels_changed(frame, previous) >= config.VIDEO_TEXT_CHECK:
            moments.append(index)
            marked = frame

        previous = frame

        index += step

    if len(moments) > config.VIDEO_MAX_READS:   # spread the reads across the whole video
        moments = [moments[i * len(moments) // config.VIDEO_MAX_READS] for i in range(config.VIDEO_MAX_READS)]

    # ---- 2. read the marked moments ----
    scenes = []

    for index in moments:

        frame = frame_at(cap, index)

        if frame is None:   # seen in the quick look but not readable now: skip that moment
            continue

        at = round(index / fps, 1)

        lines = read(frame, at)

        if not scenes or changed_enough(frame, scenes[-1][1]) or text_changed(lines, scenes[-1][2]):
            scenes.append((at, frame, lines))

    cap.release()

    return len(moments), scenes


def save_screenshot(frame, video_path, position, at):
    """Save a scene's screenshot next to the video (scenes/<position>_<seconds>s.jpg).
    Returns its path relative to 8- data/."""

    relative = os.path.join(os.path.dirname(video_path), "scenes", f"{position}_{at}s.jpg")

    full = os.path.join(config.DATA_DIR, relative)

    os.makedirs(os.path.dirname(full), exist_ok=True)

    cv2.imwrite(full, shrink(frame), [cv2.IMWRITE_JPEG_QUALITY, 85])

    return relative


# =========================================================
# SPEECH
# =========================================================
SPEECH_DOUBT = 0.6        # parts Whisper itself rates this likely to be "not speech" are dropped

SPEECH_MIN_WORDS = 3      # fewer words than this = no real speech (music, noise)

SPEECH_MIN_LANGUAGE_SURE = 0.5   # Whisper unsure which language it heard = it heard noise

# what Whisper "hears" in music or silence (it learned them from subtitled videos)
FILLER = {"you", "thank you", "thanks for watching", "thank you for watching", "please subscribe",
          "subscribe", "music", "شكرا", "شكرا للمشاهدة", "اشتركوا في القناة", "ترجمة نانسي قنقر"}

MAX_ATTEMPTS = 3          # an item that fails this many runs in a row is given up (marked unreadable)


def real_speech(text, language_sure):
    """The rules for 'is this really speech?'. Returns (text or '', reason it was dropped or None)."""

    words = re.sub(r"[^\w\s]", " ", text.lower()).split()

    if not words:
        return "", "no speech"

    if " ".join(words) in FILLER:
        return "", "only a filler word (music)"

    if len(words) < SPEECH_MIN_WORDS:
        return "", "too few words to be speech"

    if language_sure < SPEECH_MIN_LANGUAGE_SURE:
        return "", "language unclear (noise)"

    return text, None


class Speech:
    """Speech-to-text with Whisper (local). Model downloaded on first use."""

    def __init__(self):

        from faster_whisper import WhisperModel   # imported here so the rest doesn't need it

        log.info("Loading the speech reader (Whisper %s)…", config.WHISPER_MODEL)

        self.model = WhisperModel(config.WHISPER_MODEL, device="cpu", compute_type="int8")

    def transcribe(self, path):
        """Returns (text, language, note). No speech gives ('', None, why)."""

        import av

        with av.open(path) as video:
            if not video.streams.audio:
                return "", None, "no sound track"

        # vad_filter skips parts with no voice, so music isn't "heard" as words
        segments, info = self.model.transcribe(path, vad_filter=True)

        text = " ".join(s.text.strip() for s in segments if s.no_speech_prob < SPEECH_DOUBT).strip()

        text, dropped = real_speech(text, info.language_probability)

        return text, (info.language if text else None), dropped


class MediaReader:

    def __init__(self, store, ocr=None, speech=None):

        self.store = store

        self._ocr = ocr         # created on first use (loading takes ~20 s)

        self._speech = speech   # created on first use

    @property
    def ocr(self):

        if self._ocr is None:

            import easyocr   # imported here so the rest of the crawler doesn't need it

            log.info("Loading the text reader (%s)…", "+".join(config.OCR_LANGUAGES))

            self._ocr = easyocr.Reader(config.OCR_LANGUAGES, gpu=False, verbose=False)

        return self._ocr

    @property
    def speech(self):

        if self._speech is None:
            self._speech = Speech()

        return self._speech

    def can_hear(self):
        return self._speech is not None or importlib.util.find_spec("faster_whisper") is not None

    @property
    def tool(self):

        try:
            import easyocr
            version = easyocr.__version__
        except Exception:
            version = "?"

        return f"easyocr {version} {'+'.join(config.OCR_LANGUAGES)}"

    def read_picture(self, img, frame_at=None):

        lines = []

        for _box, text, confidence in self.ocr.readtext(shrink(img)):

            line = {"text": text, "confidence": round(float(confidence), 2)}

            if frame_at is not None:
                line["frame_at_s"] = frame_at

            lines.append(line)

        return lines

    def read_item(self, item):
        """Read one image or video. Returns the media_text fields, with status and notes."""

        path = os.path.join(config.DATA_DIR, item["local_path"])

        problem = check_file(path, item["type"])

        if problem:   # checked before reading: nothing to read, and retrying won't help
            return unreadable(problem)

        if item["type"] != "video":
            return {"status": "ok", "notes": None, "frames_read": 1, "lines": self.read_picture(cv2.imread(path)),
                    "scenes": None, "speech": None, "speech_language": None, "tool": self.tool}

        frames_read, scenes = video_scenes(path, lambda frame, at: self.read_picture(frame, frame_at=at))

        # speech has its own rules and can't spoil the scenes: if it fails, the scenes are still kept
        try:
            if item.get("kind") == "story" and not config.READ_STORY_SPEECH:
                speech, language, note = "", None, "speech isn't read on stories"
            else:
                speech, language, note = self.speech.transcribe(path)
        except Exception as e:
            speech, language, note = "", None, f"speech failed: {e}"

        return {
            "status": "ok",
            "notes": note,
            "frames_read": frames_read,
            "lines": [line for _at, _frame, lines in scenes for line in lines],
            "scenes": [
                {"at_s": at,
                 "screenshot": save_screenshot(frame, item["local_path"], item["position"], at),
                 "text": "\n".join(clean_lines(lines))}
                for at, frame, lines in scenes
            ],
            "speech": speech,
            "speech_language": language,
            "tool": f"{self.tool}; faster-whisper {config.WHISPER_MODEL}",
        }

    # -----------------------------------------------------
    # which media still need reading
    # -----------------------------------------------------
    def pending(self, since=None, limit=None):
        """Media never read, videos not yet broken into scenes, and failures still worth retrying.
        Items marked unreadable are never tried again."""

        query = f"""SELECT m.shortcode, m.position, m.type, m.local_path, p.bank_id, p.kind, t.attempts
                    FROM media m JOIN posts p ON p.shortcode = m.shortcode
                    LEFT JOIN media_text t ON t.shortcode = m.shortcode AND t.position = m.position
                    WHERE m.local_path IS NOT NULL
                      AND (t.shortcode IS NULL
                           OR (t.status = 'failed' AND t.attempts < {MAX_ATTEMPTS})
                           OR (m.type = 'video' AND t.scenes_json IS NULL AND COALESCE(t.status, 'ok') = 'ok'))"""

        params = []

        if since:
            query += " AND p.posted_at_utc >= ?"
            params.append(since)

        if not self.can_hear():
            query += " AND m.type != 'video'"
            log.warning("Whisper (faster-whisper) isn't installed — videos skipped (see 6- analysis/2- SETUP.md).")

        query += " ORDER BY p.posted_at_utc DESC, m.position"

        if limit:
            query += " LIMIT ?"
            params.append(limit)

        return [dict(r) for r in self.store.db.execute(query, params)]

    def save(self, item, result, attempts=0):

        self.store.db.execute(
            """INSERT OR REPLACE INTO media_text (shortcode, position, media_type, frames_read, text,
                   lines_json, scenes_json, speech, speech_language, status, notes, attempts, tool,
                   processed_at_utc)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (item["shortcode"], item["position"], item["type"], result["frames_read"],
             "\n".join(clean_lines(result["lines"])), json.dumps(result["lines"], ensure_ascii=False),
             None if result["scenes"] is None else json.dumps(result["scenes"], ensure_ascii=False),
             result["speech"], result["speech_language"], result["status"], result["notes"], attempts,
             result["tool"], utcnow()),
        )

        self.store.db.commit()   # saved one by one → safe to stop and resume

    # -----------------------------------------------------
    # run
    # -----------------------------------------------------
    def fill_picture_hashes(self):
        """Every downloaded image/video gets its picture fingerprint (media.picture_hash) — all of
        them, not only the ones read for text, so reposts can be recognised however old the post.
        Quick: no reading, just the picture. Files that can't be opened get '' (not tried again)."""

        rows = self.store.db.execute(
            "SELECT shortcode, position, type, local_path FROM media WHERE picture_hash IS NULL AND local_path IS NOT NULL"
        ).fetchall()

        for r in rows:

            path = os.path.join(config.DATA_DIR, r["local_path"])

            fingerprint = None if check_file(path, r["type"]) else fingerprint_of(path, r["type"])

            self.store.db.execute("UPDATE media SET picture_hash = ? WHERE shortcode = ? AND position = ?",
                                  (fingerprint or "", r["shortcode"], r["position"]))

        self.store.db.commit()

        if rows:
            log.info("Picture fingerprints added to %d media item(s).", len(rows))

    def run(self, since=None, limit=None, max_hours=None):

        self.fill_picture_hashes()

        items = self.pending(since, limit)

        log.info("%d media item(s) to read%s", len(items), f" (posts since {since[:10]})" if since else "")

        outcomes = {"ok": 0, "failed": 0, "unreadable": 0}

        with_text = 0

        started = time.monotonic()

        for n, item in enumerate(items, start=1):

            if max_hours and time.monotonic() - started > max_hours * 3600:
                log.info("   %d-hour limit reached — the other %d item(s) carry over to the next run.",
                         max_hours, len(items) - n + 1)
                break

            attempts = (item["attempts"] or 0) + 1

            # counted before reading: a file that hangs or crashes the reader isn't tried for ever
            self.save(item, failure("stopped while reading"), attempts)

            try:
                result = self.read_item(item)

            except Exception as e:   # anything unexpected: recorded, retried next run, then given up
                result = unreadable(f"failed {attempts}×: {e}") if attempts >= MAX_ATTEMPTS else failure(e)
                log.warning("   %s/%s #%d %s: %s", item["bank_id"], item["shortcode"], item["position"],
                            result["status"], e)

            self.save(item, result, attempts)

            outcomes[result["status"]] += 1

            with_text += 1 if clean_lines(result["lines"]) or result["speech"] else 0

            if n % 10 == 0 or n == len(items):

                rate = (time.monotonic() - started) / n

                log.info("   %d/%d read (~%d min left)", n, len(items), round(rate * (len(items) - n) / 60))

        log.info("Done — %d read (%d with text or speech), %d failed (retried next run), %d unreadable (given up).",
                 outcomes["ok"], with_text, outcomes["failed"], outcomes["unreadable"])

        return 0


def unreadable(reason):
    """An item that can't be read (and won't be retried)."""
    return {"status": "unreadable", "notes": reason, "frames_read": 0, "lines": [], "scenes": None,
            "speech": None, "speech_language": None, "tool": None}


def failure(error):
    """An item that failed unexpectedly this time (retried next run)."""
    return dict(unreadable(str(error)), status="failed")


# =========================================================
# RUN
# =========================================================
def main():

    parser = argparse.ArgumentParser(description="Read text in images, break videos into scenes, transcribe speech")

    parser.add_argument("--all", action="store_true",
                        help="every stored post however old, with no time limit (normally: posts since the "
                             f"first run, up to {config.ANALYSIS_MAX_HOURS} hours per run)")

    parser.add_argument("--limit", type=int, help="read at most this many media items")

    args = parser.parse_args()

    setup_logging("Analysis", "analysis")

    store = Store()

    code = (MediaReader(store).run(limit=args.limit) if args.all else
            MediaReader(store).run(store.collecting_since(), args.limit, config.ANALYSIS_MAX_HOURS))

    store.close()

    sys.exit(code)


if __name__ == "__main__":
    main()

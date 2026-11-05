# =========================================================
# STORE — the shared database both modules write to
# =========================================================
# NO DUPLICATES (9- docs/5- DEDUPLICATION.md):
# - every table has a natural key built from Instagram's own IDs, and the
#   DATABASE enforces it (primary key / unique index) — never the code alone
# - every write is one atomic step: a single INSERT … ON CONFLICT, or a
#   read-merge-write inside one transaction — so collectors writing at the
#   same time can't race each other
# - merge rules: API values win; browser only fills empty fields
#
# Also: runs table records every collection attempt (health + gaps);
# find_gaps() tells Module 2 exactly what is missing.
# SQLite now; the same SQL moves to Postgres later.
# =========================================================
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import config


SCHEMA = """
CREATE TABLE IF NOT EXISTS posts (
    shortcode         TEXT PRIMARY KEY,   -- stories use "story_<id>"
    bank_id           TEXT NOT NULL,
    instagram_id      TEXT,
    kind              TEXT,               -- image / video / reel / carousel / story
    posted_at_utc     TEXT,
    expires_at_utc    TEXT,               -- stories only
    caption           TEXT,
    likes             INTEGER,            -- latest value (history: engagement table)
    comments          INTEGER,            -- latest comment COUNT (text: comments table)
    views             INTEGER,            -- reels/videos, from the API
    reposts           INTEGER,            -- from the browser
    extras            TEXT,               -- JSON: links, mentions, hashtags, shared posts, collaborators
    source            TEXT,               -- who supplied the core fields: api / browser
    sources           TEXT,               -- every collector that has seen it: "api,browser"
    first_seen_utc    TEXT,
    last_updated_utc  TEXT,
    comments_checked_at_utc TEXT,         -- last time comment text was collected
    comments_attempts INTEGER             -- visits since comment text was last collected
);

-- engagement over time: one reading per post, per collector, per run
-- (unique: shortcode + source + run_id — a later reading in the same run replaces the earlier one)
CREATE TABLE IF NOT EXISTS engagement (
    shortcode         TEXT NOT NULL,
    collected_at_utc  TEXT NOT NULL,
    run_id            TEXT,               -- when the run started (UTC), same as in text_en / text_ar
    source            TEXT,               -- api / browser
    likes             INTEGER,
    comments          INTEGER,
    views             INTEGER,
    reposts           INTEGER
);

-- comment text (customer responses), incl. replies and the bank's own answers
CREATE TABLE IF NOT EXISTS comments (
    comment_id        TEXT PRIMARY KEY,
    shortcode         TEXT NOT NULL,
    bank_id           TEXT NOT NULL,
    parent_id         TEXT,               -- set for replies
    username          TEXT,
    text              TEXT,
    created_at_utc    TEXT,
    likes             INTEGER,
    replies           INTEGER,
    is_bank           INTEGER,            -- 1 = written by the bank itself
    collected_at_utc  TEXT
);

-- mentions: posts by OTHER users about a bank (browser: search + Tagged tab).
-- Only posts that pass the noise rules (pipeline/mention_filter.py) are saved. The analysis shows
-- and reports only those Haiku has confirmed are about the bank (relevance_checked_at_utc).
CREATE TABLE IF NOT EXISTS mentions (
    shortcode         TEXT NOT NULL,
    bank_id           TEXT NOT NULL,      -- the bank the post is about
    author            TEXT,               -- who posted it
    found_via         TEXT,               -- search / tagged
    kind              TEXT,               -- image / video / reel / carousel
    posted_at_utc     TEXT,
    caption           TEXT,
    likes             INTEGER,
    comments          INTEGER,
    first_seen_utc    TEXT,
    last_seen_utc     TEXT,
    matched_on        TEXT,               -- name (the post names the bank) / tag (it only tags it)
    relevance_checked_at_utc TEXT,        -- when Haiku confirmed the post is about the bank
    comments_checked_at_utc TEXT,         -- last time comment text was collected
    comments_attempts INTEGER,            -- visits since comment text was last collected
    PRIMARY KEY (shortcode, bank_id)
);

-- posts by others that name a bank only in passing (Haiku's check, 2- text_tables.py). Never
-- saved in mentions again if a search finds them again; the reason is kept for checking.
CREATE TABLE IF NOT EXISTS mentions_not_about (
    shortcode         TEXT NOT NULL,
    bank_id           TEXT NOT NULL,
    author            TEXT,
    caption           TEXT,
    why               TEXT,
    checked_at_utc    TEXT,
    PRIMARY KEY (shortcode, bank_id)
);

-- comments on posts by others, per bank they are kept for.
-- Only comments that pass the noise rules are saved (pipeline/mention_filter.py).
CREATE TABLE IF NOT EXISTS mention_comments (
    comment_id        TEXT NOT NULL,
    shortcode         TEXT NOT NULL,
    bank_id           TEXT NOT NULL,
    parent_id         TEXT,               -- set for replies
    username          TEXT,
    text              TEXT,
    created_at_utc    TEXT,
    likes             INTEGER,
    replies           INTEGER,
    is_bank           INTEGER,            -- 1 = written by the bank itself
    kept_because      TEXT,               -- names the bank / reply in a kept thread /
                                          -- on a post about this bank / bank's own
    collected_at_utc  TEXT,
    relevant          INTEGER,            -- Haiku's check: 1 = says something about the bank or
                                          -- banking, 0 = not (shown nowhere), empty = not checked yet
    relevance_why     TEXT,
    PRIMARY KEY (comment_id, bank_id)
);

-- ANALYSIS (after collection) — text read from inside each image / video,
-- one row per media item; never changes the collected data
CREATE TABLE IF NOT EXISTS media_text (
    shortcode         TEXT NOT NULL,
    position          INTEGER NOT NULL,   -- same as media.position
    media_type        TEXT,               -- image / video
    frames_read       INTEGER,            -- 1 for images; video frames read
    text              TEXT,               -- clean text: lines read with enough confidence
    lines_json        TEXT,               -- EVERY line read, with confidence (and frame) — for checking
    scenes_json       TEXT,               -- videos: JSON list of scenes {at_s, screenshot, text, description}
    speech            TEXT,               -- videos: what is said (speech-to-text); '' = no speech
    speech_language   TEXT,               -- videos: language detected in the speech (ar / en …)
    status            TEXT,               -- ok / failed (retried next run) / unreadable (given up)
    notes             TEXT,               -- why: "no sound track", "only filler words", the error…
    attempts          INTEGER,            -- failed attempts so far
    tool              TEXT,               -- e.g. "easyocr 1.7.2 ar+en"
    processed_at_utc  TEXT,
    PRIMARY KEY (shortcode, position)
);

-- ANALYSIS — intel per post / story, rebuilt every run
-- from caption + text in media + story links; JSON columns hold lists
CREATE TABLE IF NOT EXISTS intel (
    shortcode         TEXT PRIMARY KEY,
    bank_id           TEXT NOT NULL,
    kind              TEXT,
    campaign_type     TEXT,               -- the main one
    campaign_types    TEXT,               -- JSON: every type matched, best first
    products          TEXT,               -- JSON
    offers            TEXT,               -- JSON: the sentences / lines that state an offer
    amounts           TEXT,               -- JSON: "AED 800", "15%", "24 million TouchPoints"
    cta               TEXT,               -- JSON: call-to-action phrases
    links             TEXT,               -- JSON: web links (story links, links in text)
    segments          TEXT,               -- JSON: customer segments
    partners          TEXT,               -- JSON: @mentions and collaborators
    valid_until       TEXT,               -- JSON: end dates mentioned near "valid until"
    language          TEXT,               -- en / ar / en+ar
    key_message       TEXT,               -- first sentence of the caption (or of the media text)
    summary           TEXT,               -- one line built from the fields above
    evidence          TEXT,               -- JSON: which keywords matched, and where
    used_media_text   INTEGER,            -- 1 = text read inside images/video was available
    repost_of         TEXT,               -- the earlier post this one repeats (same caption + picture)
    method            TEXT,               -- e.g. "rules v1 (2- label_rules.yaml)"
    processed_at_utc  TEXT
);

-- ANALYSIS — what customers say in the comments of each post, and how the bank responds
CREATE TABLE IF NOT EXISTS comment_insights (
    shortcode            TEXT PRIMARY KEY,
    bank_id              TEXT NOT NULL,
    comments_analysed    INTEGER,         -- customer comments (the bank's own excluded)
    questions            INTEGER,         -- customer questions
    tags_only            INTEGER,         -- only @mentions (giveaway entries, tagging friends)
    topics               TEXT,            -- JSON: products customers bring up, with counts
    bank_replies         INTEGER,
    questions_answered   INTEGER,         -- questions the bank replied to
    examples             TEXT,            -- JSON: a few customer questions, verbatim
    method               TEXT,
    processed_at_utc     TEXT
);

-- ANALYSIS — what each post by another user is about
CREATE TABLE IF NOT EXISTS mention_insights (
    shortcode         TEXT NOT NULL,
    bank_id           TEXT NOT NULL,
    products          TEXT,               -- JSON
    offers            TEXT,               -- JSON
    segments          TEXT,               -- JSON
    key_message       TEXT,
    post_type         TEXT,               -- customer / offer / news / employee / partner or event / other
    method            TEXT,
    processed_at_utc  TEXT,
    PRIMARY KEY (shortcode, bank_id)
);

-- ANALYSIS — every call to an LLM, one row per call
CREATE TABLE IF NOT EXISTS llm_calls (
    call_id           TEXT PRIMARY KEY,   -- unique ID of this call
    run_id            TEXT,               -- the run it belongs to
    called_at_utc     TEXT,
    purpose           TEXT,               -- translation / scene_description
    model             TEXT,
    input             TEXT,               -- what was sent (personal numbers masked; images by file path)
    output            TEXT,               -- what came back (personal numbers masked)
    input_tokens      INTEGER,
    output_tokens     INTEGER,
    cost_usd          REAL,
    status            TEXT                -- ok / failed / stopped early / rejected, with the reason
);

CREATE INDEX IF NOT EXISTS idx_engagement ON engagement (shortcode, collected_at_utc);
CREATE INDEX IF NOT EXISTS idx_comments_post ON comments (shortcode);
CREATE INDEX IF NOT EXISTS idx_mention_comments_post ON mention_comments (shortcode);

CREATE TABLE IF NOT EXISTS media (
    shortcode      TEXT NOT NULL,
    position       INTEGER NOT NULL,      -- slide number (carousels)
    type           TEXT,                  -- image / video
    url            TEXT,
    thumbnail_url  TEXT,
    local_path     TEXT,                  -- relative to 8- data/
    missing        INTEGER DEFAULT 0,     -- 1 = video exists but no file → browser gap
    source         TEXT,
    picture_hash   TEXT,                  -- fingerprint of the picture (video: frame at 1 s), added by
                                          -- the analysis; recognises reposts of the same creative
    PRIMARY KEY (shortcode, position)
);

CREATE TABLE IF NOT EXISTS runs (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    bank_id          TEXT,
    collector        TEXT,                -- api / browser
    task             TEXT,                -- profile / stories / post
    started_at_utc   TEXT,
    finished_at_utc  TEXT,
    items_found      INTEGER,
    ok               INTEGER,
    error            TEXT
);

CREATE INDEX IF NOT EXISTS idx_posts_bank ON posts (bank_id, posted_at_utc);
CREATE INDEX IF NOT EXISTS idx_runs_lookup ON runs (bank_id, collector, task, started_at_utc);
"""

# ANALYSIS — every piece of text, in English (text_en) and in Arabic (text_ar): captions, text in
# images, video scenes, video speech, comments, posts by others. The two tables have the same rows
# and columns except the text column (text_eng / text_ar). One row per piece per run, so each run
# is a snapshot of what it saw.
TEXT_TABLE = """
CREATE TABLE IF NOT EXISTS {table} (
    run_id            TEXT NOT NULL,      -- when the run started (UTC): one snapshot per run
    post_id           TEXT NOT NULL,      -- Instagram shortcode
    bank_id           TEXT NOT NULL,
    source            TEXT NOT NULL,      -- caption / image_text / video_scene / video_speech /
                                          -- comment / mention_caption / mention_comment
    item_ref          TEXT NOT NULL,      -- image position, scene "1@4.0s", comment_id; '' for captions
    author            TEXT,               -- who wrote it
    is_bank           INTEGER,            -- 1 = written by the bank
    {column}          TEXT,               -- the text, personal numbers masked; NULL = awaiting translation
    masked_items      INTEGER DEFAULT 0,  -- personal numbers masked in the text (the collected data keeps them)
    original_language TEXT,               -- en / ar / mixed / none (no words, e.g. only emojis)
    text_origin       TEXT,               -- where this text comes from: original (as written) /
                                          -- bank_version (the bank's own version in a bilingual
                                          -- text) / translated (by translation_model)
    translation_model TEXT,
    posted_at_utc     TEXT,               -- when it was posted (comments: when written)
    collected_at_utc  TEXT,               -- when it was fetched
    metadata          TEXT,               -- JSON snapshot at this run: likes, comments, views, reposts, link…
    source_hash       TEXT,               -- fingerprint of the original text: same text → translated once
    PRIMARY KEY (run_id, post_id, bank_id, source, item_ref)
);
"""

TEXT_TABLES = {"text_en": "text_eng", "text_ar": "text_ar"}

POST_FIELDS = (
    "instagram_id",
    "kind",
    "posted_at_utc",
    "expires_at_utc",
    "caption",
    "likes",
    "comments",
    "extras",
    "views",
    "reposts",
)

ENGAGEMENT_FIELDS = ("likes", "comments", "views", "reposts")

MEDIA_FIELDS = ("type", "url", "thumbnail_url", "local_path")

RUN_GAP = timedelta(minutes=30)   # collection tasks (or old engagement readings) this close together = one run


def utcnow():
    return datetime.now(timezone.utc).isoformat()


def is_empty(value):
    return value is None or value == ""


def comments_due(row, now):
    """Comments never collected, or collected early and the post is now old enough for the final check."""

    checked = row["comments_checked_at_utc"]

    posted = datetime.fromisoformat(row["posted_at_utc"])

    if now < posted + timedelta(days=config.COMMENTS_FIRST_AFTER_DAYS):
        return False

    final_due_at = posted + timedelta(days=config.COMMENTS_FINAL_AFTER_DAYS)

    return checked is None or datetime.fromisoformat(checked) < final_due_at <= now


class Store:

    def __init__(self, db_path=config.DB_PATH):

        # both collectors write at the same time → wait for each other's writes,
        # and use WAL so readers and a writer don't block each other
        self.db = sqlite3.connect(db_path, timeout=60)

        self.db.execute("PRAGMA journal_mode=WAL")

        self.db.row_factory = sqlite3.Row

        self.db.executescript(SCHEMA)

        for table, column in TEXT_TABLES.items():
            self.db.executescript(TEXT_TABLE.format(table=table, column=column))

        self._add_missing_columns()

    def _add_missing_columns(self):
        """Upgrade databases created before a column was added (keeps existing data)."""

        for table, column, kind in (
            ("posts", "extras", "TEXT"),
            ("posts", "views", "INTEGER"),
            ("posts", "reposts", "INTEGER"),
            ("posts", "comments_checked_at_utc", "TEXT"),
            ("media_text", "scenes_json", "TEXT"),
            ("media_text", "speech", "TEXT"),
            ("media_text", "speech_language", "TEXT"),
            ("media_text", "status", "TEXT"),
            ("media_text", "notes", "TEXT"),
            ("media_text", "attempts", "INTEGER"),
            ("engagement", "run_id", "TEXT"),
            ("text_en", "masked_items", "INTEGER DEFAULT 0"),
            ("text_ar", "masked_items", "INTEGER DEFAULT 0"),
            ("media", "picture_hash", "TEXT"),
            ("intel", "repost_of", "TEXT"),
            ("posts", "comments_attempts", "INTEGER"),
            ("mentions", "matched_on", "TEXT"),
            ("mentions", "relevance_checked_at_utc", "TEXT"),
            ("mentions", "comments_checked_at_utc", "TEXT"),
            ("mentions", "comments_attempts", "INTEGER"),
            ("mention_insights", "post_type", "TEXT"),
            ("mention_comments", "relevant", "INTEGER"),
            ("mention_comments", "relevance_why", "TEXT"),
        ):
            if column not in {r["name"] for r in self.db.execute(f"PRAGMA table_info({table})")}:
                self.db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")

        self.db.commit()

        self._upgrade_engagement()

        # older databases: a bank's own post (e.g. a collaboration) is never also a "post by others"
        with self.transaction():
            self.db.execute("""DELETE FROM mentions WHERE EXISTS (SELECT 1 FROM posts p
                                   WHERE p.shortcode = mentions.shortcode AND p.bank_id = mentions.bank_id)""")

    def _upgrade_engagement(self):
        """
        Databases from before engagement had a run_id: readings of the same post by the same
        collector less than RUN_GAP apart came from one run → keep the last one, then give each
        old reading a run_id. After that the database itself enforces one reading per post,
        collector and run.
        """

        with self.transaction():

            old = self.db.execute(
                """SELECT rowid, shortcode, source, collected_at_utc FROM engagement
                   WHERE run_id IS NULL ORDER BY shortcode, source, collected_at_utc"""
            ).fetchall()

            for earlier, later in zip(old, old[1:]):
                same_run = (
                    (earlier["shortcode"], earlier["source"]) == (later["shortcode"], later["source"])
                    and datetime.fromisoformat(later["collected_at_utc"])
                    - datetime.fromisoformat(earlier["collected_at_utc"]) < RUN_GAP
                )
                if same_run:
                    self.db.execute("DELETE FROM engagement WHERE rowid = ?", (earlier["rowid"],))

            self.db.execute("UPDATE engagement SET run_id = collected_at_utc WHERE run_id IS NULL")

            self.db.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_engagement ON engagement (shortcode, source, run_id)"
            )

    @contextmanager
    def transaction(self):
        """
        One atomic write. BEGIN IMMEDIATE takes the write lock before reading, so another
        process can't slip in between our read and our write (no read-then-write races);
        it waits instead (up to the 60 s timeout). Everything is undone if anything fails.
        """

        if self.db.in_transaction:   # finish any write still open, so ours starts clean
            self.db.commit()

        self.db.execute("BEGIN IMMEDIATE")

        try:
            yield
        except BaseException:
            self.db.rollback()
            raise

        self.db.commit()

    def close(self):
        self.db.close()

    # =====================================================
    # SAVE A POST (insert or merge)
    # =====================================================
    def upsert(self, record):
        """Save one standard post record. Safe to call any number of times, from any process:
        the read-merge-write happens in one transaction."""

        with self.transaction():
            self._upsert(record)

    def _upsert(self, record):

        shortcode = record["shortcode"]

        source = record["source"]

        now = utcnow()

        current = self.db.execute(
            "SELECT * FROM posts WHERE shortcode = ?", (shortcode,)
        ).fetchone()

        if current is None:

            self.db.execute(
                """INSERT INTO posts (shortcode, bank_id, instagram_id, kind,
                       posted_at_utc, expires_at_utc, caption, likes, comments,
                       extras, views, reposts, source, sources, first_seen_utc, last_updated_utc)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    shortcode,
                    record["bank_id"],
                    *(record.get(f) for f in POST_FIELDS),
                    source,
                    source,
                    now,
                    now,
                ),
            )

        else:

            updates = {}

            for field in POST_FIELDS:

                new = record.get(field)

                if is_empty(new):
                    continue

                # merge rule: API wins; browser only fills empty fields —
                # except engagement numbers, which the browser keeps up to date
                # when it's the only source (reposts always; others if no API data)
                browser_owns_number = field in ENGAGEMENT_FIELDS and (
                    field == "reposts" or "api" not in (current["sources"] or "")
                )

                if source == "api" or is_empty(current[field]) or browser_owns_number:
                    updates[field] = new

            if source == "api":
                updates["source"] = "api"

            seen_by = set((current["sources"] or "").split(",")) - {""}

            updates["sources"] = ",".join(sorted(seen_by | {source}))

            updates["last_updated_utc"] = now

            assignments = ", ".join(f"{k} = ?" for k in updates)

            self.db.execute(
                f"UPDATE posts SET {assignments} WHERE shortcode = ?",
                (*updates.values(), shortcode),
            )

        for position, item in enumerate(record.get("media") or []):
            self._upsert_media(shortcode, position, item, source)

        # a bank's own post (incl. a collaboration it co-published) is never also a "post by others"
        self.db.execute("DELETE FROM mentions WHERE shortcode = ? AND bank_id = ?", (shortcode, record["bank_id"]))

        self.db.execute("DELETE FROM mention_comments WHERE shortcode = ? AND bank_id = ?", (shortcode, record["bank_id"]))

        # engagement history: one reading per post, per collector, per run (the latest one wins)
        if record.get("kind") != "story" and any(
            record.get(f) is not None for f in ENGAGEMENT_FIELDS
        ):
            self.db.execute(
                """INSERT INTO engagement (shortcode, collected_at_utc, run_id, source,
                       likes, comments, views, reposts)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT (shortcode, source, run_id) DO UPDATE SET
                       collected_at_utc = excluded.collected_at_utc,
                       likes = excluded.likes, comments = excluded.comments,
                       views = excluded.views, reposts = excluded.reposts""",
                (shortcode, now, config.RUN_ID, source, *(record.get(f) for f in ENGAGEMENT_FIELDS)),
            )

    # =====================================================
    # COMMENTS
    # =====================================================
    def save_comments(self, shortcode, bank_id, comments):
        """Save comment text: new comments are added, known ones get their likes/replies
        refreshed (one row per comment_id). Returns how many are new."""

        now = utcnow()

        with self.transaction():

            known = self._existing("comments", "comment_id", [c["comment_id"] for c in comments])

            for c in comments:
                self.db.execute(
                    """INSERT INTO comments (comment_id, shortcode, bank_id, parent_id, username,
                           text, created_at_utc, likes, replies, is_bank, collected_at_utc)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT (comment_id) DO UPDATE SET
                           likes = excluded.likes, replies = excluded.replies,
                           collected_at_utc = excluded.collected_at_utc""",
                    (c["comment_id"], shortcode, bank_id, c.get("parent_id"), c.get("username"),
                     c.get("text"), c.get("created_at_utc"), c.get("likes"), c.get("replies"),
                     int(bool(c.get("is_bank"))), now),
                )

            self.db.execute(
                "UPDATE posts SET comments_checked_at_utc = ?, comments_attempts = 0 WHERE shortcode = ?", (now, shortcode)
            )

        return len({c["comment_id"] for c in comments} - known)

    def save_mention_comments(self, shortcode, kept_by_bank):
        """Save the comments kept on a post by others: {bank_id: [comments with kept_because]}.
        One row per comment and bank; known ones get their likes/replies refreshed. Returns how many are new."""

        now = utcnow()

        new = 0

        with self.transaction():

            for bank_id, comments in kept_by_bank.items():

                for c in comments:

                    new += 0 if self.db.execute("SELECT 1 FROM mention_comments WHERE comment_id = ? AND bank_id = ?",
                                                (c["comment_id"], bank_id)).fetchone() else 1

                    self.db.execute(
                        """INSERT INTO mention_comments (comment_id, shortcode, bank_id, parent_id, username, text,
                               created_at_utc, likes, replies, is_bank, kept_because, collected_at_utc, relevant)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                           ON CONFLICT (comment_id, bank_id) DO UPDATE SET
                               likes = excluded.likes, replies = excluded.replies,
                               collected_at_utc = excluded.collected_at_utc""",
                        (c["comment_id"], shortcode, bank_id, c.get("parent_id"), c.get("username"), c.get("text"),
                         c.get("created_at_utc"), c.get("likes"), c.get("replies"), int(bool(c.get("is_bank"))),
                         c["kept_because"], now, 1 if c.get("is_bank") else None),
                    )

            self.db.execute("UPDATE mentions SET comments_checked_at_utc = ?, comments_attempts = 0 WHERE shortcode = ?",
                            (now, shortcode))

        return new

    def _existing(self, table, column, values):
        """Which of these key values are already stored (to count what's new)."""

        found = set()

        for i in range(0, len(values), 500):   # SQLite limits how many values one query takes
            chunk = values[i:i + 500]
            found |= {r[0] for r in self.db.execute(
                f"SELECT {column} FROM {table} WHERE {column} IN ({','.join('?' * len(chunk))})", chunk)}

        return found

    # =====================================================
    # MENTIONS (posts by other users about a bank)
    # =====================================================
    def save_mentions(self, mentions):
        """Save posts by others: one row per post and bank it's about. New ones are added; known
        ones get their numbers refreshed (and a missing date filled). A post that is already one
        of that bank's own posts (e.g. a collaboration) is skipped. Returns how many are new."""

        now = utcnow()

        new = 0

        with self.transaction():

            for m in mentions:

                own_post = self.db.execute("SELECT 1 FROM posts WHERE shortcode = ? AND bank_id = ?",
                                           (m["shortcode"], m["bank_id"])).fetchone()

                not_about = self.db.execute("SELECT 1 FROM mentions_not_about WHERE shortcode = ? AND bank_id = ?",
                                            (m["shortcode"], m["bank_id"])).fetchone()

                if own_post or not_about:
                    continue

                known = self.db.execute("SELECT 1 FROM mentions WHERE shortcode = ? AND bank_id = ?",
                                        (m["shortcode"], m["bank_id"])).fetchone()

                new += 0 if known else 1

                self.db.execute(
                    """INSERT INTO mentions (shortcode, bank_id, author, found_via, kind, posted_at_utc,
                           caption, likes, comments, first_seen_utc, last_seen_utc, matched_on)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT (shortcode, bank_id) DO UPDATE SET
                           likes = COALESCE(excluded.likes, likes),
                           comments = COALESCE(excluded.comments, comments),
                           posted_at_utc = COALESCE(posted_at_utc, excluded.posted_at_utc),
                           last_seen_utc = excluded.last_seen_utc,
                           matched_on = COALESCE(excluded.matched_on, matched_on)""",
                    (m["shortcode"], m["bank_id"], m["author"], m["found_via"], m["kind"],
                     m["posted_at_utc"], m["caption"], m["likes"], m["comments"], now, now, m.get("matched_on")),
                )

        return new

    def collecting_since(self):
        """The start of the period the crawler is responsible for: the first run, and the
        ENGAGEMENT_TRACK_DAYS of history that run collected. Comments and media are read back to
        here, so a gap between runs is filled, without reaching back through a bank's whole history."""

        first = self.db.execute("SELECT MIN(started_at_utc) FROM runs").fetchone()[0]

        start = datetime.fromisoformat(first) if first else datetime.now(timezone.utc)

        return (start - timedelta(days=config.ENGAGEMENT_TRACK_DAYS)).isoformat()

    def mentions_to_check(self):
        """Posts by others that Haiku hasn't checked yet."""

        return [dict(r) for r in self.db.execute("SELECT * FROM mentions WHERE relevance_checked_at_utc IS NULL")]

    def save_relevance(self, mention, about, why):
        """Haiku's answer: confirmed; or moved out of mentions, with the reason."""

        key = (mention["shortcode"], mention["bank_id"])

        if about:
            self.db.execute("UPDATE mentions SET relevance_checked_at_utc = ? WHERE shortcode = ? AND bank_id = ?",
                            (utcnow(), *key))
            return

        self.db.execute(
            """INSERT OR REPLACE INTO mentions_not_about (shortcode, bank_id, author, caption, why, checked_at_utc)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (*key, mention["author"], mention["caption"], why, utcnow()))

        for table in ("mentions", "mention_comments", "mention_insights"):
            self.db.execute(f"DELETE FROM {table} WHERE shortcode = ? AND bank_id = ?", key)

    def comments_to_check(self):
        """Comments on posts by others that Haiku hasn't checked yet, with the post's caption."""

        return [dict(r) for r in self.db.execute(
            """SELECT c.*, m.caption FROM mention_comments c
               JOIN mentions m ON m.shortcode = c.shortcode AND m.bank_id = c.bank_id
               WHERE c.relevant IS NULL""")]

    def save_comment_relevance(self, comment, relevant, why):

        self.db.execute("UPDATE mention_comments SET relevant = ?, relevance_why = ? WHERE comment_id = ? AND bank_id = ?",
                        (int(relevant), why, comment["comment_id"], comment["bank_id"]))

    def posts_needing_comments(self, bank_ids):
        """
        Bank posts whose comment text should be collected now (each marked "backlog" or not):
        - has comments, and never checked, or checked early and now old enough for the final check
        - up to ENGAGEMENT_TRACK_DAYS old first, newest first
        - backlog: older posts never checked (a failed visit, a gap in runs), busiest first, back to
          collecting_since()
        A post whose comments couldn't be read after COMMENT_VISIT_ATTEMPTS visits is given up on.
        """

        now = datetime.now(timezone.utc)

        oldest = (now - timedelta(days=config.ENGAGEMENT_TRACK_DAYS)).isoformat()

        recent, backlog = [], []

        for r in self.db.execute(
            """SELECT shortcode, bank_id, posted_at_utc, comments, comments_checked_at_utc FROM posts
               WHERE kind != 'story' AND comments > 0 AND posted_at_utc >= ?
                 AND COALESCE(comments_attempts, 0) < ?
               ORDER BY posted_at_utc DESC""",
            (self.collecting_since(), config.COMMENT_VISIT_ATTEMPTS),
        ).fetchall():

            if r["bank_id"] in bank_ids and comments_due(r, now):
                (recent if r["posted_at_utc"] >= oldest else backlog).append(dict(r, backlog=r["posted_at_utc"] < oldest))

        return recent + sorted(backlog, key=lambda p: -p["comments"])

    def mentions_needing_comments(self, bank_ids):
        """
        Posts by others, confirmed by Haiku, whose comments should be collected now, once per post
        with every bank it is about. Posts that name the bank come before ones that only tag it;
        then the last 90 days, busiest first.
        """

        now = datetime.now(timezone.utc)

        recent = (now - timedelta(days=90)).isoformat()

        posts = {}

        for r in self.db.execute(
            """SELECT shortcode, bank_id, posted_at_utc, comments, matched_on, comments_checked_at_utc FROM mentions
               WHERE comments > 0 AND relevance_checked_at_utc IS NOT NULL
                 AND posted_at_utc >= ? AND COALESCE(comments_attempts, 0) < ?""",
            (self.collecting_since(), config.COMMENT_VISIT_ATTEMPTS),
        ).fetchall():

            if r["bank_id"] in bank_ids and comments_due(r, now):
                posts.setdefault(r["shortcode"], dict(r, bank_ids=[]))["bank_ids"].append(r["bank_id"])

        return sorted(posts.values(), key=lambda p: (p["matched_on"] == "tag", p["posted_at_utc"] < recent, -p["comments"]))

    def comment_visit_started(self, table, shortcode):
        """Count a visit, so a post that can't be read isn't visited for ever (table: posts / mentions)."""

        self.db.execute(f"UPDATE {table} SET comments_attempts = COALESCE(comments_attempts, 0) + 1 WHERE shortcode = ?",
                        (shortcode,))

        self.db.commit()

    def post_is_gone(self, table, shortcode):
        """Instagram no longer shows this post: its comments aren't visited again. What's stored stays."""

        self.db.execute(f"UPDATE {table} SET comments_attempts = ? WHERE shortcode = ?",
                        (config.COMMENT_VISIT_ATTEMPTS, shortcode))

        self.db.commit()

    def banks_of_mention(self, shortcode):
        """Every bank a post by others is about, including ones whose comments aren't due."""

        return [r[0] for r in self.db.execute("SELECT bank_id FROM mentions WHERE shortcode = ?", (shortcode,))]

    def _upsert_media(self, shortcode, position, item, source):

        current = self.db.execute(
            "SELECT * FROM media WHERE shortcode = ? AND position = ?",
            (shortcode, position),
        ).fetchone()

        merged = dict(current) if current else {}

        contributed = current is None

        for field in MEDIA_FIELDS:

            new = item.get(field)

            if is_empty(new):
                continue

            if source == "api" or is_empty(merged.get(field)):
                merged[field] = new
                contributed = True

        # record every collector that supplied something for this item
        seen_by = set((merged.get("source") or "").split(",")) - {""}

        if contributed:
            seen_by.add(source)

        media_source = ",".join(sorted(seen_by))

        # a video with neither a link nor a saved file is a gap for Module 2
        missing = int(
            merged.get("type") == "video"
            and is_empty(merged.get("url"))
            and is_empty(merged.get("local_path"))
        )

        self.db.execute(
            """INSERT INTO media (shortcode, position, type, url, thumbnail_url,
                   local_path, missing, source)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT (shortcode, position) DO UPDATE SET
                   type = excluded.type,
                   url = excluded.url,
                   thumbnail_url = excluded.thumbnail_url,
                   local_path = excluded.local_path,
                   missing = excluded.missing,
                   source = excluded.source""",
            (
                shortcode,
                position,
                merged.get("type"),
                merged.get("url"),
                merged.get("thumbnail_url"),
                merged.get("local_path"),
                missing,
                media_source,
            ),
        )

    # =====================================================
    # LOOKUPS
    # =====================================================
    def save_llm_calls(self, calls):
        """Save a batch of LLM calls, one row each (see text_tables.Haiku)."""

        with self.transaction():
            self.db.executemany(
                """INSERT INTO llm_calls (call_id, run_id, called_at_utc, purpose, model, input, output,
                       input_tokens, output_tokens, cost_usd, status)
                   VALUES (:call_id, :run_id, :called_at_utc, :purpose, :model, :input, :output,
                           :input_tokens, :output_tokens, :cost_usd, :status)""",
                calls,
            )

    def words_in_media(self):
        """{shortcode: the text read inside its images and videos, plus what is said in its videos}."""

        return {
            r["shortcode"]: r["words"]
            for r in self.db.execute(
                """SELECT shortcode,
                          GROUP_CONCAT(NULLIF(TRIM(COALESCE(text, '') || char(10) || COALESCE(speech, '')), ''),
                                       char(10)) AS words
                   FROM media_text GROUP BY shortcode"""
            )
            if r["words"]
        }

    def latest_run_start(self):
        """When the latest collection run that collected something started (its first task).
        Tasks less than RUN_GAP apart belong to the same run."""

        times = [r[0] for r in self.db.execute(
            "SELECT started_at_utc FROM runs WHERE ok = 1 ORDER BY started_at_utc DESC")]

        if not times:
            return None

        start = times[0]

        for earlier in times[1:]:

            if datetime.fromisoformat(start) - datetime.fromisoformat(earlier) > RUN_GAP:
                break

            start = earlier

        return start

    def known_shortcodes(self, bank_id, limit=100):
        """Recent shortcodes for a bank — lets collectors stop early (incremental)."""

        rows = self.db.execute(
            """SELECT shortcode FROM posts
               WHERE bank_id = ? AND kind != 'story'
               ORDER BY posted_at_utc DESC LIMIT ?""",
            (bank_id, limit),
        ).fetchall()

        return {r["shortcode"] for r in rows}

    def oldest_post(self, bank_id):
        """Posting time of the oldest stored post — shows how far back history goes."""

        row = self.db.execute(
            """SELECT MIN(posted_at_utc) AS oldest FROM posts
               WHERE bank_id = ? AND kind != 'story'""",
            (bank_id,),
        ).fetchone()

        return row["oldest"]

    def missing_videos(self, bank_ids=None):
        """Recent posts that have a video Instagram's API didn't give us a file for. One still missing
        after ENGAGEMENT_TRACK_DAYS stops being visited, so it can't use up visits for ever."""

        oldest = (datetime.now(timezone.utc) - timedelta(days=config.ENGAGEMENT_TRACK_DAYS)).isoformat()

        rows = self.db.execute(
            """SELECT DISTINCT p.shortcode, p.bank_id, p.posted_at_utc
               FROM media m JOIN posts p ON p.shortcode = m.shortcode
               WHERE m.missing = 1 AND p.kind != 'story' AND p.posted_at_utc >= ?
               ORDER BY p.posted_at_utc DESC""", (oldest,)
        ).fetchall()

        return [
            {"shortcode": r["shortcode"], "bank_id": r["bank_id"]}
            for r in rows
            if bank_ids is None or r["bank_id"] in bank_ids
        ]

    # =====================================================
    # RUN LOG
    # =====================================================
    def start_run(self, bank_id, collector, task):

        cursor = self.db.execute(
            """INSERT INTO runs (bank_id, collector, task, started_at_utc)
               VALUES (?, ?, ?, ?)""",
            (bank_id, collector, task, utcnow()),
        )

        self.db.commit()

        return cursor.lastrowid

    def finish_run(self, run_id, items_found, ok, error=None):

        self.db.execute(
            """UPDATE runs SET finished_at_utc = ?, items_found = ?, ok = ?, error = ?
               WHERE id = ?""",
            (utcnow(), items_found, int(ok), error, run_id),
        )

        self.db.commit()

    def ran_recently(self, bank_id, collector, task, hours):

        cutoff = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()

        row = self.db.execute(
            """SELECT 1 FROM runs
               WHERE bank_id = ? AND collector = ? AND task = ? AND ok = 1
                 AND started_at_utc >= ?
               LIMIT 1""",
            (bank_id, collector, task, cutoff),
        ).fetchone()

        return row is not None

    def _api_just_failed(self, bank_id):
        """True if the bank's most recent API attempt failed and no browser
        profile collection has succeeded since — the browser should cover it now."""

        last_api = self.db.execute(
            """SELECT ok, started_at_utc FROM runs
               WHERE bank_id = ? AND collector = 'api' AND task = 'profile'
               ORDER BY id DESC LIMIT 1""",
            (bank_id,),
        ).fetchone()

        if last_api is None or last_api["ok"]:
            return False

        covered = self.db.execute(
            """SELECT 1 FROM runs
               WHERE bank_id = ? AND collector = 'browser' AND task = 'profile'
                 AND ok = 1 AND started_at_utc >= ?
               LIMIT 1""",
            (bank_id, last_api["started_at_utc"]),
        ).fetchone()

        return covered is None

    def banks_api_just_failed(self, banks):
        """Bank ids whose latest API attempt failed and the browser hasn't covered yet."""
        return [b["id"] for b in banks if self._api_just_failed(b["id"])]

    # =====================================================
    # GAPS — what Module 2 (browser) should collect
    # =====================================================
    def find_gaps(self, banks):
        """
        stories  → banks with stories enabled and none collected recently
                   (the API never provides stories)
        profiles → banks whose LATEST API attempt failed (and the browser hasn't
                   covered it since), or with no successful profile collection
                   recently (API isn't set up yet, or wasn't run)
                   — or, if BROWSER_TRACKS_REPOSTS, every bank not visited by the
                   browser recently (reposts are only visible in the browser)
        videos   → posts whose video file the API withheld
        comments → posts whose comment text is due (the API never gives comment text)
        mentions → banks whose mentions by other users weren't searched recently
                   (the API can't search other users' posts)
        """

        gaps = {"stories": [], "profiles": [], "videos": [], "comments": [], "mentions": []}

        for bank in banks:

            bank_id = bank["id"]

            if bank["instagram"].get("stories") and not self.ran_recently(
                bank_id, "browser", "stories", config.STORIES_EVERY_HOURS
            ):
                gaps["stories"].append(bank_id)

            if bank["instagram"].get("mentions") and not self.ran_recently(
                bank_id, "browser", "mentions", config.MENTIONS_EVERY_HOURS
            ):
                gaps["mentions"].append(bank_id)

            collected = self.ran_recently(
                bank_id, "api", "profile", config.PROFILE_FRESH_HOURS
            ) or self.ran_recently(
                bank_id, "browser", "profile", config.PROFILE_FRESH_HOURS
            )

            browser_visited = self.ran_recently(
                bank_id, "browser", "profile", config.PROFILE_FRESH_HOURS
            )

            if (
                not collected
                or self._api_just_failed(bank_id)
                or (config.BROWSER_TRACKS_REPOSTS and not browser_visited)
            ):
                gaps["profiles"].append(bank_id)

        bank_ids = {b["id"] for b in banks}

        gaps["videos"] = self.missing_videos(bank_ids)

        gaps["comments"] = self.posts_needing_comments(bank_ids)

        return gaps

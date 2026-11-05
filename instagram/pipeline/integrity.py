# =========================================================
# DATA CHECK — proves the database has no duplicates and no loose rows
# =========================================================
# Run at the end of every 3- main.py run (and by the tests). The database
# itself already refuses duplicates (see 9- docs/5- DEDUPLICATION.md);
# this check confirms it, so a problem is reported in the run it appears
# in, instead of being found later by hand.
#
# problems(db)             a list of problems — empty means clean
# remove_exact_repeats(db) rows identical in everything but their ID, reduced to one
# repeated_content(db)     what repeats in the content, one line for the run summary
# =========================================================

# the key that identifies one row in each table (the database enforces these)
UNIQUE_KEYS = {
    "posts": "shortcode",
    "media": "shortcode, position",
    "engagement": "shortcode, source, run_id",
    "comments": "comment_id",
    "mentions": "shortcode, bank_id",
    "mention_comments": "comment_id, bank_id",
    "mentions_not_about": "shortcode, bank_id",
    "media_text": "shortcode, position",
    "intel": "shortcode",
    "comment_insights": "shortcode",
    "mention_insights": "shortcode, bank_id",
    "text_en": "run_id, post_id, bank_id, source, item_ref",
    "text_ar": "run_id, post_id, bank_id, source, item_ref",
    "llm_calls": "call_id",
}

# rows that should never exist: each query counts them
LOOSE_ROWS = {
    "media without its post":
        "SELECT COUNT(*) FROM media m WHERE NOT EXISTS (SELECT 1 FROM posts p WHERE p.shortcode = m.shortcode)",
    "engagement readings without their post":
        "SELECT COUNT(*) FROM engagement e WHERE NOT EXISTS (SELECT 1 FROM posts p WHERE p.shortcode = e.shortcode)",
    "comments without their post":
        "SELECT COUNT(*) FROM comments c WHERE NOT EXISTS (SELECT 1 FROM posts p WHERE p.shortcode = c.shortcode)",
    "comments on posts by others without their post":
        """SELECT COUNT(*) FROM mention_comments c WHERE NOT EXISTS
               (SELECT 1 FROM mentions m WHERE m.shortcode = c.shortcode AND m.bank_id = c.bank_id)""",
    "media_text without its media item":
        """SELECT COUNT(*) FROM media_text t WHERE NOT EXISTS
               (SELECT 1 FROM media m WHERE m.shortcode = t.shortcode AND m.position = t.position)""",
    "intel without its post":
        "SELECT COUNT(*) FROM intel i WHERE NOT EXISTS (SELECT 1 FROM posts p WHERE p.shortcode = i.shortcode)",
    "a bank's own post also stored as a post by others":
        """SELECT COUNT(*) FROM mentions m WHERE EXISTS
               (SELECT 1 FROM posts p WHERE p.shortcode = m.shortcode AND p.bank_id = m.bank_id)""",
    "posts by others also recorded as not about the bank":
        """SELECT COUNT(*) FROM mentions m WHERE EXISTS
               (SELECT 1 FROM mentions_not_about n WHERE n.shortcode = m.shortcode AND n.bank_id = m.bank_id)""",
    "text_en rows without their text_ar twin":
        """SELECT COUNT(*) FROM text_en e WHERE NOT EXISTS (SELECT 1 FROM text_ar a
               WHERE (a.run_id, a.post_id, a.bank_id, a.source, a.item_ref)
                   = (e.run_id, e.post_id, e.bank_id, e.source, e.item_ref))""",
    "text_ar rows without their text_en twin":
        """SELECT COUNT(*) FROM text_ar a WHERE NOT EXISTS (SELECT 1 FROM text_en e
               WHERE (e.run_id, e.post_id, e.bank_id, e.source, e.item_ref)
                   = (a.run_id, a.post_id, a.bank_id, a.source, a.item_ref))""",
}


# records removed when another record is the same in every column except its ID, and the rows that
# depend on them. Tables of readings and labels aren't here: two posts with the same numbers or the
# same labels are still two posts. Media isn't either: each row names its own stored file.
EXACT_REPEATS = {
    "posts": ("shortcode", ("media", "media_text", "engagement", "comments", "intel", "comment_insights")),
    "comments": ("comment_id", ()),
    "mentions": ("shortcode", ("mention_comments", "mention_insights")),
    "mention_comments": ("comment_id", ()),
    "mentions_not_about": ("shortcode", ()),
}


def columns(db, table):

    return [r[1] for r in db.execute(f"PRAGMA table_info({table})")]


def remove_exact_repeats(db):
    """Keeps one of each set of identical records. Returns {table: rows removed}, only where there were any."""

    removed = {}

    for table, (id_column, related) in EXACT_REPEATS.items():

        rest = ", ".join(c for c in columns(db, table) if c != id_column)

        repeats = db.execute(
            f"""SELECT {id_column}, bank_id FROM (SELECT {id_column}, bank_id,
                    ROW_NUMBER() OVER (PARTITION BY {rest} ORDER BY {id_column}) AS copy FROM {table})
                WHERE copy > 1""").fetchall()

        for record_id, bank_id in repeats:

            db.execute(f"DELETE FROM {table} WHERE {id_column} = ? AND bank_id = ?", (record_id, bank_id))

            for other in related:

                of_bank = "bank_id" in columns(db, other)

                db.execute(f"DELETE FROM {other} WHERE shortcode = ?" + (" AND bank_id = ?" if of_bank else ""),
                           (record_id, bank_id) if of_bank else (record_id,))

        if repeats:
            removed[table] = len(repeats)

    db.commit()

    return removed


def repeated_content(db):
    """One line: text rows unchanged since the run before, texts translated twice, reposts linked."""

    runs = [r[0] for r in db.execute("SELECT DISTINCT run_id FROM text_en ORDER BY run_id DESC LIMIT 2")]

    unchanged = db.execute(
        """SELECT COUNT(*) FROM text_en a JOIN text_en b USING (post_id, bank_id, source, item_ref)
           WHERE a.run_id = ? AND b.run_id = ? AND a.source_hash = b.source_hash AND a.metadata = b.metadata""",
        tuple(runs)).fetchone()[0] if len(runs) == 2 else 0

    rows = db.execute("SELECT COUNT(*) FROM text_en WHERE run_id = ?", runs[:1]).fetchone()[0] if runs else 0

    translated_twice = db.execute(
        """SELECT COUNT(*) FROM (SELECT 1 FROM llm_calls WHERE purpose = 'translation' AND status = 'ok'
           GROUP BY input HAVING COUNT(*) > 1)""").fetchone()[0]

    reposts = db.execute("SELECT COUNT(*) FROM intel WHERE repost_of IS NOT NULL").fetchone()[0]

    return (f"Repeated content: {unchanged} of {rows} text rows unchanged since the run before, "
            f"{translated_twice} texts translated twice, {reposts} reposts linked.")


def problems(db):
    """Everything wrong with the data, as readable lines. Empty list = no duplicates, no loose rows."""

    found = []

    for table, key in UNIQUE_KEYS.items():

        repeated = db.execute(
            f"SELECT COUNT(*) FROM (SELECT 1 FROM {table} GROUP BY {key} HAVING COUNT(*) > 1)"
        ).fetchone()[0]

        if repeated:
            found.append(f"{table}: {repeated} key(s) stored more than once ({key})")

    for what, query in LOOSE_ROWS.items():

        count = db.execute(query).fetchone()[0]

        if count:
            found.append(f"{count} {what}")

    return found

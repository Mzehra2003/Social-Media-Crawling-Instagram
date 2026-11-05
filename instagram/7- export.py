# =========================================================
# EXPORT — collected Instagram data to Excel
# =========================================================
# One workbook with ten sheets:
#   Summary            — per bank: posts by type, stories, comments, bank replies, last run
#   Posts              — one row per post / reel / carousel, with likes, comments, views, reposts,
#                        the text read inside its images / video, its intel (campaign type,
#                        products, offer, CTA, segment, end date) and comment insights (analysis)
#   Stories            — one row per story, with the text read inside it
#   Comments           — every collected comment (username, text, likes, reply, bank's own)
#   Comments on others' posts — comments that pass the noise rules and Haiku's check, with why each was kept
#   Engagement history — every reading of each post's numbers (how they grew over time)
#   Posts by others    — posts by other users about a bank (noise filtered out when collected)
#   Text (English) /   — every piece of text from the latest run (captions, text in images,
#   Text (Arabic)        video scenes, speech, comments, posts by others) in that language, with
#                        its link, numbers and stored image / video / screenshot
#   LLM calls          — every call to the LLM: unique ID, input, output, model, tokens, cost
# Saved as 8- data/instagram_data.xlsx (the same file every time, so it's always
# the latest); 3- main.py writes it at the end of every run.
# Times are shown in UAE time. Links, images, videos and media folders are clickable.
#
# Usage (from the repo folder):
#   python "instagram/7- export.py"             # everything collected
#   python "instagram/7- export.py" --days 7    # only items posted in the last 7 days
# =========================================================
import argparse
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import config  # noqa: E402
from pipeline.mention_filter import banks_named  # noqa: E402
from pipeline.privacy import masked  # noqa: E402
from pipeline.store import Store  # noqa: E402


HEADER_FILL = PatternFill("solid", fgColor="1F3864")

HEADER_FONT = Font(bold=True, color="FFFFFF")

LINK_FONT = Font(color="0563C1", underline="single")

HASHTAG = re.compile(r"#(\w+)", re.UNICODE)


# =========================================================
# HELPERS
# =========================================================
def uae_time(iso):
    """UTC ISO text → UAE local time (Excel date, no time zone)."""

    if not iso:
        return None

    return datetime.fromisoformat(iso).astimezone(config.UAE).replace(tzinfo=None)


def joined(values):
    return ", ".join(v for v in values if v) if values else ""


def media_folder_link(bank_id, shortcode):
    """The post's media folder, relative to the export file (which sits in 8- data/)."""

    folder = os.path.join(config.MEDIA_DIR, bank_id, shortcode)

    return os.path.relpath(folder, config.DATA_DIR) if os.path.isdir(folder) else None


def other_banks_named(comment, names):
    """The other banks a comment tags or names."""

    return ", ".join(names.get(b, b) for b in banks_named(comment["text"]) if b != comment["bank_id"])


PIECES = {"caption": "Caption", "image_text": "Text in image", "video_scene": "Video scene",
          "video_speech": "Video speech", "comment": "Comment", "mention_caption": "Post by others",
          "mention_comment": "Comment on a post by others"}

LANGUAGES = {"en": "English", "ar": "Arabic", "mixed": "both", "none": "—"}

ORIGINS = {"original": "as written", "bank_version": "bank's own version", "translated": "translated"}


def text_sheet(ws, db, table, column, names, since):
    """The latest version of every piece of text in text_en / text_ar, as of the run that last saw it,
    with its metadata (link, numbers, stored file) in plain columns instead of JSON. A retried or quiet
    run can't shorten it. A post or comment since set aside by the relevance check isn't shown."""

    run = db.execute(f"SELECT MAX(run_id) FROM {table}").fetchone()[0]

    rows = []

    for r in db.execute(
        f"""SELECT * FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY post_id, bank_id, source, item_ref
                                                        ORDER BY run_id DESC) AS version FROM {table}) t
            WHERE version = 1 AND (posted_at_utc >= ? OR posted_at_utc IS NULL)
              AND (source != 'mention_caption' OR EXISTS (SELECT 1 FROM mentions m WHERE m.shortcode = t.post_id
                       AND m.bank_id = t.bank_id AND m.relevance_checked_at_utc IS NOT NULL))
              AND (source != 'mention_comment' OR EXISTS (SELECT 1 FROM mention_comments c WHERE c.comment_id = t.item_ref
                       AND c.bank_id = t.bank_id AND c.relevant = 1))
            ORDER BY bank_id, posted_at_utc DESC, post_id, source, item_ref""",
        (since,),
    ):
        meta = json.loads(r["metadata"] or "{}")

        # this piece's file, or the post's first (the oldest snapshots name a screenshot and a post link)
        file = meta.get("file") or meta.get("screenshot") or (meta.get("files") or [None])[0]

        rows.append([
            (names.get(r["bank_id"], r["bank_id"]), None),
            (meta.get("link") or meta.get("post_link"), meta.get("link") or meta.get("post_link")),
            (PIECES.get(r["source"], r["source"]), None),
            ("@" + r["author"] if r["author"] else "", None),
            (uae_time(r["posted_at_utc"]), None),
            (r[column], None),
            (LANGUAGES.get(r["original_language"]), None),
            (ORIGINS.get(r["text_origin"]) if r[column] is not None else "waiting for translation", None),
            (meta.get("likes"), None),
            (meta.get("comments"), None),
            (meta.get("views"), None),
            (meta.get("reposts"), None),
            (file, file),   # stored relative to 8- data/, where the export file sits
        ])

    write_sheet(
        ws,
        ["Bank", "Instagram link", "Piece", "Written by", "Posted (UAE)", "Text", "Written in", "This text is",
         "Likes", "Comments", "Views", "Reposts", "Image / video / screenshot"],
        rows,
        widths=[24, 40, 14, 20, 17, 90, 11, 20, 8, 10, 10, 9, 50],
        wrap_columns={6},
    )

    ws.append([])

    ws.append([f"The latest version of every piece. Newest run: {uae_time(run):%Y-%m-%d %H:%M} UAE" if run else "No text tables yet"])


def cell_value(value):
    """Characters Excel can't hold make saving fail, and its limit per cell is 32,767 characters."""

    return ILLEGAL_CHARACTERS_RE.sub("", value)[:32767] if isinstance(value, str) else value


def write_sheet(ws, headers, rows, widths, link_columns=(), wrap_columns=()):

    ws.append(headers)

    for cell in ws[1]:
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(vertical="center")

    for row in rows:

        ws.append([cell_value(value) for value, _ in row])

        r = ws.max_row

        for c, (value, link) in enumerate(row, start=1):

            cell = ws.cell(row=r, column=c)

            if cell.data_type == "f":   # a comment like "=)" is text, not a formula
                cell.data_type = "s"

            if link and len(link) < 2000:   # Excel's limit for a link
                cell.hyperlink = link
                cell.font = LINK_FONT

            if isinstance(value, datetime):
                cell.number_format = "yyyy-mm-dd hh:mm"

            if c in wrap_columns:
                cell.alignment = Alignment(wrap_text=True, vertical="top")
            else:
                cell.alignment = Alignment(vertical="top")

    for c, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(c)].width = width

    ws.freeze_panes = "B2"

    if ws.max_row > 1:
        ws.auto_filter.ref = ws.dimensions


# =========================================================
# SHEETS — one function each; d holds what several sheets share (see read_data)
# =========================================================
def intel_list(row, key, sep=", "):
    """A list field of an intel row, as text."""

    return masked(sep.join(json.loads(row[key]))) if row and row[key] else ""


def topics(row):
    """Products customers bring up in a post's comments, e.g. "card (3), app (1)"."""

    counts = json.loads(row["topics"]) if row and row["topics"] else {}

    return ", ".join(f"{k} ({v})" for k, v in sorted(counts.items(), key=lambda kv: -kv[1]))


def posts_sheet(ws, d):
    """One row per post, reel or carousel, with its numbers, text, intel and comment insights."""

    names, media_text, intel, insights, comment_stats = d.names, d.media_text, d.intel, d.insights, d.comment_stats

    rows = []

    for p in d.posts:

        extras = json.loads(p["extras"]) if p["extras"] else {}

        url = config.POST_URL.format(p['shortcode'])

        folder = media_folder_link(p["bank_id"], p["shortcode"])

        rows.append([
            (names.get(p["bank_id"], p["bank_id"]), None),
            (uae_time(p["posted_at_utc"]), None),
            (p["kind"], None),
            (masked(p["caption"]), None),
            (masked(media_text.get(p["shortcode"], "")), None),
            (intel[p["shortcode"]]["campaign_type"] if p["shortcode"] in intel else None, None),
            (intel_list(intel.get(p["shortcode"]), "products"), None),
            (intel_list(intel.get(p["shortcode"]), "offers", "\n"), None),
            (intel_list(intel.get(p["shortcode"]), "cta", "\n"), None),
            (intel_list(intel.get(p["shortcode"]), "segments"), None),
            (intel_list(intel.get(p["shortcode"]), "valid_until"), None),
            (p["likes"], None),
            (p["comments"], None),
            (p["views"], None),
            (p["reposts"], None),
            (comment_stats.get(p["shortcode"], (0, 0))[0], None),
            (comment_stats.get(p["shortcode"], (0, 0))[1], None),
            (topics(insights.get(p["shortcode"])), None),
            (insights[p["shortcode"]]["questions"] if p["shortcode"] in insights else None, None),
            (insights[p["shortcode"]]["questions_answered"] if p["shortcode"] in insights else None, None),
            (joined(HASHTAG.findall(p["caption"] or "")), None),
            (joined(extras.get("collaborators")), None),
            (url, url),
            (p["media_count"], None),
            ("open folder" if folder else "", folder),
            (uae_time(p["first_seen_utc"]), None),
        ])

    write_sheet(
        ws,
        ["Bank", "Posted (UAE)", "Type", "Caption", "Text in images/video + speech",
         "Campaign type", "Products", "Offer", "Call to action", "Customer segment", "Valid until",
         "Likes", "Comments", "Views", "Reposts",
         "Comments collected", "Bank replies",
         "Customers bring up", "Customer questions", "Questions answered", "Hashtags",
         "Collaborators", "Instagram link", "Media files", "Media", "First collected (UAE)"],
        rows,
        widths=[26, 17, 10, 70, 60, 20, 24, 50, 35, 24, 12, 8, 10, 9, 9, 11, 9, 26, 10, 10, 30, 22, 42, 11, 12, 20],
        wrap_columns={4, 5, 8, 9},
    )


def stories_sheet(ws, d):
    """One row per story, with the text read inside it, its links and intel."""

    names, media_text, intel = d.names, d.media_text, d.intel

    rows = []

    for s in d.stories:

        extras = json.loads(s["extras"]) if s["extras"] else {}

        shared = extras.get("shared_posts") or []

        links = (extras.get("links") or []) + (extras.get("cta_links") or [])

        folder = media_folder_link(s["bank_id"], s["shortcode"])

        shared_url = config.POST_URL.format(shared[0]) if shared else None

        rows.append([
            (names.get(s["bank_id"], s["bank_id"]), None),
            (uae_time(s["posted_at_utc"]), None),
            (uae_time(s["expires_at_utc"]), None),
            (s["media_types"] or "", None),
            (masked(media_text.get(s["shortcode"], "")), None),
            (intel[s["shortcode"]]["campaign_type"] if s["shortcode"] in intel else None, None),
            (intel_list(intel.get(s["shortcode"]), "offers", "\n"), None),
            (intel_list(intel.get(s["shortcode"]), "valid_until"), None),
            ("\n".join(links), links[0] if links else None),
            (joined(extras.get("mentions")), None),
            (joined(extras.get("hashtags")), None),
            (shared_url or "", shared_url),
            ("open folder" if folder else "", folder),
            (uae_time(s["first_seen_utc"]), None),
        ])

    write_sheet(
        ws,
        ["Bank", "Posted (UAE)", "Expires (UAE)", "Type", "Text in image/video + speech",
         "Campaign type", "Offer", "Valid until", "Links", "Mentions",
         "Hashtags", "Shares post", "Media", "First collected (UAE)"],
        rows,
        widths=[26, 17, 17, 8, 60, 20, 50, 12, 70, 20, 22, 42, 12, 20],
        wrap_columns={5, 7, 9},
    )


def comments_sheet(ws, d):
    """Comments on the banks' own posts: customers' and the bank's replies."""

    db, names, since = d.db, d.names, d.since

    rows = []

    for c in db.execute(
        """SELECT c.*, p.posted_at_utc FROM comments c JOIN posts p ON p.shortcode = c.shortcode
           WHERE p.posted_at_utc >= ? ORDER BY p.posted_at_utc DESC, c.created_at_utc""",
        (since,),
    ):
        url = config.POST_URL.format(c['shortcode'])
        rows.append([
            (names.get(c["bank_id"], c["bank_id"]), None),
            (url, url),
            (uae_time(c["created_at_utc"]), None),
            (c["username"], None),
            (masked(c["text"]), None),
            (c["likes"], None),
            ("reply" if c["parent_id"] else "comment", None),
            ("BANK" if c["is_bank"] else "", None),
            (other_banks_named(c, names), None),
        ])

    write_sheet(
        ws,
        ["Bank", "Post", "Commented (UAE)", "Username", "Comment", "Likes", "Comment / reply", "Bank's own", "Also names"],
        rows,
        widths=[26, 42, 17, 22, 80, 7, 15, 10, 26],
        wrap_columns={5},
    )


def others_comments_sheet(ws, d):
    """Comments on posts by others that pass the noise rules, with why each was kept."""

    db, names, since = d.db, d.names, d.since

    rows = []

    for c in db.execute(
        """SELECT c.*, m.author FROM mention_comments c
           JOIN mentions m ON m.shortcode = c.shortcode AND m.bank_id = c.bank_id
           WHERE c.relevant = 1 AND c.created_at_utc >= ? ORDER BY c.created_at_utc DESC""",
        (since,),
    ):
        url = config.POST_URL.format(c["shortcode"])
        rows.append([
            (names.get(c["bank_id"], c["bank_id"]), None),
            ("@" + (c["author"] or ""), None),
            (url, url),
            (uae_time(c["created_at_utc"]), None),
            (c["username"], None),
            (masked(c["text"]), None),
            (c["likes"], None),
            ("reply" if c["parent_id"] else "comment", None),
            (c["kept_because"], None),
            (other_banks_named(c, names), None),
        ])

    write_sheet(
        ws,
        ["Bank", "Post by", "Post", "Commented (UAE)", "Username", "Comment", "Likes", "Comment / reply",
         "Kept because", "Also names"],
        rows,
        widths=[26, 24, 42, 17, 22, 80, 7, 15, 24, 26],
        wrap_columns={6},
    )


def engagement_sheet(ws, d):
    """Every reading of each post's numbers: how they grew over time."""

    db, names, since = d.db, d.names, d.since

    rows = []

    for e in db.execute(
        """SELECT e.*, p.bank_id, p.kind, p.posted_at_utc FROM engagement e
           JOIN posts p ON p.shortcode = e.shortcode
           WHERE p.posted_at_utc >= ? ORDER BY p.posted_at_utc DESC, e.collected_at_utc""",
        (since,),
    ):
        url = config.POST_URL.format(e['shortcode'])
        rows.append([
            (names.get(e["bank_id"], e["bank_id"]), None),
            (url, url),
            (e["kind"], None),
            (uae_time(e["posted_at_utc"]), None),
            (uae_time(e["collected_at_utc"]), None),
            (e["source"], None),
            (e["likes"], None),
            (e["comments"], None),
            (e["views"], None),
            (e["reposts"], None),
        ])

    write_sheet(
        ws,
        ["Bank", "Post", "Type", "Posted (UAE)", "Read at (UAE)", "Source", "Likes", "Comments", "Views", "Reposts"],
        rows,
        widths=[26, 42, 10, 17, 17, 9, 8, 10, 9, 9],
    )


def mentions_sheet(ws, d):
    """Posts by other users about a bank."""

    db, names, since = d.db, d.names, d.since

    rows = []

    for m in db.execute(
        """SELECT m.*, mi.products, mi.offers, mi.segments, mi.post_type
           FROM mentions m JOIN mention_insights mi ON mi.shortcode = m.shortcode AND mi.bank_id = m.bank_id
           WHERE m.posted_at_utc >= ? OR m.posted_at_utc IS NULL
           ORDER BY m.posted_at_utc DESC""",
        (since,),
    ):
        url = config.POST_URL.format(m['shortcode'])
        rows.append([
            (names.get(m["bank_id"], m["bank_id"]), None),
            ("@" + (m["author"] or ""), None),
            (uae_time(m["posted_at_utc"]), None),
            (m["post_type"], None),
            (masked(m["caption"]), None),
            (", ".join(json.loads(m["products"])), None),
            (masked("\n".join(json.loads(m["offers"]))), None),
            (", ".join(json.loads(m["segments"])), None),
            (m["likes"], None),
            (m["comments"], None),
            (m["found_via"], None),
            (url, url),
        ])

    write_sheet(
        ws,
        ["Bank", "Posted by", "Posted (UAE)", "Type of post", "What they post", "Products", "Offer",
         "Customer segment", "Likes", "Comments", "Found via", "Instagram link"],
        rows,
        widths=[26, 24, 17, 16, 90, 24, 50, 24, 8, 10, 14, 42],
        wrap_columns={5, 7},
    )


def llm_sheet(ws, d):
    """Every call to the LLM: unique ID, input, output, model, tokens, cost."""

    db = d.db

    rows = []

    for c in db.execute("SELECT * FROM llm_calls ORDER BY called_at_utc DESC"):
        rows.append([(c["call_id"], None), (uae_time(c["called_at_utc"]), None), (c["purpose"], None), (c["model"], None),
                     (c["input"], None), (c["output"], None), (c["input_tokens"], None), (c["output_tokens"], None),
                     (c["cost_usd"], None), (c["status"], None)])

    write_sheet(
        ws,
        ["Call ID", "Called (UAE)", "Purpose", "Model", "Input", "Output", "Input tokens", "Output tokens",
         "Cost (USD)", "Status"],
        rows,
        widths=[34, 17, 18, 18, 70, 70, 8, 8, 10, 24],
        wrap_columns={5, 6},
    )

    total = db.execute("SELECT COUNT(*), COALESCE(SUM(cost_usd), 0) FROM llm_calls").fetchone()

    ws.append([])

    ws.append([f"{total[0]} calls, ${total[1]:.4f} in total"])


def summary_sheet(ws, d, days):
    """Per bank: posts by type, stories, comments, bank replies, last run; and where to find what."""

    db, comment_stats = d.db, d.comment_stats

    rows = []

    for bank in config.BANKS:

        bank_posts = [p for p in d.posts if p["bank_id"] == bank["id"]]

        count = lambda kind: sum(1 for p in bank_posts if p["kind"] == kind)  # noqa: E731

        last_run = db.execute(
            """SELECT started_at_utc, ok FROM runs
               WHERE bank_id = ? AND collector = 'browser' AND task = 'profile'
               ORDER BY id DESC LIMIT 1""",
            (bank["id"],),
        ).fetchone()

        profile_url = f"https://www.instagram.com/{bank['instagram']['handle']}/"

        rows.append([
            (bank["name"], None),
            ("@" + bank["instagram"]["handle"], profile_url),
            (len(bank_posts), None),
            (count("reel"), None),
            (count("carousel"), None),
            (count("image") + count("video"), None),
            (sum(1 for s in d.stories if s["bank_id"] == bank["id"]), None),
            (sum(comment_stats.get(p["shortcode"], (0, 0))[0] for p in bank_posts), None),
            (sum(comment_stats.get(p["shortcode"], (0, 0))[1] or 0 for p in bank_posts), None),
            (uae_time(bank_posts[0]["posted_at_utc"]) if bank_posts else None, None),
            (uae_time(last_run["started_at_utc"]) if last_run else None, None),
            (("OK" if last_run["ok"] else "FAILED") if last_run else "never", None),
        ])

    write_sheet(
        ws,
        ["Bank", "Instagram", "Posts", "Reels", "Carousels", "Images/videos",
         "Stories", "Comments collected", "Bank replies", "Newest post (UAE)", "Last collected (UAE)", "Last run"],
        rows,
        widths=[28, 18, 8, 8, 11, 14, 9, 11, 9, 19, 21, 10],
    )

    ws.append([])
    ws.append([f"Exported {datetime.now(config.UAE):%Y-%m-%d %H:%M} UAE"
               + (f" — items posted in the last {days} days" if days else " — all collected items")])

    ws.append([])
    for line in ("WHERE TO FIND WHAT",
                 "Text (English) / Text (Arabic): every caption, text in an image, video scene, speech, comment and post "
                 "by others — with its link, likes, comments, views, reposts and its image / video / screenshot (click to open)",
                 "Posts, Stories: one row per post or story, with its intel (campaign type, products, offers…)",
                 "Comments, Comments on others' posts, Engagement history, Posts by others: the details behind the numbers",
                 "LLM calls: every call to the LLM, with its unique ID, input, output, model and cost",
                 "Personal numbers (IBANs, Emirates IDs, phone, card and account numbers) are masked throughout"):
        ws.append([line])


# =========================================================
# EXPORT
# =========================================================
def read_data(store, days):
    """What several sheets share."""

    db = store.db

    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat() if days else ""

    def posts_of(condition, extra_column):
        return db.execute(
            f"""SELECT p.*, {extra_column} FROM posts p LEFT JOIN media m ON m.shortcode = p.shortcode
                WHERE {condition} AND p.posted_at_utc >= ?
                GROUP BY p.shortcode ORDER BY p.posted_at_utc DESC""",
            (since,),
        ).fetchall()

    def by_post(sql):
        """Rows of an analysis table by shortcode (empty if the analysis hasn't run yet)."""
        return {r["shortcode"]: r for r in db.execute(sql)}

    return SimpleNamespace(
        db=db,
        since=since,
        names={b["id"]: b["name"] for b in config.BANKS},
        posts=posts_of("p.kind != 'story'", "COUNT(m.position) AS media_count"),
        stories=posts_of("p.kind = 'story'", "GROUP_CONCAT(m.type) AS media_types"),
        media_text=store.words_in_media(),   # text inside images/videos + what is said in videos
        intel=by_post("SELECT * FROM intel"),
        insights=by_post("SELECT * FROM comment_insights"),
        comment_stats={
            r["shortcode"]: (r["n"], r["bank"])
            for r in db.execute("SELECT shortcode, COUNT(*) AS n, SUM(is_bank) AS bank FROM comments GROUP BY shortcode")
        },
    )


def export(days=None):

    if not os.path.exists(config.DB_PATH):
        print("❌ No database yet — run the crawler first.")
        return None

    store = Store()   # same schema and upgrades as the collectors

    d = read_data(store, days)

    wb = Workbook()

    wb.active.title = "Summary"

    summary_sheet(wb.active, d, days)

    text_sheet(wb.create_sheet("Text (English)"), d.db, "text_en", "text_eng", d.names, d.since)

    text_sheet(wb.create_sheet("Text (Arabic)"), d.db, "text_ar", "text_ar", d.names, d.since)

    posts_sheet(wb.create_sheet("Posts"), d)

    stories_sheet(wb.create_sheet("Stories"), d)

    comments_sheet(wb.create_sheet("Comments"), d)

    others_comments_sheet(wb.create_sheet("Comments on others' posts"), d)

    engagement_sheet(wb.create_sheet("Engagement history"), d)

    mentions_sheet(wb.create_sheet("Posts by others"), d)

    llm_sheet(wb.create_sheet("LLM calls"), d)

    store.close()

    # always the same file, so it's always the latest; replaced in one step, so a crash can't leave half of it
    path = config.EXPORT_FILE

    unfinished = path + ".tmp"

    wb.save(unfinished)

    try:
        os.replace(unfinished, path)
    except PermissionError:   # the file is open in Excel: save next to it instead of failing
        path = path.replace(".xlsx", f"_{datetime.now():%Y_%m_%d_%H%M}.xlsx")
        os.replace(unfinished, path)
        print("ℹ️  instagram_data.xlsx is open in Excel — saved a dated copy instead.")

    print(f"✅ Exported {len(d.posts)} posts and {len(d.stories)} stories -> {path}")

    return path


if __name__ == "__main__":

    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="Export collected Instagram data to Excel")

    parser.add_argument("--days", type=int, help="only items posted in the last N days")

    args = parser.parse_args()

    export(args.days)

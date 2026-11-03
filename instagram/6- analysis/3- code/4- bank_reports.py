# =========================================================
# BANK REPORTS — one readable report per bank + a cross-bank overview
# =========================================================
# Per-bank reports built from the collected data and keyword rules: it puts together
# the facts already extracted (intel, comment insights, engagement) for the
# last REPORT_DAYS days. Facts only — every number can be traced back to
# posts in the database; the SWOT section lists signals for an analyst to
# judge, not conclusions.
#
# Output: 8- data/reports/<date>/overview.md and 8- data/reports/<date>/<bank>.md
#
# Usage (from the repo folder):
#   python "instagram/6- analysis/3- code/4- bank_reports.py"            # last 7 days
#   python "instagram/6- analysis/3- code/4- bank_reports.py" --days 30
# =========================================================
import argparse
import json
import logging
import os
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone

# make the shared instagram/ folder importable (3- code/ → 6- analysis/ → instagram/)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import config  # noqa: E402
from pipeline.logs import setup_logging  # noqa: E402
from pipeline.privacy import masked  # noqa: E402
from pipeline.store import Store  # noqa: E402


log = logging.getLogger("bank_reports")

def as_list(value):
    return json.loads(value) if value else []


def snippet(text, length):
    """First part of a caption or comment, on one line, personal numbers masked."""
    return " ".join(masked(text or "").split())[:length]


def uae_date(iso):
    return datetime.fromisoformat(iso).astimezone(config.UAE).strftime("%d %b") if iso else "?"


# =========================================================
# GATHER (one bank)
# =========================================================
def gather(db, bank, since):
    """All the facts for one bank over the period, as plain Python data."""

    rows = [dict(r) for r in db.execute(
        """SELECT p.*, i.campaign_type, i.products, i.offers, i.amounts, i.cta, i.segments,
                  i.partners, i.valid_until, i.key_message, i.repost_of,
                  ci.comments_analysed, ci.questions, ci.topics, ci.bank_replies,
                  ci.questions_answered, ci.examples
           FROM posts p
           LEFT JOIN intel i ON i.shortcode = p.shortcode
           LEFT JOIN comment_insights ci ON ci.shortcode = p.shortcode
           WHERE p.bank_id = ? AND p.posted_at_utc >= ?
           ORDER BY p.posted_at_utc DESC""",
        (bank["id"], since),
    )]

    posts = [r for r in rows if r["kind"] != "story"]

    stories = [r for r in rows if r["kind"] == "story"]

    def score(p):
        return (p["likes"] or 0) + 3 * (p["comments"] or 0)

    # a repost (same caption + picture again) is the same campaign: its offers and campaign type count once
    originals = [r for r in rows if not r["repost_of"]]

    offers = []

    for r in originals:
        for o in as_list(r["offers"]):
            offers.append({"text": masked(o), "kind": r["kind"], "date": uae_date(r["posted_at_utc"]),
                           "valid_until": ", ".join(as_list(r["valid_until"])),
                           "url": None if r["kind"] == "story" else config.POST_URL.format(r["shortcode"])})

    with_comments = [p for p in posts if p["comments_analysed"]]

    questions = sum(p["questions"] or 0 for p in with_comments)

    answered = sum(p["questions_answered"] or 0 for p in with_comments)

    topics = Counter()

    examples = []

    for p in with_comments:
        topics.update(json.loads(p["topics"]) if p["topics"] else {})
        examples += as_list(p["examples"])

    by_type = Counter(r["campaign_type"] or "other" for r in originals)

    # average engagement per campaign type (posts only — stories have no public numbers)
    type_engagement = {}

    for t in {p["campaign_type"] or "other" for p in posts}:
        group = [score(p) for p in posts if (p["campaign_type"] or "other") == t]
        type_engagement[t] = round(sum(group) / len(group)) if group else 0

    return {
        "bank": bank,
        "posts": posts,
        "stories": stories,
        "kinds": Counter(p["kind"] for p in posts),
        "campaign_types": by_type,
        "type_engagement": type_engagement,
        "products": Counter(x for r in rows for x in as_list(r["products"])),
        "segments": Counter(x for r in rows for x in as_list(r["segments"])),
        "partners": Counter(x for r in rows for x in as_list(r["partners"])),
        "offers": offers,
        "top_posts": sorted(posts, key=score, reverse=True)[:3],
        "avg_likes": round(sum(p["likes"] or 0 for p in posts) / len(posts)) if posts else 0,
        "avg_views": round(sum(p["views"] for p in posts if p["views"]) /
                           max(1, sum(1 for p in posts if p["views"]))) if any(p["views"] for p in posts) else None,
        "comments": {
            "posts": len(with_comments),
            "analysed": sum(p["comments_analysed"] or 0 for p in with_comments),
            "questions": questions,
            "topics": topics,
            "bank_replies": sum(p["bank_replies"] or 0 for p in with_comments),
            "answered": answered,
            "answer_rate": round(100 * answered / questions) if questions else None,
            "examples": examples,
        },
    }


def gather_mentions(db, bank, since):
    """Posts by other users about the bank, posted since `since`: what they post and how it lands."""

    rows = [dict(r) for r in db.execute(
        """SELECT m.*, mi.products, mi.offers, mi.segments, mi.key_message
           FROM mentions m JOIN mention_insights mi ON mi.shortcode = m.shortcode AND mi.bank_id = m.bank_id
           WHERE m.bank_id = ? AND m.posted_at_utc >= ?
           ORDER BY m.posted_at_utc DESC""",
        (bank["id"], since),
    )]

    return {
        "count": len(rows),
        "products": Counter(p for r in rows for p in as_list(r["products"])),
        "segments": Counter(s for r in rows for s in as_list(r["segments"])),
        "offers": [(r, o) for r in rows for o in as_list(r["offers"])][:5],
        "top": sorted(rows, key=lambda r: (r["likes"] or 0) + 3 * (r["comments"] or 0), reverse=True)[:5],
    }


# =========================================================
# SWOT SIGNALS (facts for an analyst — not conclusions)
# =========================================================
def swot_signals(f, overview):
    """Plain-language signals derived from the facts; each points to its evidence."""

    s = {"Strengths": [], "Weaknesses": [], "Watch (opportunities / threats for us)": []}

    c = f["comments"]

    if f["type_engagement"]:
        best = max(f["type_engagement"], key=f["type_engagement"].get)
        if best != "other":
            s["Strengths"].append(f"Highest average engagement comes from **{best}** posts "
                                  f"(≈{f['type_engagement'][best]} likes + 3×comments per post).")

    if c["answer_rate"] is not None and c["answer_rate"] >= 50:
        s["Strengths"].append(f"Answers customer questions publicly: {c['answered']} of {c['questions']} ({c['answer_rate']}%).")

    if c["answer_rate"] is not None and c["answer_rate"] < 50:
        s["Weaknesses"].append(f"Most customer questions in comments go unanswered publicly: {c['answered']} of {c['questions']} answered.")

    for topic, n in c["topics"].most_common(1):
        s["Watch (opportunities / threats for us)"].append(f"Comments mention **{topic}** most ({n}).")

    for product, n in f["mentions"]["products"].most_common(1):
        s["Watch (opportunities / threats for us)"].append(f"Posts by others mention **{product}** most ({n}).")

    if f["offers"]:
        s["Watch (opportunities / threats for us)"].append(
            f"{len(f['offers'])} offer statement(s) live this period — compare with ours (see Offers).")

    for seg, n in f["segments"].most_common(2):
        s["Watch (opportunities / threats for us)"].append(f"Targeting **{seg}** ({n} posts/stories).")

    for prod, n in f["products"].most_common(2):
        s["Watch (opportunities / threats for us)"].append(f"Pushing **{prod}** ({n} posts/stories).")

    if overview and f["avg_likes"] and overview["median_likes"]:
        if f["avg_likes"] > 1.5 * overview["median_likes"]:
            s["Strengths"].append(f"Average likes per post ({f['avg_likes']}) well above the peer median ({overview['median_likes']}).")
        elif f["avg_likes"] < 0.67 * overview["median_likes"]:
            s["Weaknesses"].append(f"Average likes per post ({f['avg_likes']}) well below the peer median ({overview['median_likes']}).")

    return s


# =========================================================
# WRITE
# =========================================================
def bullet_counts(counter, limit=6):
    return ", ".join(f"{k} ({v})" for k, v in counter.most_common(limit)) or "—"


def bank_markdown(f, days, overview):

    b, c = f["bank"], f["comments"]

    lines = [
        f"# {b['name']} — Instagram, last {days} days",
        f"*Generated {datetime.now(config.UAE):%Y-%m-%d %H:%M} UAE · facts from collected data (keyword rules)*",
        "",
        "## Activity",
        f"- **{len(f['posts'])} posts** ({bullet_counts(f['kinds'])}) and **{len(f['stories'])} stories**",
        f"- Campaign mix: {bullet_counts(f['campaign_types'])}",
        f"- Average likes per post: **{f['avg_likes']}**" + (f" · average views per reel/video: **{f['avg_views']}**" if f["avg_views"] else ""),
        "",
        "## What they're pushing",
        f"- **Products:** {bullet_counts(f['products'])}",
        f"- **Customer segments:** {bullet_counts(f['segments'])}",
        f"- **Partners / mentions:** {bullet_counts(f['partners'])}",
        "",
        "## Offers",
    ]

    if f["offers"]:
        for o in f["offers"][:12]:
            where = f"[post]({o['url']})" if o["url"] else "story"
            until = f" · valid until {o['valid_until']}" if o["valid_until"] else ""
            lines.append(f"- {o['text']} — *{o['date']}, {where}{until}*")
    else:
        lines.append("- No offer statements found this period.")

    lines += ["", "## Best-performing posts (likes + 3×comments)"]

    for p in f["top_posts"]:
        views = f" · {p['views']} views" if p["views"] else ""
        lines.append(f"- [{snippet(p['key_message'] or p['caption'], 90)}]({config.POST_URL.format(p['shortcode'])}) — "
                     f"{p['likes'] or 0} likes · {p['comments'] or 0} comments{views} · {p['campaign_type'] or 'other'}")

    if not f["top_posts"]:
        lines.append("- No posts this period.")

    lines += ["", "## What customers say (collected comments)"]

    if c["analysed"]:
        rate = f"{c['answered']} of {c['questions']} ({c['answer_rate']}%)" if c["questions"] else "no questions"
        lines += [
            f"- **{c['analysed']} comments** on {c['posts']} posts · **{c['questions']} questions**",
            f"- What they bring up: {bullet_counts(c['topics'])}",
            f"- Bank replies: **{c['bank_replies']}** · questions answered: **{rate}**",
        ]
        if c["examples"]:
            lines.append("- *Questions:* " + " · ".join(f"“{snippet(t, 110)}”" for t in c["examples"][:5]))
    else:
        lines.append("- No comments collected for this period yet (comments are read at 2 and 7 days after posting).")

    m = f["mentions"]

    lines += ["", f"## What others post about the bank (last {config.MENTION_REPORT_DAYS} days)"]

    if m["count"]:
        lines += [
            f"- **{m['count']} posts** by other users",
            f"- **Products:** {bullet_counts(m['products'])}",
            f"- **Customer segments:** {bullet_counts(m['segments'])}",
        ]
        if m["offers"]:
            lines.append("- **Offers they mention:** " + " · ".join(
                f"“{snippet(o, 110)}” ([post]({config.POST_URL.format(r['shortcode'])}))" for r, o in m["offers"]))
        lines.append("- **Most engaged:**")
        for r in m["top"]:
            lines.append(f"  - [{snippet(r['key_message'] or r['caption'], 110)}]({config.POST_URL.format(r['shortcode'])}) — "
                         f"{r['likes'] or 0} likes · {r['comments'] or 0} comments · *{uae_date(r['posted_at_utc'])}*")
    else:
        lines.append("- No posts by others found for this period yet (searched every 12 hours).")

    lines += ["", "## SWOT signals", "*Facts to help an analyst — not conclusions.*"]

    for section, items in swot_signals(f, overview).items():
        lines.append(f"- **{section}:** " + (" ".join(items) if items else "—"))

    return "\n".join(lines) + "\n"


def overview_markdown(facts, days):

    lines = [
        f"# Competitor overview — Instagram, last {days} days",
        f"*Generated {datetime.now(config.UAE):%Y-%m-%d %H:%M} UAE · facts from collected data (keyword rules)*",
        "",
        "| Bank | Posts | Stories | Offers | Top campaign type | Top product | Avg likes | Comments | Questions answered | Posts by others* |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]

    for f in facts:
        c = f["comments"]
        top_type = next((t for t, _ in f["campaign_types"].most_common() if t != "other"), "—")
        top_product = f["products"].most_common(1)[0][0] if f["products"] else "—"
        answered = f"{c['answered']} of {c['questions']}" if c["questions"] else "—"
        lines.append(f"| [{f['bank']['name']}]({f['bank']['id']}.md) | {len(f['posts'])} | {len(f['stories'])} | "
                     f"{len(f['offers'])} | {top_type} | {top_product} | {f['avg_likes']} | {c['analysed']} | "
                     f"{answered} | {f['mentions']['count'] or '—'} |")

    lines.append(f"\n*Posts by others: posts by other users about the bank in the last {config.MENTION_REPORT_DAYS} days.*")

    all_offers = [(f["bank"]["name"], o) for f in facts for o in f["offers"]]

    lines += ["", "## All offers this period"]

    lines += [f"- **{name}:** {o['text'][:160]} — *{o['date']}*" for name, o in all_offers[:30]] or ["- None found."]

    return "\n".join(lines) + "\n"


def run(store, days=None, out_dir=None):

    days = days or config.REPORT_DAYS

    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()

    out_dir = out_dir or os.path.join(config.REPORTS_DIR, datetime.now().strftime("%Y_%m_%d"))

    os.makedirs(out_dir, exist_ok=True)

    mentions_since = (datetime.now(timezone.utc) - timedelta(days=config.MENTION_REPORT_DAYS)).isoformat()

    facts = [dict(gather(store.db, bank, since), mentions=gather_mentions(store.db, bank, mentions_since))
             for bank in config.BANKS]

    likes = sorted(f["avg_likes"] for f in facts if f["posts"])

    overview = {"median_likes": likes[len(likes) // 2] if likes else 0}

    for f in facts:
        with open(os.path.join(out_dir, f"{f['bank']['id']}.md"), "w", encoding="utf-8") as fh:
            fh.write(bank_markdown(f, days, overview))

    with open(os.path.join(out_dir, "overview.md"), "w", encoding="utf-8") as fh:
        fh.write(overview_markdown(facts, days))

    log.info("Reports for %d banks (last %d days) -> %s", len(facts), days, out_dir)

    return out_dir


def main():

    setup_logging("Analysis", "analysis")

    parser = argparse.ArgumentParser(description="Per-bank Instagram reports (facts from collected data)")

    parser.add_argument("--days", type=int, help=f"period covered (default {config.REPORT_DAYS})")

    args = parser.parse_args()

    store = Store()

    run(store, args.days)

    store.close()


if __name__ == "__main__":
    main()

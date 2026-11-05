# =========================================================
# EXTRACT INTEL — campaign, products, offer, CTA, segment per post (keyword rules)
# =========================================================
# For every post and story: campaign type, products, offers (with amounts),
# call to action, customer segments, partners, end dates, key message and a
# one-line summary — from the caption, the text read inside its images/video
# (1- read_media.py) and its story links.
#
# For every post with collected comments: what customers say (the products
# they bring up and their questions) and how the bank responds.
#
# For every post by another user about a bank (filtered for noise when
# collected): products, offers, customer segments and key message.
#
# Instant and transparent: keyword + pattern rules from
# 2- label_rules.yaml (editable). Every result records which
# words triggered it (the "evidence" column). Rebuilt in full every run,
# so keyword edits apply to all past posts too. Never changes collected data.
#
# Usage (from the repo folder):
#   python "instagram/6- analysis/3- code/3- extract_intel.py"
# =========================================================
import json
import logging
import os
import re
import sys
from collections import Counter

import yaml

# make the shared instagram/ folder importable (3- code/ → 6- analysis/ → instagram/)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import config  # noqa: E402
from pipeline.logs import setup_logging  # noqa: E402
from pipeline.store import Store, utcnow  # noqa: E402

from pipeline.mention_filter import is_about  # noqa: E402
from pipeline.textnorm import ARABIC_LETTER, normalise  # noqa: E402


log = logging.getLogger("extract_intel")

KEYWORDS_FILE = config.LABEL_RULES_FILE

METHOD = "rules v1 (2- label_rules.yaml)"


def has_arabic(text):
    return bool(re.search(r"[؀-ۿ]", text or ""))


def has_latin(text):
    return bool(re.search(r"[A-Za-z]{3,}", text or ""))


class KeywordMatcher:
    """Finds keywords in normalised text: whole words for English, substrings otherwise."""

    def __init__(self, keywords):

        self.patterns = []

        for kw in keywords:

            norm = normalise(str(kw))

            body = re.escape(norm)

            if re.fullmatch(r"[a-z0-9 '&.\-]+", norm) and re.search(r"[a-z]", norm):
                # English word(s): whole words only
                # (plural forms match too: "home loan" also finds "home loans")
                pattern = r"(?<![a-z0-9])" + body + r"(?:s|es)?(?![a-z0-9])"
            elif re.fullmatch(ARABIC_LETTER + "{1,3}", norm):
                # short Arabic word (هل, كم, فوز…): a whole word, optionally with the prefixes
                # Arabic attaches to words (و ب ل ف ك + ال) — so فوز finds بفوز and والفوز,
                # but كم doesn't match inside يعطيكم
                pattern = ("(?<!" + ARABIC_LETTER + ")(?:[وبلفك]?(?:ال)?)" + body
                           + "(?!" + ARABIC_LETTER + ")")
            elif norm[:1].isdigit():
                # starts with a number ("0%"): not in the middle of another number ("20%")
                pattern = r"(?<![0-9.,])" + body
            else:
                # longer Arabic words, symbols, emoji: anywhere (Arabic attaches و / ال / ب to words)
                pattern = body

            self.patterns.append((kw, re.compile(pattern)))

    def find(self, norm_text):
        """Keywords present in the (already normalised) text."""
        return [kw for kw, pattern in self.patterns if pattern.search(norm_text)]


def check_keywords(raw):
    """
    Automatic check of the keyword file, run every time it's loaded.
    Returns warnings for entries likely to cause wrong matches.
    """

    warnings = []

    required = ("products", "segments", "campaign_types", "cta", "offer_words",
                "not_offer_words", "validity_words", "question", "mention_types")

    for key in required:
        if not raw.get(key):
            warnings.append(f"'{key}' is missing or empty")

    for group in ("products", "segments", "campaign_types"):

        owner = {}

        for name, kws in (raw.get(group) or {}).items():

            if not kws:
                warnings.append(f"{group} › '{name}' has no keywords")
                continue

            for kw in kws:

                if not isinstance(kw, str):
                    warnings.append(f"{group} › '{name}': keyword {kw!r} was read as {type(kw).__name__}, "
                                    f"not text — put it in quotes (YAML reads off/on/yes/no as true/false)")
                    continue

                norm = normalise(kw)

                if re.fullmatch(r"[a-z]{1,2}", norm):
                    warnings.append(f"{group} › '{name}': English keyword '{kw}' is too short to be reliable")

                if norm in owner and owner[norm] != name:
                    warnings.append(f"{group}: '{kw}' is listed under both '{owner[norm]}' and '{name}'")

                owner.setdefault(norm, name)

    for key in ("cta", "offer_words", "not_offer_words", "validity_words", "question"):
        for kw in raw.get(key) or []:
            if not isinstance(kw, str):
                warnings.append(f"{key}: keyword {kw!r} was read as {type(kw).__name__}, not text — "
                                f"put it in quotes (YAML reads off/on/yes/no as true/false)")

    offer = {normalise(str(k)) for k in raw.get("offer_words") or []}

    for kw in raw.get("not_offer_words") or []:
        if normalise(str(kw)) in offer:
            warnings.append(f"'{kw}' is in both offer_words and not_offer_words")

    return warnings


def load_keywords(path=KEYWORDS_FILE):

    with open(path, encoding="utf-8") as f:
        raw = yaml.safe_load(f)

    for warning in check_keywords(raw):
        log.warning("2- label_rules.yaml: %s", warning)

    return {
        "products": {name: KeywordMatcher(kws) for name, kws in raw["products"].items()},
        "segments": {name: KeywordMatcher(kws) for name, kws in raw["segments"].items()},
        "campaign_types": {name: KeywordMatcher(kws) for name, kws in raw["campaign_types"].items()},
        "cta": KeywordMatcher(raw["cta"]),
        "offer_words": KeywordMatcher(raw["offer_words"]),
        "not_offer_words": KeywordMatcher(raw["not_offer_words"]),
        "validity_words": KeywordMatcher(raw["validity_words"]),
        "question": KeywordMatcher(raw["question"]),
        "mention_types": {name: KeywordMatcher(kws) for name, kws in raw["mention_types"].items()},
    }


def mention_type(mention, keywords):
    """What kind of post by others this is: the first type with a match (2- label_rules.yaml)."""

    text = normalise(mention.get("caption"))

    for name, matcher in keywords["mention_types"].items():
        if matcher.find(text):
            return name

    return "other"


# =========================================================
# PATTERNS
# =========================================================
NUMBER = r"\d[\d,]*(?:\.\d+)?"

AMOUNT_PATTERNS = [
    re.compile(rf"(?:aed|dhs?\.?|درهم)\s?{NUMBER}(?:\s?(?:k|million|mn|bn|billion|مليون))?"),
    re.compile(rf"{NUMBER}(?:\s?(?:k|million|mn|bn|billion|مليون))?\s?(?:aed|dhs?\b|درهم)"),
    re.compile(rf"{NUMBER}\s?%"),
    re.compile(rf"{NUMBER}(?:\s?(?:million|mn|مليون))?\s?(?:touchpoints|points|skywards miles|miles|نقطه|نقاط|ميل)"),
]

DATE_PATTERN = re.compile(
    r"\b\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2,4}\b"
    r"|\b\d{1,2}(?:st|nd|rd|th)?\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*(?:\s+\d{4})?\b"
)

URL_PATTERN = re.compile(r"\b(?:https?://)?(?:www\.)?[a-z0-9][a-z0-9\-]*\.(?:com|ae|net|org)(?:/[^\s,)]*)?", re.I)

MENTION_PATTERN = re.compile(r"@([A-Za-z0-9_.]{2,30})")

SENTENCE_SPLIT = re.compile(r"(?<=[.!؟?])\s+|\n+")


def sentences(text):
    """Caption / media text split into sentences or lines, hashtags-only lines dropped."""

    out = []

    for part in SENTENCE_SPLIT.split(text or ""):

        part = " ".join(part.split())

        if len(part) >= 3 and not re.fullmatch(r"(?:[#@][\w.]+\s*)+", part):
            out.append(part)

    return out


def unique(items):
    seen, out = set(), []
    for i in items:
        key = normalise(i)
        if i and key not in seen:
            seen.add(key)
            out.append(i)
    return out


# =========================================================
# INTEL FOR ONE POST / STORY
# =========================================================
def extract(post, media_text, keywords, bank_name, handle):
    """Everything the rules can tell about one post. Pure function (easy to test)."""

    extras = json.loads(post["extras"]) if post.get("extras") else {}

    caption = post.get("caption") or ""

    story_links = (extras.get("links") or []) + (extras.get("cta_links") or [])

    full_text = "\n".join(t for t in (caption, media_text, " ".join(story_links)) if t)

    norm = normalise(full_text)

    evidence = {}

    # ---- products / segments / campaign types ----
    def matches(group):
        found = {}
        for name, matcher in keywords[group].items():
            hits = matcher.find(norm)
            if hits:
                found[name] = hits
        return found

    products = matches("products")

    segments = matches("segments")

    types = matches("campaign_types")

    # "card (general)" only if no specific card product was found
    if "card (general)" in products and ({"credit card", "debit card"} & set(products)):
        products.pop("card (general)")

    evidence.update({"products": products, "segments": segments, "campaign_types": types})

    # ---- amounts and offers ----
    amounts = unique(m.group(0).strip() for p in AMOUNT_PATTERNS for m in p.finditer(norm))

    def is_offer(text):
        # an offer needs a number AND an offer word, and none of the "not this" words
        # (profit results, IPO / share listings… have numbers but aren't offers)
        # "profit rate" is the Islamic-banking word for an interest rate, not a profit result
        n = re.sub(r"profit rate|معدل الربح", "rate", normalise(text))
        return (any(p.search(n) for p in AMOUNT_PATTERNS)
                and keywords["offer_words"].find(n) and not keywords["not_offer_words"].find(n))

    offers = [s[:200] for s in sentences(caption) if is_offer(s)]

    # text read from images comes in short lines ("15%" / "Off" / "on food"),
    # so a line that isn't an offer on its own is also read together with the next one
    lines = sentences(media_text)

    for i, line in enumerate(lines):
        if is_offer(line):
            offers.append(line[:200])
        elif i + 1 < len(lines) and not is_offer(lines[i + 1]) and is_offer(f"{line} {lines[i + 1]}"):
            offers.append(f"{line} {lines[i + 1]}"[:200])

    offers = unique(offers)[:5]

    # most keyword matches wins; ties go to the type listed first in the YAML
    order = list(keywords["campaign_types"])

    ranked = sorted(types, key=lambda t: (-len(types[t]), order.index(t)))

    # a post with a real offer (numbers + offer words) is a promotion first, whatever else it mentions;
    # with no campaign words at all, a post about a product (apply for a card, a home loan…) is a product promotion
    if offers:
        ranked = ["promotion / offer"] + [t for t in ranked if t != "promotion / offer"]
    elif not ranked and products:
        ranked = ["product promotion"]

    # ---- call to action ----
    cta = []

    for s in sentences(caption) + sentences(media_text):
        if keywords["cta"].find(normalise(s)):
            cta.append(s[:160])

    cta = unique(cta)[:3]

    links = unique(story_links + [m.group(0) for m in URL_PATTERN.finditer(caption + "\n" + (media_text or ""))])

    # ---- partners: @mentions and collaborators, not the bank itself ----
    partners = unique(
        [m for m in MENTION_PATTERN.findall(full_text) if m.lower() != handle.lower()]
        + (extras.get("mentions") or [])
        + [c for c in (extras.get("collaborators") or []) if c.lower() != handle.lower()]
    )

    # ---- end dates near "valid until" ----
    valid_until = []

    for s in sentences(caption) + sentences(media_text):
        ns = normalise(s)
        if keywords["validity_words"].find(ns):
            valid_until += [m.group(0) for m in DATE_PATTERN.finditer(ns)]

    valid_until = unique(valid_until)

    # ---- language, key message, summary ----
    language = "+".join(l for l, ok in (("en", has_latin(full_text)), ("ar", has_arabic(full_text))) if ok) or None

    caption_sentences = sentences(caption) or sentences(media_text)

    key_message = caption_sentences[0][:220] if caption_sentences else None

    campaign_type = ranked[0] if ranked else "other"

    summary_parts = [f"{bank_name} — {campaign_type}"]

    if products:
        summary_parts.append(", ".join(products))

    if offers:
        summary_parts.append("offer: " + offers[0][:120])
    elif amounts:
        summary_parts.append("amounts: " + ", ".join(amounts[:3]))

    if segments:
        summary_parts.append("for " + ", ".join(segments))

    if cta:
        summary_parts.append("CTA: " + cta[0][:80])

    return {
        "shortcode": post["shortcode"],
        "bank_id": post["bank_id"],
        "kind": post.get("kind"),
        "campaign_type": campaign_type,
        "campaign_types": ranked,
        "products": list(products),
        "offers": offers,
        "amounts": amounts,
        "cta": cta,
        "links": links,
        "segments": list(segments),
        "partners": partners,
        "valid_until": valid_until,
        "language": language,
        "key_message": key_message,
        "summary": " · ".join(summary_parts),
        "evidence": evidence,
        "used_media_text": int(bool(media_text)),
    }


# =========================================================
# COMMENTS FOR ONE POST
# =========================================================
def classify_comment(text, keywords):
    """Labels for one comment: question / tags_only."""

    if re.fullmatch(r"(?:@[\w.]+\s*)+", (text or "").strip()):
        return {"tags_only"}

    return {"question"} if keywords["question"].find(normalise(text)) else set()


def comment_insight(shortcode, bank_id, comments, keywords):
    """What customers say on one post, and how the bank responds. Pure function."""

    customer = [c for c in comments if not c["is_bank"]]

    bank = [c for c in comments if c["is_bank"]]

    replied_to = {c["parent_id"] for c in bank if c["parent_id"]}

    labels = {c["comment_id"]: classify_comment(c["text"], keywords) for c in customer}

    questions = [c for c in customer if "question" in labels[c["comment_id"]]]

    # the products customers bring up, e.g. "card", "app", "home finance"
    topics = [name for c in customer for name, matcher in keywords["products"].items()
              if matcher.find(normalise(c["text"]))]

    return {
        "shortcode": shortcode,
        "bank_id": bank_id,
        "comments_analysed": len(customer),
        "questions": len(questions),
        "tags_only": sum(1 for c in customer if "tags_only" in labels[c["comment_id"]]),
        "topics": dict(Counter(topics)),
        "bank_replies": len(bank),
        "questions_answered": sum(1 for c in questions if c["comment_id"] in replied_to),
        "examples": [(c["text"] or "")[:200] for c in questions[:3]],
    }


# =========================================================
# REFERENCE EXAMPLES — measure the rules against hand-checked answers
# =========================================================
EXAMPLES_FILE = config.EXAMPLES_FILE


def check_examples(keywords, path=EXAMPLES_FILE):
    """Returns (correct, total, failures) for the hand-checked examples."""

    with open(path, encoding="utf-8") as f:
        examples = yaml.safe_load(f)

    failures, total = [], 0

    for ex in examples.get("posts") or []:

        total += 1

        post = {"shortcode": "EX", "bank_id": "example", "kind": ex.get("kind", "carousel"),
                "caption": ex.get("caption", ""), "extras": None}

        got = extract(post, ex.get("media_text", ""), keywords, "Bank", "bank")

        exp, wrong = ex["expect"], []

        if "campaign_type" in exp and got["campaign_type"] != exp["campaign_type"]:
            wrong.append(f"campaign_type {got['campaign_type']!r} ≠ {exp['campaign_type']!r}")

        for key in ("campaign_types", "products", "segments", "valid_until"):
            missing = set(exp.get(key) or []) - set(got[key])
            if missing:
                wrong.append(f"{key} missing {sorted(missing)}")

        for key in ("campaign_types", "products", "segments"):
            unwanted = set(exp.get(f"{key}_not") or []) & set(got[key])
            if unwanted:
                wrong.append(f"{key} wrongly include {sorted(unwanted)}")

        missing = {normalise(a) for a in exp.get("amounts") or []} - {normalise(a) for a in got["amounts"]}
        if missing:
            wrong.append(f"amounts missing {sorted(missing)}")

        for key, field in (("has_offer", "offers"), ("has_cta", "cta")):
            if key in exp and bool(got[field]) != exp[key]:
                wrong.append(f"{key} should be {exp[key]}")

        if wrong:
            failures.append(f"{ex['name']}: " + "; ".join(wrong))

    for ex in examples.get("mentions") or []:

        total += 1

        # the collector's noise rules (1- collection_rules.yaml), checked on real cases
        if is_about(ex, config.BANKS_BY_ID[ex["bank"]]) != ex["about_bank"]:
            failures.append(f"post by others {ex['caption'][:40]!r} ({ex['bank']}): should be "
                            f"{'about' if ex['about_bank'] else 'NOT about'} the bank")

    for ex in examples.get("comments") or []:

        total += 1

        got = classify_comment(ex["text"], keywords)

        if got != set(ex["expect"]):
            failures.append(f"comment {ex['text'][:40]!r}: got {sorted(got)}, expected {sorted(ex['expect'])}")

    return total - len(failures), total, failures


# =========================================================
# REPOSTS — the same creative posted again (9- docs/5- DEDUPLICATION.md)
# =========================================================
REPOST_MIN_CAPTION = 20          # captions shorter than this are too generic to compare

REPOST_MAX_DIFFERENCE = 6        # picture fingerprints differing in at most 6 of 64 bits = same picture


EXAMPLES_FAILED = 3              # exit code: the rules no longer give a hand-checked answer

def repost_links(posts, picture_hashes, picture_texts=None):
    """
    {shortcode: the earlier post it repeats}. A post is a repost when the SAME bank posted the
    SAME caption with the SAME picture before. Same caption alone isn't enough: a weekly
    greeting reuses its caption with a new picture each time, and those are separate posts.
    With no caption to compare (stories), the text read in the picture takes its place.
    Reposts are kept (each has its own likes and comments) — they're only linked, so reports
    count the campaign once.
    """

    links, originals = {}, {}

    for post in sorted(posts, key=lambda p: p["posted_at_utc"] or ""):

        caption = " ".join(normalise(post["caption"] or "").split())

        if len(caption) < REPOST_MIN_CAPTION:
            caption = " ".join(normalise((picture_texts or {}).get(post["shortcode"]) or "").split())

        fingerprint = picture_hashes.get(post["shortcode"])

        if len(caption) < REPOST_MIN_CAPTION or not fingerprint:
            continue

        same_caption = originals.setdefault((post["bank_id"], caption), [])

        earlier = next((shortcode for shortcode, other in same_caption
                        if bin(int(fingerprint, 16) ^ int(other, 16)).count("1") <= REPOST_MAX_DIFFERENCE), None)

        if earlier:
            links[post["shortcode"]] = earlier
        else:
            same_caption.append((post["shortcode"], fingerprint))

    return links


# =========================================================
# RUN (rebuilds everything — takes seconds)
# =========================================================
def run(store, keywords=None):

    keywords = keywords or load_keywords()

    now = utcnow()

    names = {b["id"]: (b["name"], b["instagram"]["handle"]) for b in config.BANKS}

    media_text = store.words_in_media()   # text inside each post's images/videos + what is said in its videos

    posts = [dict(r) for r in store.db.execute("SELECT * FROM posts")]

    reposts = repost_links(posts, dict(store.db.execute(
        "SELECT shortcode, picture_hash FROM media WHERE position = 0 AND picture_hash != ''")), dict(store.db.execute(
        "SELECT shortcode, text FROM media_text WHERE position = 0")))

    store.db.execute("DELETE FROM intel")

    for post in posts:

        name, handle = names.get(post["bank_id"], (post["bank_id"], post["bank_id"]))

        i = extract(post, media_text.get(post["shortcode"], ""), keywords, name, handle)

        store.db.execute(
            """INSERT INTO intel (shortcode, bank_id, kind, campaign_type, campaign_types, products,
                   offers, amounts, cta, links, segments, partners, valid_until, language,
                   key_message, summary, evidence, used_media_text, repost_of, method, processed_at_utc)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (i["shortcode"], i["bank_id"], i["kind"], i["campaign_type"],
             *(json.dumps(i[k], ensure_ascii=False) for k in
               ("campaign_types", "products", "offers", "amounts", "cta", "links", "segments",
                "partners", "valid_until")),
             i["language"], i["key_message"], i["summary"],
             json.dumps(i["evidence"], ensure_ascii=False), i["used_media_text"],
             reposts.get(post["shortcode"]), METHOD, now),
        )

    # ---- comments ----
    store.db.execute("DELETE FROM comment_insights")

    by_post = {}

    for c in store.db.execute("SELECT * FROM comments"):
        by_post.setdefault((c["shortcode"], c["bank_id"]), []).append(dict(c))

    for (shortcode, bank_id), comments in by_post.items():

        ci = comment_insight(shortcode, bank_id, comments, keywords)

        store.db.execute(
            """INSERT INTO comment_insights (shortcode, bank_id, comments_analysed, questions, tags_only,
                   topics, bank_replies, questions_answered, examples, method, processed_at_utc)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (ci["shortcode"], ci["bank_id"], ci["comments_analysed"], ci["questions"], ci["tags_only"],
             json.dumps(ci["topics"], ensure_ascii=False), ci["bank_replies"], ci["questions_answered"],
             json.dumps(ci["examples"], ensure_ascii=False), METHOD, now),
        )

    # ---- posts by others (already filtered for noise when collected) ----
    store.db.execute("DELETE FROM mention_insights")

    mentions = [dict(r) for r in store.db.execute("SELECT * FROM mentions WHERE relevance_checked_at_utc IS NOT NULL")]

    for m in mentions:

        # campaign types describe a bank's own marketing, so they aren't used for other people's posts
        i = extract(dict(m, extras=None), "", keywords, *names.get(m["bank_id"], (m["bank_id"], m["bank_id"])))

        store.db.execute(
            """INSERT INTO mention_insights (shortcode, bank_id, products, offers, segments, key_message,
                   post_type, method, processed_at_utc)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (m["shortcode"], m["bank_id"],
             *(json.dumps(i[k], ensure_ascii=False) for k in ("products", "offers", "segments")),
             i["key_message"], mention_type(m, keywords), METHOD, now),
        )

    store.db.commit()

    log.info("Intel extracted for %d posts/stories (%d with text read from media, %d reposts linked); "
             "comment insights for %d posts; %d posts by others.",
             len(posts), sum(1 for p in posts if media_text.get(p["shortcode"])), len(reposts), len(by_post),
             len(mentions))

    # ---- built-in quality checks ----
    correct, total, failures = check_examples(keywords)

    log.info("Reference examples: %d/%d correct (6- analysis/4- check_examples.yaml)", correct, total)

    for failure in failures:
        log.warning("   ✖ %s", failure)

    other = store.db.execute("SELECT COUNT(*) FROM intel WHERE campaign_type = 'other'").fetchone()[0]

    log.info("Coverage: %d%% of posts/stories matched a campaign type (the rest are 'other' — "
             "add keywords to 2- label_rules.yaml to cover them).",
             round(100 * (len(posts) - other) / len(posts)) if posts else 0)

    return EXAMPLES_FAILED if failures else 0


def main():

    setup_logging("Analysis", "analysis")

    store = Store()

    code = run(store)

    store.close()

    sys.exit(code)


if __name__ == "__main__":
    main()

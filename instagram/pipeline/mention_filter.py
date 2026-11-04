# =========================================================
# MENTION FILTER — is a post by another user really about a bank?
# =========================================================
# Used by the browser while collecting, so only relevant posts are saved.
# Instagram search is noisy: "Adib" is also a first name, ADCB is also a metro
# station, and banks' own country accounts look like other people.
#
# A post counts for a bank if it isn't rejected (job adverts, a place, another
# country…) and it:
#   1. @mentions the bank in its text, or
#   2. names the bank in its text ("words"), or
#   3. uses a name that's also a first name or common word ("common_words",
#      e.g. "Adib") together with a banking or UAE word, or with a tag of the bank, or
#   4. writes a name in capitals that only then means the bank ("capital_words",
#      e.g. "FAB") together with a banking word, or with a tag of the bank, or
#   5. names the bank only in hashtags, together with a banking word, or
#   6. tags the bank in the picture (photo tag, co-author, Tagged tab), together with
#      a banking word: on its own a tag is often a sponsor's logo on a football result.
# Posts by the bank's own accounts never count.
#
# Comments on those posts: see keep_reason().
# All the words are in 1- collection_rules.yaml (sections 1 to 3).
# =========================================================
import re
import unicodedata

import config
from pipeline.textnorm import normalise


def contains(text, words):
    """True if any of the words is in the (normalised) text. English words must be whole words."""

    return any(re.search(rf"(?<![a-z0-9]){re.escape(normalise(w))}(?:s|es)?(?![a-z0-9])", text) for w in words)


def whole_word(text, words):
    """Like contains(), in every alphabet: the Arabic "مصر" (Egypt) doesn't match "مصرف" (bank)."""

    return any(re.search(rf"(?<!\w){re.escape(normalise(w))}(?!\w)", text) for w in words)


def in_capitals(text, words):
    """True if a word appears exactly as written ("FAB", not "fab"). Fancy letters (𝐅𝐀𝐁) count."""

    plain = unicodedata.normalize("NFKC", text or "")

    return any(re.search(rf"(?<![A-Za-z0-9]){re.escape(w)}(?![A-Za-z0-9])", plain) for w in words)


def own_accounts(bank):

    ig = bank["instagram"]

    return {a.lower() for a in [ig["handle"]] + (ig.get("own_accounts") or [])}


def rejected(caption, bank):
    """Why a post is out of scope for this bank (a kind from the rules), or None. Caption: normalised."""

    for kind, words in config.MENTION_REJECT.items():
        if contains(caption, words):
            return kind

    if whole_word(caption, config.OTHER_COUNTRY):

        rules = bank["instagram"].get("mentions") or {}

        names = (rules.get("words") or []) + (rules.get("common_words") or [])

        rest = caption

        # the bank's own name doesn't count as a UAE word ("Emirates NBD", "Abu Dhabi Islamic Bank")
        for name in sorted(names, key=len, reverse=True):
            rest = rest.replace(normalise(name), " ")

        if not contains(rest, config.MENTION_CONTEXT["uae"]):
            return "another country"

    return None


def match(post, bank):
    """How a post is about the bank: "name" or "tag", or None when it isn't."""

    ig = bank["instagram"]

    rules = ig.get("mentions") or {}

    caption = normalise(post.get("caption"))

    if (post.get("author") or "").lower() in own_accounts(bank) or rejected(caption, bank):
        return None

    text = re.sub(r"[#@][\w.]+", " ", caption)

    hashtags = " ".join(re.findall(r"#(\w+)", caption)).replace("_", " ")

    words, common = rules.get("words") or [], rules.get("common_words") or []

    everything = f"{text} {hashtags}"

    banking = contains(everything, config.MENTION_CONTEXT["banking"])

    uae = contains(everything, config.MENTION_CONTEXT["uae"])

    capitals = in_capitals(re.sub(r"[#@][\w.]+", " ", post.get("caption") or ""), rules.get("capital_words") or [])

    tagged = ig["handle"].lower() in (post.get("tagged_accounts") or [])

    if (contains(text, words)
            or (contains(text, common) and (banking or uae or tagged))
            or (capitals and (banking or tagged))
            or (contains(hashtags, words + common) and banking)):
        return "name"

    return "tag" if contains(caption, ["@" + ig["handle"]]) or (tagged and banking) else None


def is_about(post, bank):
    """post: dict with author, caption and tagged_accounts (list of usernames)."""

    return match(post, bank) is not None


def why_rejected(post):
    """The rule that rejected a post, for the collection log ("no bank named" if no rule did)."""

    caption = normalise(post.get("caption"))

    return next((r for r in (rejected(caption, b) for b in config.BANKS) if r), "no bank named")


# =========================================================
# COMMENTS on other users' posts
# =========================================================
def is_real_comment(text):
    """At least 2 words or a question, and not an advert or empty praise (section 3 of the rules)."""

    words = normalise(re.sub(r"@[\w.]+", " ", text or ""))

    if contains(words, config.COMMENT_NOISE["spam"]):
        return False

    letters = " ".join(re.findall(r"[^\W\d_]+", words))

    if letters in {normalise(w) for w in config.COMMENT_NOISE["praise"]}:
        return False

    return len(letters.split()) >= 2 or (bool(letters) and bool(re.search("[?؟]", words)))


def names_bank(text, bank):
    """True if a comment tags the bank or uses one of its names."""

    plain = normalise(text)

    rules = bank["instagram"].get("mentions") or {}

    return (contains(plain, ["@" + a for a in own_accounts(bank)])
            or contains(plain, (rules.get("words") or []) + (rules.get("common_words") or []))
            or in_capitals(text, rules.get("capital_words") or []))


def keep_reason(comment, bank, only_this_bank, kept_parents):
    """
    Why a comment on another user's post is kept for this bank, or None. Every row records it.
    The bank's own replies always count; a comment that tags or names the bank counts; so does a
    real reply in a kept thread, and a real comment on a post about this bank and no other.
    Adverts never count.
    """

    if comment.get("is_bank"):
        return "bank's own"

    text = comment.get("text") or ""

    if contains(normalise(text), config.COMMENT_NOISE["spam"]):
        return None

    if names_bank(text, bank):
        return "names the bank"

    if not is_real_comment(text):
        return None

    if comment.get("parent_id") in kept_parents:
        return "reply in a kept thread"

    return "on a post about this bank" if only_this_bank else None


def banks_named(text):
    """Ids of every bank a comment tags or names (a comment on one bank's post can be about another)."""

    return [b["id"] for b in config.BANKS if names_bank(text, b)]

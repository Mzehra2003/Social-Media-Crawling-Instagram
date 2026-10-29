# =========================================================
# MENTION FILTER — is a post by another user really about a bank?
# =========================================================
# Used by the browser while collecting, so only relevant posts are saved.
# Instagram search is noisy: "Adib" is also a first name, #adcb ends up on
# metro-station photos, and banks' own country accounts look like other people.
#
# A post counts for a bank if it:
#   1. tags the bank (photo tag, co-author, Tagged tab) or @mentions it, or
#   2. names the bank in its text ("words"), or
#   3. uses a name that's also a first name or common word ("common_words",
#      e.g. "Adib") together with a banking or UAE word, or
#   4. names the bank only in hashtags, together with a banking word.
# Posts by the bank's own accounts never count.
#
# All the words are in rules.yaml (sections 1 and 2).
# =========================================================
import re

import config
from pipeline.textnorm import normalise


def contains(text, words):
    """True if any of the words is in the (normalised) text. English words must be whole words."""

    return any(re.search(rf"(?<![a-z0-9]){re.escape(normalise(w))}(?:s|es)?(?![a-z0-9])", text) for w in words)


def is_about(post, bank):
    """post: dict with author, caption and tagged_accounts (list of usernames)."""

    ig = bank["instagram"]

    rules = ig.get("mentions") or {}

    own = {a.lower() for a in [ig["handle"]] + (ig.get("own_accounts") or [])}

    if (post.get("author") or "").lower() in own:
        return False

    caption = normalise(post.get("caption"))

    if ig["handle"].lower() in (post.get("tagged_accounts") or []) or contains(caption, ["@" + ig["handle"]]):
        return True

    text = re.sub(r"[#@][\w.]+", " ", caption)

    hashtags = " ".join(re.findall(r"#(\w+)", caption)).replace("_", " ")

    words, common = rules.get("words") or [], rules.get("common_words") or []

    everything = f"{text} {hashtags}"

    banking = contains(everything, config.MENTION_CONTEXT["banking"])

    uae = contains(everything, config.MENTION_CONTEXT["uae"])

    return (contains(text, words)
            or (contains(text, common) and (banking or uae))
            or (contains(hashtags, words + common) and banking))

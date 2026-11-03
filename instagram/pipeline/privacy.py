# =========================================================
# PRIVACY — masks personal numbers in text
# =========================================================
# IBANs, Emirates IDs, phone, card and account numbers become
# "[masked phone]" and so on. Applied to:
#   - the text tables (text_en, text_ar), including what Haiku returns
#   - everything sent to Haiku, and the LLM call log
#   - the Excel file and the reports
# The collected data (posts, comments, mentions, media_text) keeps the
# original, so masking can be changed and re-applied.
# =========================================================
import re

ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")   # same length, so positions match

URL = re.compile(r"https?://\S+")

PATTERNS = (   # checked in this order; the first match wins
    ("iban", re.compile(r"\bAE\d{2}(?:[\s-]?\d){19}\b", re.I)),
    ("emirates_id", re.compile(r"\b784[\s-]?\d{4}[\s-]?\d{7}[\s-]?\d\b")),
    ("phone", re.compile(r"(?<![\d+])(?:\+971|00971|0)[\s-]?(?:5\d|[2-79])(?:[\s-]?\d){7}(?!\d)")),
    ("card", re.compile(r"(?<!\d)\d(?:[\s-]?\d){12,18}(?!\d)")),
    ("account", re.compile(r"(?<!\d)\d{10,}(?!\d)")),
)


def _luhn(digits):
    """The checksum every real card number passes."""

    total = 0

    for i, d in enumerate(int(c) for c in reversed(digits)):
        total += d if i % 2 == 0 else (d * 2 - 9 if d > 4 else d * 2)

    return total % 10 == 0


def mask(text):
    """Returns (masked text, number of items masked). Links are left as they are."""

    if not text:
        return text, 0

    plain = text.translate(ARABIC_DIGITS)

    skip = [m.span() for m in URL.finditer(plain)]

    spans = []

    for kind, pattern in PATTERNS:

        for m in pattern.finditer(plain):

            s, e = m.span()

            if any(s < b and e > a for a, b in skip + [sp[:2] for sp in spans]):
                continue

            if kind == "card" and not _luhn(re.sub(r"\D", "", m.group())):
                continue   # not a valid card number; a long digit run is still caught as an account number

            spans.append((s, e, kind))

    for s, e, kind in sorted(spans, reverse=True):
        text = text[:s] + f"[masked {kind}]" + text[e:]

    return text, len(spans)


def masked(text):
    """Just the masked text."""
    return mask(text)[0]

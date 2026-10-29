# =========================================================
# TEXT — one normalisation for all matching (noise rules and labels)
# =========================================================
# So one spelling of a keyword covers its variants: fancy Unicode letters,
# invisible characters, Arabic spelling variants and Arabic digits.
# =========================================================
import re
import unicodedata

ARABIC_DIACRITICS = re.compile(r"[ؐ-ًؚ-ٰٟۖ-ۭـ]")

ARABIC_LETTER = "[\\u0621-\\u063A\\u0641-\\u064A]"   # Arabic letters only (not ؟ ، ٪ or digits)

INVISIBLE = re.compile("[\u200b-\u200f\u2060\ufeff]")   # zero-width spaces, joiners

ARABIC_INDIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٫٬", "0123456789.,")


def normalise(text):
    """Plain letters, lower-case, smooth Arabic spelling variants, Arabic digits → 0-9, one space."""

    text = INVISIBLE.sub("", unicodedata.normalize("NFKC", text or ""))   # 𝐀𝐃𝐈𝐁 → ADIB

    text = text.translate(ARABIC_INDIC_DIGITS).replace("٪", "%")

    text = ARABIC_DIACRITICS.sub("", text)

    text = re.sub("[أإآ]", "ا", text).replace("ة", "ه").replace("ى", "ي")

    return " ".join(text.lower().split())

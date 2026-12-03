"""Text normalisation for memory matching (Arabic, English and mixed).

Arabic: NFKC, Arabic-Indic digits to ASCII, diacritics and tatweel removed, alef/ya/ta
marbuta variants unified, common proclitics (ال، و، ب، ل، ف، ك) stripped from terms.
English: case-folded, a tiny suffix stemmer (plural ``s``/``es``, ``ing``, ``ed``).
Stop-words in both languages are ignored for matching but never removed from content.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata

_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_DIACRITICS = re.compile("[\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06ed\u0640]")
_TOKEN = re.compile(r"[\w./+#-]+")
_AR_PREFIXES = ("وال", "بال", "فال", "كال", "لل", "ال", "و", "ف", "ب", "ل", "ك")
_AR_LETTER = re.compile("[\u0621-\u064a]")

STOP = frozenset(
    """a an the and or but if of to in on at by for with from as is are was were be been being
    it its this that these those i me my we our you your he she they them their what which who
    whom how why when where do does did done have has had not no yes so than then there here
    please can could would should will shall may might must also just about into over under
    remember note know want like use using any some all more most very too again now
    من الى على في عن مع ان او و ثم هذا هذه ذلك تلك هو هي هم انا نحن انت انتم ما ماذا لماذا كيف
    متى اين هل لا نعم كان كانت يكون قد لقد ايضا كل بعض الذي التي الذين اذا لكن بل حتى عند
    تذكر اريد ارجو من فضلك لو""".split()  # noqa: SIM905
)


def normalise(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).translate(_AR_DIGITS)
    text = _DIACRITICS.sub("", text)
    text = re.sub("[إأآٱ]", "ا", text)
    text = text.replace("ى", "ي").replace("ة", "ه").replace("ؤ", "و").replace("ئ", "ي")
    return text.casefold()


def _stem(token: str) -> str:
    if _AR_LETTER.match(token):
        for p in _AR_PREFIXES:
            if token.startswith(p) and len(token) - len(p) >= 3:
                token = token[len(p) :]
                break
        for s in ("ات", "ون", "ين", "ها"):
            if token.endswith(s) and len(token) - len(s) >= 3:
                return token[: -len(s)]
        return token
    if "/" in token or "." in token.strip("."):
        return token.strip(".")  # paths, file names, versions: keep exact
    for s, keep in (("ies", "y"), ("ing", ""), ("ed", ""), ("es", ""), ("s", "")):
        if token.endswith(s) and len(token) - len(s) >= 3 and not token.endswith("ss"):
            return token[: -len(s)] + keep
    return token


def terms(text: str) -> list[str]:
    """Distinct matching terms in first-seen order."""
    out: list[str] = []
    seen: set[str] = set()
    for raw in _TOKEN.findall(normalise(text)):
        tok = raw.strip("-./+#")
        if len(tok) < 2 or tok in STOP:
            continue
        stem = _stem(tok)
        if stem in STOP or stem in seen:
            continue
        seen.add(stem)
        out.append(stem)
    return out


def term_string(text: str) -> str:
    """Space-delimited form stored in ``memory.terms`` (leading/trailing space for LIKE)."""
    ts = terms(text)
    return f" {' '.join(ts)} " if ts else ""


def canonical(text: str) -> str:
    """Case-, diacritic-, punctuation- and whitespace-insensitive form used for digests."""
    return re.sub(
        r"\s+", " ", re.sub(r"[^\w\s./+#-]|(?<!\w)[./-]|[./-](?!\w)", " ", normalise(text))
    ).strip()


def digest(text: str) -> str:
    return hashlib.sha256(canonical(text).encode()).hexdigest()


def jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def language(text: str) -> str:
    ar = len(_AR_LETTER.findall(normalise(text)))
    en = len(re.findall(r"[a-z]", normalise(text)))
    if not ar and not en:
        return "unknown"
    share = ar / (ar + en)
    return "ar" if share >= 0.8 else "en" if share <= 0.2 else "mixed"

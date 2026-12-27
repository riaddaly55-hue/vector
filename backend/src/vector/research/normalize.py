"""Text normalisation for analysis (Day 12.6), with a character map back to the original.

The extracted text is never changed: it stays the document of record, and every evidence
excerpt is an exact substring of it. Analysis (sentence boundaries, relevance, term matching)
runs on a *normalised* copy, and ``origin[i]`` gives the original offset of normalised
character ``i``, so any normalised span maps back to an exact original span.

Repairs (each one counted in ``repairs``):

* ``joined_lines``: a line break inside a paragraph becomes a space;
* ``dehyphenated``: ``capa-`` + line break + ``city`` becomes ``capacity`` (lower-case on both
  sides; compounds such as ``lithium-ion`` keep their hyphen when the second part is a known
  compound element);
* ``formula_joins``: subscripts split onto their own lines (``Mn`` / ``3`` / ``O`` / ``4``) are
  joined without a space (``Mn3O4``); no symbol is removed or replaced;
* ``split_words_joined``: letter-spaced words from PDF kerning (``phospha te`` →
  ``phosphate``) are joined only when the joined word occurs unsplit elsewhere in the same
  document and one part is not a common word and is rarer than the joined word;
* ``paragraph_breaks``: a heading, or a blank line after text that ends a sentence, starts a
  new paragraph; ``blank_lines_joined``: a blank line inside a sentence (common in PDF
  extraction) is treated as a line break;
* ``spaces_collapsed``: runs of spaces and tabs become one space.

* ``running_lines_skipped``: a line repeated at least three times (a running header or footer,
  such as the paper title on every page) is left out of the analysis text, so a sentence that
  continues across a page break stays one sentence;
* ``caption_breaks``: a line that starts a figure or table caption (``Figure 3:``) starts a new
  paragraph, so body text and captions do not run into one sentence.

Headings (numbered such as ``2.1 Results``, well-known section names, short upper-case lines)
are recorded with their offsets; small-capital headings extracted letter-split
(``R EFERENCES``, ``1 I NTRODUCTION``) are recognised and recorded joined. Text after a
References/Bibliography heading is marked so evidence is not taken from a reference list.
"""

from __future__ import annotations

import bisect
import re
from collections import Counter
from dataclasses import dataclass, field

from vector.memory.text import STOP

_HEADING_NAMES = {
    "abstract", "introduction", "background", "methods", "method", "methodology",
    "materials and methods", "experimental", "experimental section", "experimental details",
    "results", "results and discussion", "discussion", "conclusion", "conclusions", "summary",
    "references", "bibliography", "acknowledgements", "acknowledgments",
    "supplementary information", "supporting information", "appendix",
}  # fmt: skip
REFERENCE_HEADINGS = {"references", "bibliography", "works cited", "literature cited"}
_NUMBERED = re.compile(r"^(?:\d{1,2}(?:\.\d{1,2})*\.?|[IVX]{1,4}\.)\s+[A-Z][^.!?]{1,80}$")
# second parts that usually belong to a hyphenated compound (keep the hyphen)
COMPOUND = frozenset(
    [
        "ion",
        "ions",
        "based",
        "like",
        "free",
        "rich",
        "doped",
        "type",
        "scale",
        "state",
        "dependent",
        "induced",
        "coated",
        "layer",
        "level",
        "rate",
        "term",
        "time",
        "ray",
        "dimensional",
        "situ",
        "vivo",
        "vitro",
    ]
)
COMMON = STOP | frozenset(
    [
        "long",
        "way",
        "ways",
        "the",
        "and",
        "for",
        "are",
        "was",
        "were",
        "has",
        "had",
        "all",
        "can",
        "may",
        "one",
        "two",
        "new",
        "use",
        "used",
        "also",
        "each",
        "such",
        "than",
        "then",
        "them",
        "they",
        "this",
        "that",
        "with",
        "from",
        "into",
        "over",
        "only",
        "more",
        "most",
        "some",
    ]
)


@dataclass
class Normalized:
    original: str
    text: str
    origin: list[int]  # len(text) + 1 entries; the last is len(original)
    headings: list[tuple[int, str]] = field(default_factory=list)  # (normalised offset, title)
    references_start: int | None = None
    repairs: dict[str, int] = field(default_factory=dict)

    def to_original(self, start: int, end: int) -> tuple[int, int]:
        """Exact original span for the normalised span [start, end)."""
        if end <= start:
            o = self.origin[start]
            return o, o
        return self.origin[start], self.origin[end - 1] + 1

    def heading_before(self, pos: int) -> str | None:
        found = None
        for off, title in self.headings:
            if off <= pos:
                found = title
        return found

    def summary(self) -> dict[str, object]:
        return {
            "method": "vector.research.normalize (original text kept; exact offset map)",
            "repairs": dict(self.repairs),
            "headings": [t for _, t in self.headings][:60],
            "references_section": self.references_start is not None,
            "chars_original": len(self.original),
            "chars_normalised": len(self.text),
        }


_TERMINAL = re.compile(r"[.!?:][\"”')\]]?$")
_CAPTION = re.compile(r"(?i)(?:fig\.?|figure|table|scheme)\s*[0-9IVX]+\s*[:.|]")
# small capitals extracted as a capital, a space and the rest in capitals: "R EFERENCES"
_SMALLCAPS = re.compile(r"\b([A-Z]) (?=[A-Z]{2,}\b)")


def smallcaps(s: str) -> str:
    """``R EFERENCES`` -> ``REFERENCES``; ``1 I NTRODUCTION`` -> ``1 INTRODUCTION``."""
    return _SMALLCAPS.sub(r"\1", s)


def _running_lines(lines: list[str]) -> set[str]:
    """Lines repeated on several pages: running headers and footers (not headings or formulas)."""
    seen = Counter(x.strip() for x in lines if len(x.strip()) >= 12)
    return {
        line
        for line, n in seen.items()
        if n >= 3 and len(re.findall(r"[A-Za-z]{2,}", line)) >= 2 and not _is_heading(line)
    }


def _is_heading(line: str) -> bool:
    s = line.strip()
    if not s or len(s) > 90:
        return False
    s = smallcaps(s)
    if not s[0].isalnum() or re.search(r"[=+(){};∆∑]", s):
        return False  # formula lines ("= SOFT MAX (", "Q; K; V = XW") are not headings
    bare = re.sub(r"^(?:\d{1,2}(?:\.\d{1,2})*\.?|[IVX]{1,4}\.)\s+", "", s).rstrip(":. ").lower()
    if bare in _HEADING_NAMES:
        # "results." alone on a line is the end of a wrapped sentence, not a heading
        return not (s[0].islower() and s.endswith("."))
    if _NUMBERED.match(s) and len(s.split()) <= 10:
        return True
    letters = [c for c in s if c.isalpha()]
    return (
        len(letters) >= 4
        and all(c.isupper() for c in letters)
        and len(s.split()) <= 8
        and not s.endswith((".", ","))
    )


def _is_formula_piece(s: str) -> bool:
    return bool(s) and len(s) <= 3 and bool(re.fullmatch(r"[0-9+\-−]+", s))


class _Builder:
    def __init__(self, original: str) -> None:
        self.src = original
        self.out: list[str] = []
        self.org: list[int] = []

    def put(self, ch: str, at: int) -> None:
        self.out.append(ch)
        self.org.append(at)

    def copy(self, start: int, end: int, repairs: Counter[str]) -> None:
        """Copy original[start:end] collapsing space/tab runs."""
        prev_space = bool(self.out) and self.out[-1] in " \n"
        for i in range(start, end):
            ch = self.src[i]
            if ch in " \t\f\v ":
                if prev_space:
                    repairs["spaces_collapsed"] += 1
                    continue
                self.put(" ", i)
                prev_space = True
            else:
                self.put(ch, i)
                prev_space = False

    def rstrip(self) -> None:
        while self.out and self.out[-1] == " ":
            self.out.pop()
            self.org.pop()


def normalise(original: str) -> Normalized:
    repairs: Counter[str] = Counter()
    b = _Builder(original)
    headings: list[tuple[int, str]] = []
    refs: int | None = None
    lines: list[tuple[int, int]] = []  # (start, end) without the newline
    pos = 0
    for raw in original.split("\n"):
        lines.append((pos, pos + len(raw)))
        pos += len(raw) + 1
    running = _running_lines([original[a:z] for a, z in lines])
    in_para = False
    prev_text = ""
    prev_end = 0  # original offset just after the previous line (its newline)
    blank_at: int | None = None  # offset of a pending blank line inside a paragraph
    for ls, le in lines:
        line = original[ls:le].replace("\r", "")
        s = line.strip()
        nl = min(le, max(0, len(original) - 1))  # the newline's offset (or the last char)
        if not s:
            # PDF extractors emit blank lines between text runs: a blank line only ends a
            # paragraph when the text before it ends a sentence (decided at the next line)
            if in_para and blank_at is None:
                blank_at = nl
            continue
        if s in running:
            repairs["running_lines_skipped"] += 1
            continue  # the paragraph (and a sentence across the page break) continues
        lead = len(line) - len(line.lstrip())
        cs, ce = ls + lead, ls + lead + len(s)
        if in_para and blank_at is not None:
            if _TERMINAL.search(prev_text) or _is_heading(s):
                b.rstrip()
                b.put("\n", blank_at)
                b.put("\n", blank_at)
                repairs["paragraph_breaks"] += 1
                in_para = False
                prev_text = ""
            else:
                repairs["blank_lines_joined"] += 1
        blank_at = None
        if _is_heading(s):
            if in_para:
                b.rstrip()
                b.put("\n", ls)
                b.put("\n", ls)
                repairs["paragraph_breaks"] += 1
            start = len(b.out)
            b.copy(cs, ce, repairs)
            title = smallcaps("".join(b.out[start:]))
            headings.append((start, title[:200]))
            bare = re.sub(r"^[\dIVX.]+\s+", "", title).rstrip(":. ").lower()
            if bare in REFERENCE_HEADINGS and refs is None:
                refs = start
            b.put("\n", nl)
            b.put("\n", nl)
            in_para = False
            prev_text = ""
            continue
        if in_para and _CAPTION.match(s):
            b.rstrip()
            b.put("\n", ls)
            b.put("\n", ls)
            repairs["caption_breaks"] += 1
            in_para = False
            prev_text = ""
        if in_para:
            b.rstrip()
            first = s.split(" ", 1)[0]
            m_prev = re.search(r"([A-Za-z])-$", prev_text)
            m_next = re.match(r"([a-z]+)", s)
            if m_prev and m_next and m_prev.group(1).islower():
                word = m_next.group(1)
                if word.lower() in COMPOUND:
                    pass  # keep "lithium-" + "ion" as "lithium-ion"
                else:
                    b.out.pop()  # drop the hyphen
                    b.org.pop()
                    repairs["dehyphenated"] += 1
            elif prev_text.endswith("-") or s.startswith("-"):
                pass  # hyphen joins without a space
            elif (_is_formula_piece(first) and prev_text[-1:].isalnum()) or (
                _is_formula_piece(prev_text) and s[:1].isalnum()
            ):
                repairs["formula_joins"] += 1
            else:
                b.put(" ", min(prev_end, len(original) - 1))
                repairs["joined_lines"] += 1
        b.copy(cs, ce, repairs)
        in_para = True
        prev_text = s
        prev_end = le
    b.rstrip()
    text = "".join(b.out)
    origin = list(b.org)
    text, origin, removed = _join_split_words(text, origin)
    if removed:
        repairs["split_words_joined"] += len(removed)
        # headings and the references offset move left by the characters removed before them
        headings = [(_shift(o, removed), t) for o, t in headings]
        refs = _shift(refs, removed) if refs is not None else None
    origin.append(len(original))
    return Normalized(original, text, origin, headings, refs, dict(repairs))


def _shift(pos: int, removed: list[int]) -> int:
    return pos - bisect.bisect_left(removed, pos)


def _join_split_words(text: str, origin: list[int]) -> tuple[str, list[int], list[int]]:
    """Join letter-spaced fragments (``phospha te`` → ``phosphate``) using the document's
    own vocabulary. Conditions: the joined word occurs unsplit elsewhere in the document, and
    at least one part is not a common word and is rarer than the joined word (so ``in to`` or
    ``a long`` are never joined). Returns the removed (space) positions, sorted."""
    vocab = Counter(re.findall(r"[a-z]+", text.lower()))
    remove: list[int] = []
    toks = list(re.finditer(r"[^\W\d_]+", text))
    i = 0
    while i < len(toks) - 1:
        m1, m2 = toks[i], toks[i + 1]
        a, c = m1.group(0), m2.group(0)
        joined = a + c
        if (
            m2.start() == m1.end() + 1
            and text[m1.end()] == " "
            and a.islower()
            and c.islower()
            and len(a) <= 9
            and len(c) <= 9
            and len(joined) >= 4
            and vocab[joined] >= 1
            and any(p not in COMMON and (vocab[p] <= 1 or vocab[p] < vocab[joined]) for p in (a, c))
        ):
            remove.append(m1.end())  # the space between the parts
            i += 2
            continue
        i += 1
    if not remove:
        return text, origin, []
    drop = set(remove)
    new_text = "".join(ch for i, ch in enumerate(text) if i not in drop)
    new_origin = [o for i, o in enumerate(origin) if i not in drop]
    return new_text, new_origin, sorted(remove)


# ---- sentences ---------------------------------------------------------------------------------

ABBREVIATIONS = frozenset(
    [
        "e.g",
        "i.e",
        "et",
        "al",
        "fig",
        "figs",
        "eq",
        "eqs",
        "ref",
        "refs",
        "vs",
        "approx",
        "ca",
        "cf",
        "no",
        "nos",
        "vol",
        "pp",
        "dr",
        "mr",
        "ms",
        "prof",
        "resp",
        "sect",
        "sec",
        "ch",
        "tab",
        "etc",
    ]
)
_BOUNDARY = re.compile(r"(?<=[.!?])[\"”')\]]?\s+(?=[\"“(\[]?[A-Z0-9])")


@dataclass(frozen=True)
class Span:
    start: int  # normalised offsets
    end: int
    text: str
    heading: bool = False
    in_references: bool = False


def sentences(n: Normalized, *, max_len: int = 700) -> list[Span]:
    out: list[Span] = []
    heading_offsets = {o for o, _ in n.headings}
    for para in re.finditer(r"[^\n]+(?:\n(?!\n)[^\n]+)*", n.text):
        ps, pe = para.start(), para.end()
        refs = n.references_start is not None and ps >= n.references_start
        if ps in heading_offsets:
            out.append(Span(ps, pe, n.text[ps:pe], heading=True, in_references=refs))
            continue
        start = ps
        for m in _BOUNDARY.finditer(n.text, ps, pe):
            # only the end is looked at: a text of nothing but initials stays quick
            before = n.text[max(start, m.start() - 60) : m.start()].rstrip()
            last = before.rsplit(" ", 1)[-1].rstrip(".!?").lower()
            if last in ABBREVIATIONS or (
                re.fullmatch(r"[A-Z]", before[-2:-1] or "")
                and (len(before) < 2 or not before[-3:-2].isalpha())
                and not re.search(r"[\d°/·]\s?[A-Z]\.$", before)  # a unit: "at 20 °C. The"
            ):
                continue  # "et al." / "Fig." / initials such as "J. Smith"
            end = m.start() + len(m.group(0).rstrip())
            seg_end = start + len(n.text[start:end].rstrip())
            out.append(_span(n, start, seg_end, refs, max_len))
            start = m.end()
        if start < pe:
            out.append(_span(n, start, pe, refs, max_len))
    return [s for s in out if s.text.strip()]


def _span(n: Normalized, s: int, e: int, refs: bool, max_len: int) -> Span:
    e = min(e, s + max_len)
    return Span(s, e, n.text[s:e], in_references=refs)


def quality(span: Span, *, max_len: int = 700) -> tuple[str, list[str]]:
    """``complete`` or ``limited``, with reasons. Nothing is repaired or completed."""
    t = span.text.strip()
    notes = []
    if span.heading:
        notes.append("heading, not a sentence")
    if not re.match(r"[\"“(\[]?[A-Z0-9]", t):
        notes.append("starts mid-sentence")
    if not re.search(r"[.!?][\"”')\]]?$", t):
        notes.append("no sentence end (fragment, caption or truncated text)")
    if len(t.split()) < 6:
        notes.append("fewer than six words")
    if _CAPTION.match(t):
        notes.append("figure or table caption")
    if len(re.findall(r"[†‡§¶*]", t)) >= 3 or len(re.findall(r"@", t)) >= 1:
        notes.append("author or affiliation list")
    if len(span.text) >= max_len:
        notes.append("cut at the excerpt length limit")
    return ("limited" if notes else "complete"), notes


_AUTHOR = re.compile(r"\b[A-Z][A-Za-z'’\-]+,\s(?:[A-Z]\.\s?-?)+")


def is_table_text(text: str) -> bool:
    """A run of table cells rather than a statement: many numeric cells, few words between."""
    toks = text.split()
    nums = [t for t in toks if re.fullmatch(r"[-+±]?\d+(?:[.,]\d+)?%?[,;]?", t)]
    return len(nums) >= 6 and len(nums) >= 0.3 * len(toks)


def is_reference_entry(text: str) -> bool:
    """A bibliography entry rather than a statement: a numbered reference (``[12] ...``) or an
    author list (``Roy, A., Saffar, M., and ...``) at its start. Used where the reference
    section was not recognised by its heading."""
    t = text.strip()
    if re.match(r"\[\d{1,3}\]\s", t):
        return True
    return len(_AUTHOR.findall(t[:160])) >= 2

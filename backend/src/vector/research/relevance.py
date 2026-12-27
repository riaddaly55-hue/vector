"""Transparent source relevance (deterministic rules; Day 12.6).

Relevance and source quality are different things: a reputable source can be irrelevant to
the question, and a relevant source is not a validated finding. This module only answers
"is this source about what the user asked?", with named components, their weights, and the
evidence (matched terms) behind each value.

Concepts come from the research specification. For an effect question the first concept is
the **subject** (the material, technology or factor studied, e.g. "graphene anodes") and the
second the **outcome** ("lithium-ion battery capacity"). Each concept's terms are split into
*distinctive* terms and *generic* terms. Generic terms are words shared by a whole field
("battery", "capacity", "anode", "performance", "effect"): they count with a low weight and can
never qualify a source on their own.

Components (each 0..1):

* ``subject`` (weight 0.35): weighted share of the subject's terms found in the title or
  abstract.
* ``outcome`` (0.20): weighted share of the other concepts' terms in the title or abstract.
* ``title`` (0.15): subject (60 %) and outcome (40 %) coverage in the title alone.
* ``subquestions`` (0.10): distinctive sub-question terms (beyond the concepts) in the title or
  abstract, three or more = 1.
* ``full_text`` (0.20, only once the document is retrieved): how often the subject's
  distinctive terms occur in the text (5 or more per 10 000 characters = 1), and whether they
  occur in the first 5 000 characters (abstract and introduction).

``score`` is the weighted mean of the available components. Classes:

* ``directly_relevant``: every distinctive subject term and every distinctive outcome term
  (e.g. "lithium", so a sodium-ion study is not direct evidence) in the title or abstract,
  outcome coverage >= 0.5 and score >= 0.55 (with full text: the subject also occurs in it);
* ``related_background``: some distinctive subject term present, score >= 0.35, and either
  the outcome partly covered (>= 0.25) or the whole subject phrase matched;
* ``weakly_related``: some distinctive subject term present, lower score; or no distinctive
  subject term but outcome coverage >= 0.5 (shares the field's generic vocabulary only);
* ``irrelevant``: everything else.

Selection: only directly relevant sources, then related background, are retrieved; weakly
related and irrelevant candidates are recorded with their scores and never fill the source
limit. After retrieval the full text is scored again, and a source whose text does not
support the subject leaves the evidence collection.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any

from vector.memory.text import STOP
from vector.research.models import ResearchSpec

CLASSES = ("directly_relevant", "related_background", "weakly_related", "irrelevant")
SELECTABLE = ("directly_relevant", "related_background")
WEIGHTS = {"subject": 0.35, "outcome": 0.20, "title": 0.15, "subquestions": 0.10, "full_text": 0.20}
GENERIC_WEIGHT = 0.35

# Words shared by whole fields: they never make a source relevant on their own.
GENERIC = frozenset(
    [
        "effect",
        "effects",
        "impact",
        "influence",
        "role",
        "use",
        "using",
        "used",
        "based",
        "study",
        "studies",
        "analysis",
        "analyses",
        "performance",
        "property",
        "material",
        "system",
        "method",
        "application",
        "result",
        "model",
        "approach",
        "review",
        "high",
        "low",
        "new",
        "novel",
        "improve",
        "improved",
        "improvement",
        "enhance",
        "enhanced",
        "increase",
        "decrease",
        "comparative",
        "comprehensive",
        "case",
        "towards",
        "toward",
        "via",
        "investigation",
        "evaluation",
        "battery",
        "cell",
        "capacity",
        "energy",
        "power",
        "storage",
        "anode",
        "cathode",
        "electrode",
        "electrolyte",
        "ion",
        "charge",
        "discharge",
        "cycle",
        "cycling",
        "density",
        "rate",
        "device",
        "structure",
        "process",
        "technology",
        "temperature",
        "data",
        "paper",
        "research",
        "experimental",
        "theoretical",
        "simulation",
    ]
)
_EXTRA_STOP = frozenset({"what", "how", "which", "whether", "does", "do", "is", "are", "the"})
_WORD = re.compile(r"[^\W_]+", re.UNICODE)

# names written with and without hyphens: Ti-6Al-4V and Ti6Al4V, AISI-316L and 316L
_GRADE = re.compile(r"\b[A-Za-z0-9]{1,4}(?:[-‐‑–][A-Za-z0-9.]{1,5}){1,4}\b")
_SAME = re.compile(
    r"(?P<am>\b(?:additive(?:ly)?[- ]manufactur\w*|3d[- ]print\w*|laser powder bed fusion|"
    r"l?-?pbf(?:-lb)?|selective laser melt\w*|electron beam melt\w*|directed energy deposition)\b)|"
    r"(?P<li>\blithium[- ]ions?\b|\bli[- ]ions?\b)|(?P<pv>\bphotovoltaics?\b)"
)  # fmt: skip
_SAME_AS = {"am": "additively manufactured", "li": "lithium-ion", "pv": "solar cell"}


def _joined(m: re.Match[str]) -> str:
    parts = re.split(r"[-‐‑–]", m.group(0))
    if not parts[0][:1].isalpha() or not any(re.search(r"\d", p) for p in parts[1:]):
        return m.group(0)
    return "".join(parts)


def _stem(w: str) -> str:
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 4 and w.endswith("sses"):
        return w[:-2]
    if len(w) > 4 and re.search(r"(?:x|z|ch|sh)es$", w):
        return w[:-2]
    if len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")):
        return w[:-1]
    return w


def words(text: str) -> list[str]:
    """Lower-cased word stems; hyphenated compounds are split (``Mn3O4-graphene`` gives
    ``mn3o4`` and ``graphene``)."""
    norm = _GRADE.sub(_joined, unicodedata.normalize("NFKC", text or "")).lower()
    norm = _SAME.sub(lambda m: _SAME_AS[m.lastgroup or ""], norm)
    out = []
    for w in _WORD.findall(norm):
        if w in STOP or w in _EXTRA_STOP or (len(w) < 2 and not w.isdigit()):
            continue
        out.append(_stem(w))
    return out


@dataclass(frozen=True)
class Concept:
    text: str
    role: str  # subject | outcome | concept
    terms: tuple[str, ...]
    distinctive: tuple[str, ...]

    def coverage(self, found: set[str]) -> tuple[float, list[str]]:
        total = sum(_w(t, self) for t in self.terms) or 1.0
        hit = [t for t in self.terms if t in found]
        return sum(_w(t, self) for t in hit) / total, hit


def _w(term: str, c: Concept) -> float:
    return 1.0 if term in c.distinctive else GENERIC_WEIGHT


def concepts(spec: ResearchSpec) -> list[Concept]:
    raw = [c for c in spec.concepts if c.strip()] or [spec.question]
    out = []
    for n, text in enumerate(raw):
        ts = tuple(dict.fromkeys(words(text)))
        dist = tuple(t for t in ts if t not in GENERIC) or ts  # all generic: all count
        role = "subject" if n == 0 else "outcome" if n == 1 else "concept"
        out.append(Concept(text, role, ts, dist))
    return out


def _subquestion_terms(spec: ResearchSpec, cs: list[Concept]) -> set[str]:
    concept_terms = {t for c in cs for t in c.terms}
    extra = {t for sq in spec.subquestions for t in words(" ".join([sq.text, *sq.terms]))}
    return {t for t in extra - concept_terms if t not in GENERIC and len(t) > 3}


def score(
    spec: ResearchSpec, title: str, abstract: str = "", full_text: str | None = None
) -> dict[str, Any]:
    cs = concepts(spec)
    subject, others = cs[0], cs[1:]
    t_words, a_words = set(words(title)), set(words(abstract))
    ta = t_words | a_words
    comp: dict[str, dict[str, Any]] = {}

    s_cov, s_hit = subject.coverage(ta)
    s_dist = [t for t in subject.distinctive if t in ta]
    comp["subject"] = {
        "value": round(s_cov, 3),
        "weight": WEIGHTS["subject"],
        "basis": f"subject '{subject.text}': matched {s_hit or 'nothing'} in title/abstract; "
        f"distinctive terms {list(subject.distinctive)}",
    }
    if others:
        covs = [c.coverage(ta) for c in others]
        o_cov = sum(v for v, _ in covs) / len(covs)
        o_dist_ok = all(t in ta for c in others for t in c.distinctive)
        o_hit = sorted({t for _, h in covs for t in h})
        o_basis = f"other concepts {[c.text for c in others]}: matched {o_hit or 'nothing'}"
        o_title = sum(c.coverage(t_words)[0] for c in others) / len(others)
    else:
        o_cov, o_title, o_basis = s_cov, subject.coverage(t_words)[0], "no second concept"
        o_dist_ok = True
    comp["outcome"] = {"value": round(o_cov, 3), "weight": WEIGHTS["outcome"], "basis": o_basis}
    t_val = 0.6 * subject.coverage(t_words)[0] + 0.4 * o_title
    comp["title"] = {
        "value": round(t_val, 3),
        "weight": WEIGHTS["title"],
        "basis": f"title: {title[:120]!r}" if title else "no title",
    }
    sq_terms = _subquestion_terms(spec, cs)
    sq_hit = sorted(sq_terms & ta)
    comp["subquestions"] = {
        "value": round(min(1.0, len(sq_hit) / 3), 3),
        "weight": WEIGHTS["subquestions"],
        "basis": f"sub-question terms matched: {sq_hit or 'none'}",
    }
    in_text = True
    if full_text is not None:
        body = full_text[:300_000]
        toks = words(body)
        occ = sum(1 for t in toks if t in subject.distinctive)
        per10k = occ / max(1.0, len(body) / 10_000)
        early = bool(set(words(body[:5000])) & set(subject.distinctive))
        in_text = occ > 0
        f_val = 0.7 * min(1.0, per10k / 5) + 0.3 * (1.0 if early else 0.0)
        comp["full_text"] = {
            "value": round(f_val, 3),
            "weight": WEIGHTS["full_text"],
            "basis": f"{occ} occurrence(s) of {list(subject.distinctive)} "
            f"({per10k:.1f} per 10k chars); in the first 5000 chars: {'yes' if early else 'no'}",
        }
    else:
        comp["full_text"] = {
            "value": None,
            "weight": WEIGHTS["full_text"],
            "basis": "not available (document not retrieved yet)",
        }
    used = [c for c in comp.values() if c["value"] is not None]
    total = sum(c["value"] * c["weight"] for c in used) / sum(c["weight"] for c in used)

    all_subject = len(s_dist) == len(subject.distinctive)
    if s_dist and in_text:
        if all_subject and o_dist_ok and o_cov >= 0.5 and total >= 0.55:
            cls, why = "directly_relevant", "all distinctive subject and outcome terms present"
        elif total >= 0.35 and (o_cov >= 0.25 or s_cov >= 0.999):
            cls, why = "related_background", "subject present; outcome only partly covered"
        else:
            cls, why = "weakly_related", "subject term present but little else"
    elif s_dist and not in_text:
        cls, why = "weakly_related", "the retrieved text does not mention the subject"
    elif o_cov >= 0.5:
        cls, why = "weakly_related", "shares the field's vocabulary only (no subject term)"
    else:
        cls, why = "irrelevant", "neither the subject nor the outcome is addressed"
    return {
        "class": cls,
        "score": round(total, 3),
        "reason": why,
        "components": comp,
        "subject": subject.text,
        "distinctive_subject_terms": list(subject.distinctive),
        "method": "rules (see vector.research.relevance)",
    }


def rank_key(rel: dict[str, Any]) -> tuple[int, float]:
    return (CLASSES.index(rel["class"]), -float(rel["score"]))

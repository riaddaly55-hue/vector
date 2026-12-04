"""Document analysis, evidence extraction and evidence classification (rules).

* Passages are sentences located by exact character offsets in the stored document text;
  the section is the nearest preceding section title and the page comes only from page
  offsets recorded by the extractor (never estimated).
* Evidence is a sentence relevant to a sub-question, found in the normalised text
  (``research.normalize``) and quoted from the original: ``excerpt`` is the exact original
  text at its location, ``claim`` the same sentence normalised (line breaks, hyphenation,
  spacing). Rules never paraphrase, complete or repair a quotation; fragments are marked
  ``excerpt_quality = "limited"``.
* Classification uses visible cues, recorded in ``type_basis``. ``established_fact`` is never
  assigned automatically, and agreement between sources never promotes a claim to a fact.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

from vector.persistence.models import ResearchDocumentRow, ResearchSourceRow
from vector.research import normalize, relevance
from vector.research.models import Evidence, Location, ResearchSpec, Subquestion
from vector.research.text import has_any, normalise, terms

MAX_PER_SOURCE_SQ = 3
MAX_PER_SOURCE = 12

HEDGE = (
    "may",
    "might",
    "could",
    "possibly",
    "we hypothesize",
    "we hypothesise",
    "it is suggested",
    "speculate",
    "potentially",
    "is thought to",
    "قد",
    "ربما",
    "يحتمل",
    "يُحتمل",
    "فرضية",
    "من المحتمل",
)
INFERENCE = (
    "therefore",
    "thus",
    "hence",
    "this suggests",
    "this implies",
    "implies that",
    "consequently",
    "it follows",
    "لذلك",
    "وبالتالي",
    "مما يشير",
    "يستنتج",
)
STUDY = (
    "we found",
    "we show",
    "we report",
    "results show",
    "results showed",
    "results indicate",
    "our results",
    "this study",
    "the study",
    "experiment",
    "experiments",
    "randomized",
    "statistically significant",
    "significantly",
    "was measured",
    "were measured",
    "أظهرت",
    "اظهرت",
    "وجدت",
    "دراسة",
    "الدراسة",
    "النتائج",
    "تجربة",
)
OBSERVATION = (
    "observed",
    "measured",
    "recorded",
    "monitoring",
    "survey",
    "data show",
    "data indicate",
    "observations",
    "لوحظ",
    "قيس",
    "رصد",
    "سجل",
    "البيانات",
)
LIMITATION = (
    "limitation",
    "limitations",
    "small sample",
    "further research",
    "further studies",
    "not clear",
    "unclear",
    "remains unknown",
    "caveat",
    "uncertain",
    "محدودية",
    "قيود",
    "مزيد من البحث",
    "غير واضح",
)
INCREASE = (
    "increase",
    "increases",
    "increased",
    "increasing",
    "higher",
    "improve",
    "improves",
    "improved",
    "enhance",
    "enhances",
    "enhanced",
    "raise",
    "raises",
    "boost",
    "boosts",
    "greater",
    "gain",
    "rise",
    "rises",
    "زياده",
    "زيادة",
    "يزيد",
    "ارتفاع",
    "تحسن",
    "يحسن",
    "اعلى",
    "أعلى",
)
DECREASE = (
    "decrease",
    "decreases",
    "decreased",
    "reduce",
    "reduces",
    "reduced",
    "lower",
    "decline",
    "declines",
    "drop",
    "drops",
    "worsen",
    "worsens",
    "degrade",
    "degrades",
    "degraded",
    "loss",
    "انخفاض",
    "نقص",
    "يقلل",
    "تراجع",
    "اقل",
    "أقل",
    "يخفض",
)
NULL = (
    "no significant",
    "no effect",
    "did not",
    "does not",
    "not significantly",
    "no difference",
    "no change",
    "no measurable",
    "لا يوجد",
    "لم يؤثر",
    "لا يؤثر",
    "لم يكن",
)
METHODS = (
    "randomized controlled",
    "randomised controlled",
    "meta-analysis",
    "systematic review",
    "cohort",
    "case-control",
    "cross-sectional",
    "observational",
    "simulation",
    "simulated",
    "numerical model",
    "in vitro",
    "in vivo",
    "field study",
    "field trial",
    "laboratory",
    "survey",
    "dft",
    "density functional",
    "experiment",
    "electrochemical",
    "spectroscopy",
    "مخبري",
    "ميداني",
    "محاكاة",
    "تجريبي",
    "مسح",
)
CONDITIONS = (
    "mice",
    "rats",
    "humans",
    "patients",
    "children",
    "adults",
    "cells",
    "plants",
    "soil",
    "seawater",
    "freshwater",
    "room temperature",
    "high temperature",
    "low temperature",
    "high humidity",
    "arid",
    "humid",
    "laboratory conditions",
    "field conditions",
    "الفئران",
    "المرضى",
    "الاطفال",
    "الخلايا",
    "النباتات",
    "التربة",
    "درجة حرارة الغرفة",
    "درجات حرارة مرتفعة",
    "جافة",
    "رطبة",
)
UNIT = (
    r"%|percent|°c|°f|k\b|mah/g|mah|wh/kg|w/kg|mpa|gpa|kpa|pa\b|mg/l|mg|g/l|kg|km|mm|cm|"
    r"nm|µm|um|m\b|ppm|ppb|years|cycles|hours|days|ev|kj/mol|mw|kw|gw|v\b|ma\b"
)
_QTY = re.compile(rf"(?<![\w.])(\d+(?:[.,]\d+)?)\s*({UNIT})", re.I)
_TEMP = re.compile(r"(?<![\w.])(-?\d+(?:\.\d+)?)\s*°\s*c", re.I)


def locate(doc: ResearchDocumentRow, start: int) -> tuple[str | None, int | None]:
    section = None
    for s in doc.body.get("sections") or []:
        off = s.get("offset")
        if isinstance(off, int) and off <= start:
            section = str(s.get("title"))[:200]
    page = None
    for entry in doc.body.get("page_offsets") or []:
        if isinstance(entry, list) and len(entry) == 2 and entry[1] <= start:
            page = int(entry[0])
    return section, page


def polarity(text: str) -> str:
    if has_any(text, NULL):
        return "null"
    up, down = len(has_any(text, INCREASE)), len(has_any(text, DECREASE))
    if up > down:
        return "increase"
    if down > up:
        return "decrease"
    return "neutral"


def quantities(text: str) -> list[dict[str, Any]]:
    out = []
    for m in _QTY.finditer(text):
        try:
            value = float(m.group(1).replace(",", "."))
        except ValueError:
            continue
        out.append({"value": value, "unit": m.group(2).lower(), "text": m.group(0)})
    for m in _TEMP.finditer(text):
        out.append({"value": float(m.group(1)), "unit": "°c", "text": m.group(0)})
    return out[:8]


def classify(text: str, source: ResearchSourceRow) -> tuple[str, list[str]]:
    hedge = has_any(text, HEDGE)
    if hedge:
        return "hypothesis", [f"hedged wording: {', '.join(hedge[:3])}"]
    inference = has_any(text, INFERENCE)
    if inference:
        return "logical_inference", [f"inference wording: {', '.join(inference[:3])}"]
    meta = source.body.get("provider_metadata") or {}
    scholarly = source.body.get("discovered_kind") == "scholarly" or bool(meta.get("work_type"))
    study = has_any(text, STUDY)
    if study:
        basis = [f"study wording: {', '.join(study[:3])}"]
        if scholarly:
            basis.append(f"scholarly source ({meta.get('work_type') or 'provider record'})")
        return "published_research_finding", basis
    obs = has_any(text, OBSERVATION)
    if obs:
        return "observational_evidence", [f"observation wording: {', '.join(obs[:3])}"]
    if scholarly:
        return "published_research_finding", [
            f"sentence from a scholarly work ({meta.get('work_type') or 'provider record'}) "
            "without explicit study wording"
        ]
    return "unverified_claim", ["no study, observation or inference cue; web or unknown source"]


def _date(source: ResearchSourceRow) -> tuple[str | None, str | None]:
    meta = source.body.get("provider_metadata") or {}
    if meta.get("published"):
        return str(meta["published"]), "provider_reported"
    dm = source.body.get("document_metadata") or {}
    if dm.get("creationdate"):
        return str(dm["creationdate"])[:40], "document_metadata (file creation date)"
    return None, None


def _distinctive(spec: ResearchSpec) -> tuple[set[str], set[str]]:
    """(distinctive concept terms, generic concept terms) for sentence matching."""
    dist, gen = set(), set()
    for c in relevance.concepts(spec):
        dist |= set(c.distinctive)
        gen |= set(c.terms) - set(c.distinctive)
    return dist, gen


def extract(
    spec: ResearchSpec,
    run_id: str,
    sources: list[tuple[ResearchSourceRow, ResearchDocumentRow]],
) -> list[Evidence]:
    """Evidence from the normalised text, quoted from the original.

    A sentence qualifies when it contains a distinctive concept term and at least two concept
    terms in all (generic words such as "battery" alone never qualify). Complete sentences
    are preferred; a fragment is used only when a source has no complete sentence for that
    sub-question, and it is marked ``excerpt_quality = "limited"``. Headings and reference
    lists are never evidence. ``excerpt`` is the exact original text at ``location``; ``claim``
    is the same sentence after normalisation (line breaks, hyphenation, spacing), which never
    adds or completes words.
    """
    dist, gen = _distinctive(spec)
    out: list[Evidence] = []
    for source, doc in sources:
        if not doc.text.strip():
            continue
        norm = normalize.normalise(doc.text)
        spans = normalize.sentences(norm)
        best: dict[int, tuple[int, float, Subquestion, normalize.Span, list[str]]] = {}
        for idx, sp in enumerate(spans):
            if sp.heading or sp.in_references:
                continue
            st = set(relevance.words(sp.text))
            d_hit, g_hit = len(st & dist), len(st & gen)
            if d_hit < 1 or d_hit + g_hit < 2:
                continue
            q, notes = normalize.quality(sp)
            for sq in spec.subquestions:
                extra = len(st & (set(relevance.words(" ".join(sq.terms))) - dist - gen))
                score = d_hit * 3 + g_hit + extra
                rank = 0 if q == "complete" else 1
                prev = best.get(idx)
                if prev is None or (rank, -score) < (prev[0], -prev[1]):
                    best[idx] = (rank, score, sq, sp, notes)
        per_sq: dict[str, int] = {}
        kept = 0
        # complete sentences first, then by score; fragments only where nothing better exists
        chosen = sorted(best.items(), key=lambda kv: (kv[1][0], -kv[1][1], kv[1][3].start))
        complete_for: set[str] = {v[2].id for _, v in chosen if v[0] == 0}
        for idx, (rank, _score, sq, sp, notes) in chosen:
            if kept >= MAX_PER_SOURCE or per_sq.get(sq.id, 0) >= MAX_PER_SOURCE_SQ:
                continue
            if rank == 1 and sq.id in complete_for:
                continue
            per_sq[sq.id] = per_sq.get(sq.id, 0) + 1
            kept += 1
            o_start, o_end = norm.to_original(sp.start, sp.end)
            excerpt = doc.text[o_start:o_end]
            claim = sp.text.strip()
            etype, basis = classify(claim, source)
            heading = norm.heading_before(sp.start)
            section, page = locate(doc, o_start)
            date, date_basis = _date(source)
            limits = ["source content is untrusted external data"]
            if doc.status != "complete":
                limits.append(f"source extraction was {doc.status}")
            meta = source.body.get("provider_metadata") or {}
            if meta.get("publication_type", meta.get("work_type")) == "preprint":
                limits.append("preprint: not peer reviewed (as labelled by the provider)")
            if source.kind == "upload":
                limits.append("user-supplied document: origin not verified")
            rel = (source.body.get("relevance") or {}).get("current") or {}
            if rel.get("class") == "related_background":
                limits.append("source is related background, not directly about the question")
            if rank == 1:
                limits.append("limited excerpt: " + "; ".join(notes))
            stated = has_any(claim, LIMITATION)
            if stated:
                limits.append("the excerpt itself states a limitation")
            normalised_note = (
                ["line breaks, hyphenation or spacing normalised in 'claim'; 'excerpt' is the "
                 "exact original text"]
                if re.sub(r"\s+", " ", excerpt).strip() != claim
                else []
            )  # fmt: skip
            context = " ".join(
                spans[j].text.strip()
                for j in (idx - 1, idx + 1)
                if 0 <= j < len(spans) and not spans[j].heading and not spans[j].in_references
            )
            out.append(
                Evidence(
                    id=uuid.uuid4().hex,
                    claim=claim,
                    excerpt=excerpt,
                    source_id=source.id,
                    location=Location(
                        char_start=o_start,
                        char_end=o_end,
                        section=heading or section,
                        page=page,
                    ),
                    subquestion_id=sq.id,
                    evidence_type=etype,
                    type_basis=basis,
                    publication_date=date,
                    publication_date_basis=date_basis,
                    retrieved_at=source.retrieved_at.isoformat() if source.retrieved_at else None,
                    extraction_status=doc.status,
                    limitations=limits,
                    terms=terms(claim),
                    polarity=polarity(claim),
                    quantities=quantities(claim),
                    methods=has_any(claim, METHODS),
                    conditions=has_any(claim, CONDITIONS),
                    assumptions=re.findall(r"(?i)\b(?:assum\w+)[^.;]{0,120}", claim)[:2],
                    excerpt_quality="complete" if rank == 0 else "limited",
                    quality_notes=notes,
                    normalization=normalised_note,
                    context=context[:800] or None,
                    source_relevance=rel.get("class"),
                )
            )
    return out


def normalised_claim(text: str) -> str:
    return normalise(re.sub(r"\s+", " ", text)).strip()

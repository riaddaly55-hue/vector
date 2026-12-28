"""The short answer at the top of a report: values and statements with page, source and confidence.

Nothing here is written freely: a value is what a sentence of a source says, a statement is a
sentence of a source, and the confidence follows from how many independent works say the same. It
says how well the sources read agree, not how likely something is to be true."""

from __future__ import annotations

import re
import uuid
from collections.abc import Callable
from dataclasses import replace
from typing import Any
from urllib.parse import urlsplit

from vector.memory.cues import CONDITIONS, METHODS
from vector.persistence.models import ResearchDocumentRow, ResearchSourceRow
from vector.research import figures, normalize, relevance
from vector.research.evidence import classify, locate
from vector.research.models import Evidence, Location, ResearchSpec
from vector.research.text import has_any, terms

Pair = tuple[ResearchSourceRow, ResearchDocumentRow]


def work_key(title: str, metadata: dict[str, Any], fallback: str) -> str:
    """The same for two copies of one work (a preprint and its journal version)."""
    name = re.sub(r"[^\w]+", " ", title.casefold()).strip()
    if len(name) >= 20:
        return name[:120]
    return str(metadata.get("doi") or metadata.get("arxiv_id") or fallback).casefold()


def work_of(source: ResearchSourceRow) -> str:
    if source.kind == "upload":
        return f"upload:{source.content_sha256}"
    if source.kind != "scholarly":  # pages of one site are not independent of each other
        return urlsplit(source.body.get("final_url") or source.ref).hostname or source.ref
    meta = source.body.get("provider_metadata") or {}
    return work_key(source.title or "", meta, source.ref)


def link(source: ResearchSourceRow, doc: ResearchDocumentRow | None, page: int | None) -> str:
    """The address of the source, at the page when the document is a PDF."""
    url = str(source.body.get("final_url") or source.ref)
    if urlsplit(url).scheme not in ("http", "https"):
        return ""
    if page and doc is not None and doc.format == "pdf":
        return f"{url.split('#')[0]}#page={page}"
    return url


def values(
    spec: ResearchSpec, usable: list[Pair], evidence: list[Evidence]
) -> tuple[dict[str, Any] | None, list[Evidence]]:
    """The values the sources report for the property asked about, and the sentences they come
    from as evidence (those not already collected)."""
    ask = figures.asked(spec)
    if ask is None:
        return None, []
    have = {(e.source_id, e.location.char_start): e.id for e in evidence}
    new: list[Evidence] = []
    rows: list[dict[str, Any]] = []
    for source, doc in usable:
        meta = source.body.get("provider_metadata") or {}
        got = figures.of_source(
            ask, normalize.normalise(doc.text), source.title or "", str(meta.get("abstract") or "")
        )
        for r in got:
            key = (source.id, r["start"])
            section, page = locate(doc, r["start"])
            if key not in have:
                kind, basis = classify(r["sentence"], source)
                limits = ["source content is untrusted external data"]
                if r["cited"]:
                    limits.append("the sentence quotes another work")
                item = Evidence(
                    id=uuid.uuid4().hex,
                    claim=r["sentence"],
                    excerpt=doc.text[r["start"] : r["end"]],
                    source_id=source.id,
                    location=Location(
                        char_start=r["start"], char_end=r["end"], section=section, page=page
                    ),
                    subquestion_id=spec.subquestions[0].id if spec.subquestions else "q1",
                    evidence_type=kind,
                    type_basis=[*basis, "states a value of the property asked about"],
                    publication_date=str(meta["published"]) if meta.get("published") else None,
                    publication_date_basis="provider_reported" if meta.get("published") else None,
                    retrieved_at=source.retrieved_at.isoformat() if source.retrieved_at else None,
                    extraction_status=doc.status,
                    verification_status="single_source",
                    limitations=limits,
                    terms=terms(r["sentence"]),
                    quantities=[
                        {"value": r["low"], "unit": r["unit"], "text": r["written"]}
                    ],
                    methods=has_any(r["sentence"], METHODS),
                    conditions=has_any(r["sentence"], CONDITIONS),
                )  # fmt: skip
                new.append(item)
                have[key] = item.id
            rows.append(
                {
                    **{k: v for k, v in r.items() if k not in ("start", "end")},
                    "work": work_of(source), "source_id": source.id, "page": page,
                    "evidence_id": have[key], "title": source.title,
                    "url": link(source, doc, page),
                }
            )  # fmt: skip
    return figures.judge(ask, rows), new


_FRONT = re.compile(
    r"\b(?:Department|University|Institute|Faculty|Laborator(?:y|ies) of|PACS|Keywords?|e-?mail|"
    r"Received|Submitted to|arXiv)\b|@"
)
_ORDER = {"high": 0, "medium": 1, "low": 2}


def _on_topic(spec: ResearchSpec, known: frozenset[str]) -> Callable[[str], bool]:
    """Whether a statement speaks of what was asked: of the subject, else of two of the
    question's concepts."""
    ask = figures.asked(spec)
    if ask is not None:
        about = replace(ask, aliases=known)
        return lambda text: about.named_in(relevance.words(text))
    each = [{w for w in relevance.words(c) if w not in relevance.GENERIC} for c in spec.concepts]
    each = [e for e in each if e]
    return lambda text: sum(bool(e & set(relevance.words(text))) for e in each) >= min(2, len(each))


_ANNOUNCED = re.compile(
    r"^\W*(?:an?\s+|the\s+)?(?:short\s+|brief\s+)?"
    r"(?:introduction|overview|review|survey)\s+(?:to|of|on)\b"
    # a review that says what it found is a finding, and often the best one
    r"(?!.*\b(?:show(?:s|ed|n)?|finds|found|findings?\s+that|reveal(?:s|ed)?|indicate[sd]?|"
    r"suggest(?:s|ed)?|conclude[sd]?|report(?:s|ed)?|confirm(?:s|ed)?|demonstrate[sd]?|"
    r"supports|points\s+to|agrees?|gives|gave|yields|yielded|establish(?:es|ed)|identifie[sd]|"
    r"estimate[sd]|observed|proves|proved)\b)"
    r"(?!.*[:;].*\b(?:increas|decreas|improv|reduc|fell|rose|raise|drop|double)\w*)",
    re.I | re.S,
)

_N = r"[-−]?\d+(?:[.,]\d+)*"
_SPAN = rf"{_N}(?:\s*(?:to|and|–|-)\s*{_N})?"
#: numbers that are never a result: the list of references, figures and tables, years, how many
#: were tested, the error of a value
_BESIDE = re.compile(
    r"\[\s*\d[\d,;\s–-]*\]|\(\s*\d{1,3}(?:\s*[,;–-]\s*\d{1,3})*\s*\)"
    r"|\b(?:Figs?|Figures?|Tables?|Refs?|References?|Eqs?|Equations?|Sections?|Chapters?)\.?"
    r"\s*\(?\d+(?:[.\-–]\d+)*\w?\)?"
    r"|\((?:[^()]*\s)?(?:19|20)\d\d[a-z]?\)|\b(?:in|since|from)\s+(?:19|20)\d\d\b(?!\s*[%°A-Za-z/])"
    rf"|\bn\s*=\s*\d+|±\s*{_N}|\bp\s*[<=>≤]\s*{_N}"
    rf"|\b\d\d\s*%\s*(?:CI|confidence\s+intervals?)\b(?:\s*[:=]?\s*{_SPAN})?",
    re.I,
)
#: numbers that are mostly circumstances: "at 400 °C", "for 2 h", "in 24 samples"
_AROUND = re.compile(
    r"\b(?:in\s+|of\s+)?\d[\d,]*\s+(?:[a-z-]+\s+)?(?:samples?|specimens?|stud(?:y|ies)|papers?|"
    r"articles?|trials?|experiments?|groups?|patients|participants|datasets?|measurements|plants|"
    r"rods|coupons|batches)\b"
    r"|\b(?:at|for|after|within|during|under|below|above|near|until|between)\s+"
    r"(?:(?:about|around|a|temperatures?\s+(?:of|between))\s+){0,3}"
    rf"{_SPAN}\s*(?:°\s*[CF]|K|h|hours?|min|minutes?|s|seconds?|days?|weeks?|months?|years?|bar|atm)"
    r"(?![\w/])"
    rf"|\b(?:at|with)\s+{_SPAN}\s*(?:°\s*C|K)\s*/\s*(?:min|s|h)\b"
    rf"|\bunder\s+{_SPAN}\s*[kM]?Pa\b|\bloads?\s+of\s+{_SPAN}\s*[kM]?N\b"
    rf"|\b{_SPAN}\s*[µμm]m[\s-]thick\b"
    rf"|\bat\s+{_SPAN}\s*(?:k?W|m?A|k?V|rpm)\b|\bpH\s+(?:of\s+)?{_N}"
    rf"|\bdoses?\s+of\s+{_SPAN}\s*[µμm]?g\b",
    re.I,
)
#: after these words such a number is the result: "melts at 1085 °C", "failed after 200 h"
_THEN = re.compile(
    r"\b(?:melt|boil|soften|harden|freez|solidif|transition|transform|occur|peak|fail|decompos|"
    r"ignit|crystalli[sz]|recrystalli[sz]|degrad|cure|stable|form|start|began|begin|onset|last|"
    r"surviv|break|broke|is|was|are|were|be|lies?|lay|"
    r"found|measured|observed|appear|happen|rupture|yield|limit|maximum|minimum|optim)\w*\W*$",
    re.I,
)
#: with such a word a percentage is the size of a change, and a statement says something even
#: without a number
_CHANGED = re.compile(
    r"\b(?:increas|decreas|improv|enhanc|rais|rose|rise|reduc|lower|higher|greater|boost|declin|"
    r"drop|fell|gain|worsen|soften|harden|strengthen|weaken|doubl|tripl|halv|"
    r"bec[ao]me\s+(?:softer|harder|stronger|weaker))\w*",
    re.I,
)
#: "the improved cell", "reduced graphene oxide": the word names a thing and tells of no change
_NAMED = re.compile(
    r"\b(the|an?|our|this|these)\s+(?:improved|enhanced|reduced|hardened|raised|lower|higher|greater|"
    r"softened|strengthened)\s+(?=\w)",
    re.I,
)
_LIMIT = re.compile(r"(?:above|below|until)\b", re.I)
_NUMBER = re.compile(
    r"(?<![\w.])([-−]?\d+(?:[.,]\d+)*(?:[eE][-+−]?\d+)?)(?![\w.]*\d)"
    r"(?:\s*(%|percent\b|per cent\b|times\b|fold\b|-fold\b|°\s*C\b|K\b|cm\b|"
    r"[pnµμmkMG](?:W|Pa|J|V|A|Hz|N|Ω|eV|m|g|s|F|H)(?![A-Za-z])))?"
)
_PREFIX = {
    "p": 1e-12, "n": 1e-9, "µ": 1e-6, "μ": 1e-6, "m": 1e-3, "c": 1e-2, "k": 1e3, "M": 1e6,
    "G": 1e9,
}  # fmt: skip
#: the degree sign as PDF files write it
_CELSIUS = re.compile(r"\s*[´`]?\s*(?:[°◦∘º˚]\s*C\b|℃|\bdegrees?\s+(?:Celsius|C)\b)")
_FOLDS = {
    "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "hundred": 100,
}  # fmt: skip
_FOLD = re.compile(
    rf"\b({'|'.join(_FOLDS)})[\s-]?fold\b|\bby\s+a\s+factor\s+of\s+(\d+(?:\.\d+)?)", re.I
)


def _float(x: str) -> float:
    x, _, power = x.replace("−", "-").lower().partition("e")
    whole = re.sub(r",(?=\d{3}(?!\d))", "", x)
    got = float(whole.replace(",", ".")) if whole.count(",") + whole.count(".") < 2 else 0.0
    return got * 10.0 ** max(-300, min(300, int(power or 0)))


#: a number of a result, its kind ("%", "times", "C", "K" or "") and how far another one may be
#: from it to say the same
Result = tuple[float, str, float]


def _results(claim: str) -> list[Result]:
    """The numbers a statement gives as its result, in the unit without prefix. Circumstances
    count only where they are the result ("melts at 1085 °C") or where nothing else is said
    ("stable for 50 h")."""
    text = _CELSIUS.sub(" °C", claim)
    text = _FOLD.sub(lambda m: f"{_FOLDS[m[1].lower()] if m[1] else m[2]} times", text)
    text = _BESIDE.sub(" ", text)
    text = _NAMED.sub(r"\1 ", text)
    changed = bool(_CHANGED.search(text))
    said = changed or bool(_NUMBER.search(_AROUND.sub(" ", text)))

    def around(m: re.Match[str]) -> str:
        # "the strength drops above 500 K": the limit is the result, unless it opens the sentence
        limit = m.start() > 12 and _LIMIT.match(m[0])
        return m[0] if not said or limit or _THEN.search(text[: m.start()]) else " "

    out: list[Result] = []
    text = _AROUND.sub(around, text)
    for m in _NUMBER.finditer(text):
        unit = re.sub(r"[°\s-]", "", m[2] or "")
        value = _float(m[1])
        if unit in ("%", "percent"):
            by = changed and not re.search(r"\bto\s*$", text[: m.start()])
            out.append((value, "%", 0.25 if by else 0.1))
        elif unit in ("times", "fold"):
            out.append((value, "times", 0.25))
        elif unit in ("C", "K"):
            out.append((value, unit, 0.1))
        else:
            out.append((value * (_PREFIX[unit[0]] if unit else 1.0), "", 0.1))
    return out


def _same(p: Result, q: Result) -> bool:
    a, b = p[0], q[0]
    if {p[1], q[1]} == {"C", "K"}:
        a, b = (x[0] + 273.15 * (x[1] == "C") for x in (p, q))
        return abs(a - b) <= 0.01 * max(a, b)
    if p[1] != q[1] and {p[1], q[1]} & {"%", "times"}:
        return False
    return abs(a - b) <= min(p[2], q[2]) * max(abs(a), abs(b)) + 1e-30


def _alike(a: Evidence, b: Evidence) -> bool:
    """Whether two statements worded alike also give the same results: every one of the
    statement with fewer stands in the other, within 10 % (a change within a quarter). "It rose"
    and "it rose by 8 %" agree as well."""
    few, many = sorted((_results(a.claim), _results(b.claim)), key=len)
    if not few:
        return all(kind == "times" or (kind == "%" and near > 0.1) for _, kind, near in many)
    return all(any(_same(p, q) for q in many) for p in few)


def answer(
    spec: ResearchSpec,
    figure: dict[str, Any] | None,
    claims: list[dict[str, Any]],
    evidence: list[Evidence],
    sources: dict[str, tuple[ResearchSourceRow, ResearchDocumentRow | None]],
    labels: dict[str, str],
) -> dict[str, Any]:
    ev = {e.id: e for e in evidence}
    points: list[dict[str, Any]] = []
    ask = figures.asked(spec)
    known: frozenset[str] = frozenset()
    for _, doc in sources.values():
        if ask is not None and doc is not None:
            known |= ask.learn(doc.text).aliases
    on_topic = _on_topic(spec, known)
    in_figure = {r["evidence_id"] for r in (figure or {}).get("rows", [])}
    for c in claims:
        items = [ev[i] for i in c["evidence_ids"] if i in ev]
        items = [e for e in items if e.source_id in labels and e.excerpt_quality == "complete"]
        if any(_FRONT.search(e.claim) for e in items[:1]):
            continue  # title, authors and addresses run together on a first page
        if items and _ANNOUNCED.search(items[0].claim):
            continue  # names the topic, says nothing about it
        same: list[Evidence] = []  # each agrees with every other: 8 % and 40 % both fit "it rose"
        for e in items:
            if all(_alike(s, e) for s in same):
                same.append(e)
        apart = {work_of(sources[e.source_id][0]) for e in items if e not in same}
        items = same
        if not items or items[0].id in in_figure or not on_topic(items[0].claim):
            continue
        works = {work_of(sources[e.source_id][0]) for e in items}
        background = all(e.source_relevance == "related_background" for e in items)
        if c["status"] == "contested":
            level, why = "low", "the sources disagree; both sides are listed in the report"
        elif len(works) >= 3:
            level, why = "high", f"{len(works)} independent sources say the same"
        elif len(works) == 2:
            level, why = "medium", "two independent sources say the same"
        else:
            level, why = "low", "one source"
        apart -= works
        if apart and c["status"] != "contested":
            level = "low" if len(works) < 3 else "medium"
            why += f", but {len(apart)} worded alike give{'s' * (len(apart) == 1)} other numbers"
        points.append(
            {
                "statement": items[0].claim,
                "claim_id": c["id"],
                "confidence": level,
                "why": why + ("; related, not directly about the question" if background else ""),
                "contested": c["status"] == "contested",
                "background": background,
                "hedged": items[0].evidence_type == "hypothesis",
                "citations": [
                    {
                        "label": labels[e.source_id],
                        "page": e.location.page,
                        "url": link(*sources[e.source_id], e.location.page),
                        "evidence_id": e.id,
                    }
                    for e in items[:5]
                ],
            }
        )
    order = {id(p): n for n, p in enumerate(points)}
    points.sort(key=lambda p: (p["background"], _ORDER[p["confidence"]], p["hedged"], order[id(p)]))
    fig = None
    if figure is not None:
        rows = [{**r, "label": labels.get(r["source_id"], "")} for r in figure["rows"]]
        names = {r["work"]: r["label"] for r in rows}
        fig = {
            **figure,
            "rows": [{k: v for k, v in r.items() if k != "work"} for r in rows],
            "apart": [
                {"label": names[a["work"]], **{k: v for k, v in a.items() if k != "work"}}
                for a in figure["apart"]
            ],
        }
    # one statement of each source first, so that no single paper fills the answer
    shown: list[dict[str, Any]] = []
    for most in (1, 2):
        for p in points:
            label = p["citations"][0]["label"]
            count = sum(s["citations"][0]["label"] == label for s in shown)
            if p not in shown and count < most and len(shown) < 6:
                shown.append(p)
    if fig is not None:
        text = f"{fig['text']}. Confidence {fig['confidence']}: {fig['why']}."
    elif shown:
        text = f"{len(shown)} statement(s) from {len(labels)} source(s); see their confidence."
    else:
        text = "The sources read do not answer the question."
    return {"text": text, "figure": fig, "points": shown, "searched_as": spec.english}


def plain_text(a: dict[str, Any]) -> str:
    """The answer for the chat: no table, a page behind each value."""
    out = [a["text"], ""]
    fig = a.get("figure") or {"rows": []}
    for r in [r for r in fig["rows"] if r["counted"]][:8]:
        about = ", ".join([*r["conditions"][:3], *(["calculated"] if r["computed"] else [])])
        page = f", p. {r['page']}" if r["page"] else ""
        value = figures.span(r["low"], r["high"], r["unit"])
        out.append(f"- {value}{f' ({about})' if about else ''} – {r['label']}{page} {r['url']}")
    if len(fig["rows"]) > 8:
        out.append("- more values are in the Research workspace")
    for p in a["points"][:3]:
        c = p["citations"][0]
        page = f", p. {c['page']}" if c["page"] else ""
        said = " ".join(p["statement"].split())[:300]
        out.append(f"- “{said}” – {c['label']}{page} {c['url']} (confidence {p['confidence']})")
    return "\n".join(out)


def lines(a: dict[str, Any]) -> list[str]:
    """The answer as Markdown."""

    def cite(label: str, page: int | None, url: str) -> str:
        name = label + (f", p. {page}" if page else "")
        to = re.sub(r"[()<>\[\]\s\\]", lambda m: f"%{ord(m[0]):02X}", url)
        return f"[[{name}]]({to})" if url else f"[{name}]"

    def plain(s: str) -> str:  # text of a source must not become markup
        return re.sub(r"([\\`*_\[\]<>|])", r"\\\1", " ".join(s.split()))

    out = ["## Answer", "", plain(a["text"]), ""]
    fig = a.get("figure")
    if fig:
        out += ["| Value | Conditions named | Source | Kind |", "|---|---|---|---|"]
        for r in fig["rows"][:30]:
            out.append(
                f"| {plain(r['written'])} | {plain(', '.join(r['conditions'])) or '–'} | "
                f"{cite(r['label'], r['page'], r['url'])} | "
                f"{'calculated' if r['computed'] else 'reported'}"
                f"{', modified material' if r['variant'] else ''}"
                f"{', with a reference to others' if r['cited'] else ''}"
                f"{'' if r['counted'] else ', not in the range above'} |"
            )
        for x in fig["apart"]:
            hint = "; perhaps a slip of units" if x["possible_unit_slip"] else ""
            out.append(f"- {x['label']} lies far from the others{hint}.")
        out += ["", plain(fig["note"]), ""]
    for p in a["points"]:
        cites = " ".join(cite(c["label"], c["page"], c["url"]) for c in p["citations"])
        out.append(
            f"- “{plain(p['statement'])}” {cites} (confidence {p['confidence']}: {p['why']})"
        )
    return [*out, ""]

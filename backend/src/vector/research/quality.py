"""Transparent source-quality assessment: named criteria with values and the basis for each,
and a qualitative tier from a documented rule. There is no numerical score, because no
evaluation method exists that would justify one. Source quality says nothing about whether a
particular claim is true: a good source can report a limited finding, and the report keeps
the two apart.

Tier rule:
* ``higher``: identified source, scholarly publication type that is not a preprint (canonical
  ``journal_article`` or ``conference_paper`` since Day 12.6, only with provider evidence), and
  a methods description found in the text;
* ``lower``: unknown identity, or a web page / unknown type without a methods description;
* ``moderate``: everything else (including preprints and user documents with methods).
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from vector.persistence.models import ResearchDocumentRow, ResearchSourceRow
from vector.research.text import has_any

METHOD_CUES = (
    "materials and methods",
    "methods",
    "methodology",
    "experimental section",
    "experimental setup",
    "study design",
    "المنهجية",
    "الطرق",
    "طريقة العمل",
)
REVIEW_CUES = (
    "review",
    "we review",
    "we summarize",
    "we summarise",
    "overview of",
    "literature",
    "مراجعة",
)
PRIMARY_CUES = (
    "we measured",
    "we found",
    "we report",
    "our results",
    "this study",
    "we performed",
    "we conducted",
    "أجرينا",
    "قمنا",
    "وجدنا",
)
REFERENCE_CUES = ("references", "bibliography", "works cited", "المراجع", "المصادر")
LIMIT_CUES = ("limitation", "limitations", "caveat", "محدودية", "قيود")
SCHOLARLY_TYPES = {
    "article",
    "journal-article",
    "review",
    "book-chapter",
    "proceedings-article",
    "dissertation",
    "report",
    "journal_article",
    "conference_paper",
}


def assess(source: ResearchSourceRow, doc: ResearchDocumentRow | None) -> dict[str, Any]:
    meta = source.body.get("provider_metadata") or {}
    text = doc.text if doc is not None else ""
    head = text[:20000]
    sections = (
        " ".join(str(s.get("title", "")) for s in (doc.body.get("sections") or []))
        if doc is not None
        else ""
    )
    crit: dict[str, dict[str, Any]] = {}

    if source.kind == "upload":
        crit["identity"] = {
            "value": "user-supplied file",
            "basis": "uploaded by the user; the original publisher is not verified",
        }
    else:
        host = urlsplit(source.body.get("final_url") or source.ref).hostname
        ident = meta.get("doi") or meta.get("provider_id")
        crit["identity"] = {
            "value": "identified" if (host or ident) else "unknown",
            "basis": f"host {host}" + (f"; identifier {ident}" if ident else "")
            if host
            else "no host or identifier",
        }
    work_type = meta.get("publication_type") or meta.get("work_type")
    if work_type and work_type != "unknown":
        ptype = str(work_type)
        basis = str(meta.get("publication_type_basis") or "provider_reported")
    elif doc is not None and doc.format in ("pdf", "docx"):
        ptype, basis = "document (type unknown)", f"{doc.format} file"
    elif source.kind == "upload":
        ptype, basis = "document (type unknown)", "uploaded file"
    else:
        ptype, basis = "web page (type unknown)", "retrieved as a web page"
    crit["publication_type"] = {"value": ptype, "basis": basis}

    review = has_any(head[:4000], REVIEW_CUES)
    primary = has_any(head, PRIMARY_CUES)
    crit["originality"] = {
        "value": "primary" if primary and not review else "secondary" if review else "unknown",
        "basis": ", ".join((primary or review)[:3]) or "no cue found",
    }
    methods = has_any(sections, METHOD_CUES) or has_any(head, METHOD_CUES)
    crit["methodology_available"] = {
        "value": "yes" if methods else "not found",
        "basis": f"cue: {methods[0]}"
        if methods
        else "no methods section or wording found in the extracted text",
    }
    date = meta.get("published") or (source.body.get("document_metadata") or {}).get("creationdate")
    crit["publication_date"] = {
        "value": str(date)[:40] if date else "unknown",
        "basis": "provider_reported"
        if meta.get("published")
        else "document metadata"
        if date
        else "not available",
    }
    refs = has_any(sections, REFERENCE_CUES) or has_any(text[-20000:], REFERENCE_CUES)
    crit["supporting_evidence"] = {
        "value": "cites references" if refs else "no reference list found",
        "basis": "reference section or heading" if refs else "searched the extracted text",
    }
    lim = has_any(text, LIMIT_CUES)
    crit["limitations_stated"] = {
        "value": "yes" if lim else "not found",
        "basis": "limitation wording in the text" if lim else "searched the extracted text",
    }
    crit["extraction"] = {
        "value": doc.status if doc is not None else "not acquired",
        "basis": "document extractor status",
    }
    crit["independent_corroboration"] = {
        "value": "not assessed yet",
        "basis": "set by the comparison stage",
    }
    scholarly = ptype in SCHOLARLY_TYPES
    if crit["identity"]["value"] == "unknown" or (ptype.startswith("web page") and not methods):
        tier = "lower"
    elif scholarly and methods and crit["identity"]["value"] == "identified":
        tier = "higher"
    else:
        tier = "moderate"
    return {
        "criteria": crit,
        "tier": tier,
        "tier_rule": "higher: identified + scholarly type (not preprint) + methods found; "
        "lower: unknown identity, or web page without methods; otherwise moderate",
        "note": "source quality is not claim truth",
    }

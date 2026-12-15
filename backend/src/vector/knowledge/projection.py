"""Research records -> knowledge-graph nodes and edges (pure: rows in, rows out)."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

from vector.persistence.models import (
    KnowledgeEdgeRow,
    KnowledgeNodeRow,
    ResearchEvidenceRow,
    ResearchItemRow,
    ResearchProjectRow,
    ResearchRunRow,
    ResearchSourceRow,
)

SHARED_KINDS = frozenset({"work", "concept"})
_ARXIV = re.compile(r"(?:arxiv\.org/(?:abs|pdf)/|arxiv:)(\d{4}\.\d{4,5})(?:v\d+)?", re.I)
_DOI = re.compile(r"\b(10\.\d{4,9}/[^\s\"<>]+)", re.I)


def node_id(kind: str, key: str) -> str:
    return f"kn_{hashlib.sha256(f'{kind}\x00{key}'.encode()).hexdigest()[:24]}"


def edge_id(src: str, dst: str, kind: str, origin: str) -> str:
    raw = f"{src}\x00{dst}\x00{kind}\x00{origin}".encode()
    return f"ke_{hashlib.sha256(raw).hexdigest()[:24]}"


def concept_key(term: str) -> str:
    return " ".join(term.casefold().split())[:200]


def work_key(source: ResearchSourceRow) -> tuple[str, str] | None:
    """The identity of the scholarly work a source is a copy of: DOI, then arXiv id, then the
    normalised URL. Uploads and project documents are not works (no shared identity)."""
    if source.kind not in ("scholarly", "web"):
        return None
    meta = source.body.get("provider_metadata") or {}
    doi = str(meta.get("doi") or "")
    m = _DOI.search(doi) or _DOI.search(source.ref)
    if m:
        doi_key = m.group(1).rstrip(".").lower()
        # arXiv's own DOIs (10.48550/arxiv.<id>) name the same work as its arXiv id
        ax = re.fullmatch(r"10\.48550/arxiv\.(\d{4}\.\d{4,5})(?:v\d+)?", doi_key)
        if ax:
            return f"arxiv:{ax.group(1)}", "arxiv DOI"
        return f"doi:{doi_key}", "doi"
    arx = str(meta.get("arxiv_id") or "")
    a = re.match(r"(\d{4}\.\d{4,5})", arx) or _ARXIV.search(source.ref)
    if a:
        return f"arxiv:{a.group(1)}", "arxiv id"
    parts = urlsplit(source.ref.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    host = parts.hostname.lower().removeprefix("www.")
    path = parts.path.rstrip("/")
    return f"url:{host}{path}{'?' + parts.query if parts.query else ''}"[:500], "normalised URL"


@dataclass
class Projection:
    nodes: list[KnowledgeNodeRow] = field(default_factory=list)
    shared: list[KnowledgeNodeRow] = field(default_factory=list)
    edges: list[KnowledgeEdgeRow] = field(default_factory=list)


def _clip(text: str, n: int = 160) -> str:
    t = " ".join(str(text).split())
    return t if len(t) <= n else t[: n - 1] + "…"


def project_research(
    research: ResearchProjectRow,
    run: ResearchRunRow | None,
    sources: Sequence[ResearchSourceRow],
    evidence: Sequence[ResearchEvidenceRow],
    claims: Sequence[ResearchItemRow],
    contradictions: Sequence[ResearchItemRow],
    hypotheses: Sequence[ResearchItemRow],
    now: datetime,
) -> Projection:
    """One research's records as a graph. ``run`` is the run whose evidence and analysis are
    projected (the latest finished run); sources belong to the research across runs."""
    origin = research.id
    out = Projection()
    seen: set[str] = set()

    def own(kind: str, key: str, label: str, ref: str, props: dict[str, Any]) -> str:
        nid = node_id(kind, key)
        if nid not in seen:
            seen.add(nid)
            out.nodes.append(
                KnowledgeNodeRow(
                    id=nid,
                    kind=kind,
                    key=key,
                    label=_clip(label) or kind,
                    origin=origin,
                    project_id=research.project_id,
                    record_ref=ref,
                    props=props,
                    created_at=now,
                    updated_at=now,
                )
            )
        return nid

    def shared(kind: str, key: str, label: str, props: dict[str, Any]) -> str:
        nid = node_id(kind, key)
        if nid not in seen:
            seen.add(nid)
            out.shared.append(
                KnowledgeNodeRow(
                    id=nid,
                    kind=kind,
                    key=key,
                    label=_clip(label) or key,
                    origin=None,
                    project_id=research.project_id,
                    record_ref=None,
                    props=props,
                    created_at=now,
                    updated_at=now,
                )
            )
        return nid

    def edge(src: str, dst: str, kind: str, basis: str) -> None:
        out.edges.append(
            KnowledgeEdgeRow(
                id=edge_id(src, dst, kind, origin),
                src=src,
                dst=dst,
                kind=kind,
                origin=origin,
                basis=basis,
                created_at=now,
            )
        )

    rnode = own(
        "research",
        research.id,
        research.question or research.title,
        f"research_project:{research.id}",
        {"status": research.status, "privacy": research.privacy},
    )
    # concepts the run's specification names
    concepts: dict[str, str] = {}
    for term in (run.spec or {}).get("concepts", []) if run is not None else []:
        if isinstance(term, str) and term.strip():
            cid = shared("concept", concept_key(term), term.strip(), {})
            concepts[concept_key(term)] = cid
            edge(rnode, cid, "about", "concept in the research specification")
    # sources and the works they are copies of
    snodes: dict[str, str] = {}
    for s in sources:
        meta = s.body.get("provider_metadata") or {}
        snodes[s.id] = own(
            "source",
            s.id,
            s.title or s.ref,
            f"research_source:{s.id}",
            {
                "status": s.status,
                "source_kind": s.kind,
                "provider": s.provider,
                "ref": s.ref,
                "trust": s.trust,
                **(
                    {"error": s.body["error"].get("code")}
                    if isinstance(s.body.get("error"), dict)
                    else {}
                ),
            },
        )
        edge(rnode, snodes[s.id], "has_source", f"source of the research ({s.status})")
        wk = work_key(s)
        if wk is not None:
            key, basis = wk
            wid = shared(
                "work",
                key,
                str(meta.get("title") or s.title or s.ref),
                {
                    k: meta[k]
                    for k in ("doi", "arxiv_id", "published", "venue", "authors")
                    if meta.get(k)
                },
            )
            edge(snodes[s.id], wid, "copy_of", f"same work by {basis}")
    if run is None:
        return out
    # evidence
    enodes: dict[str, str] = {}
    for e in evidence:
        if e.source_id not in snodes:
            continue
        text = str(e.body.get("excerpt") or e.body.get("claim") or "")
        enodes[e.id] = own(
            "evidence",
            e.id,
            text,
            f"research_evidence:{e.id}",
            {
                "evidence_type": e.evidence_type,
                "verification": e.verification_status,
                "run_id": e.run_id,
                "location": e.body.get("location"),
            },
        )
        edge(
            enodes[e.id],
            snodes[e.source_id],
            "from_source",
            "evidence excerpt taken from the source",
        )
        low = " ".join(text.casefold().split())
        for key, cid in concepts.items():
            if key and key in low:
                edge(enodes[e.id], cid, "mentions", f"excerpt contains the concept term '{key}'")
    for c in claims:
        b = c.body
        cid = own(
            "claim",
            c.id,
            str(b.get("statement") or ""),
            f"research_claim:{c.id}",
            {"status": c.status},
        )
        edge(rnode, cid, "states", "claim grouped by the research")
        for eid in b.get("evidence_ids") or []:
            if eid in enodes:
                edge(cid, enodes[eid], "supported_by", "evidence item grouped under the claim")
    for x in contradictions:
        b = x.body
        xid = own(
            "contradiction",
            x.id,
            "; ".join(b.get("possible_explanations") or []) or "contradiction",
            f"research_contradiction:{x.id}",
            {"status": x.status, "direction": b.get("direction")},
        )
        edge(rnode, xid, "states", "contradiction recorded by the research")
        for side in ("evidence_a", "evidence_b"):
            if b.get(side) in enodes:
                edge(xid, enodes[b[side]], "between", f"{side} of the contradiction")
    for h in hypotheses:
        b = h.body
        hid = own(
            "hypothesis",
            h.id,
            str(b.get("statement") or ""),
            f"research_hypothesis:{h.id}",
            {"status": h.status, "label": b.get("label"), "basis": b.get("basis")},
        )
        edge(rnode, hid, "states", "hypothesis generated by the research (not a finding)")
        for eid in b.get("supporting_observations") or []:
            if eid in enodes:
                edge(hid, enodes[eid], "based_on", "observation the hypothesis starts from")
    return out

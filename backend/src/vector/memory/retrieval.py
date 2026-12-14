"""Unified memory retrieval: exact, keyword, metadata, project-scoped, recency, importance
and source-aware, over one interface (``MemoryQuery``).

Implemented in V0: lexical + metadata retrieval. Candidate rows are selected in SQL by
status, category, kind, epistemic status, project scope and source; they are scored in
Python with a BM25-style term weight, plus small bonuses for importance, recency,
epistemic strength and one-hop concept links. Every result carries the reasons it was
returned.

Semantic similarity (optional): when a local embedding model is configured
(``vector.memory.embeddings`` + ``SqliteVectorIndex``), text queries are hybrid. The scoped,
visible rows are scored by cosine similarity too; a similarity above ``semantic_floor`` adds a
bonus and lets a paraphrase match without a shared term (reason: "semantic similarity 0.87").
Scope rules are applied before any similarity is computed, so semantic search can never reach a
memory that lexical search could not. Without a model, ``capabilities()`` reports it as
unavailable and no score ever claims semantic similarity.

Scope rules (applied to every query, they cannot be switched off by a caller):
* a project's memories are visible only in that project's scope; ``project_id=None`` sees
  only global memories;
* short-term memories are visible only inside their own conversation;
* deleted, rejected, expired, superseded and archived memories are not returned unless the
  status filter asks for them explicitly (management views only, never model context).
"""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any

from vector.memory.models import PRIVACY_ORDER, MemoryQuery, Retrieved
from vector.memory.text import canonical, terms
from vector.memory.vector_index import NoEmbeddings, VectorIndex
from vector.persistence.models import MemoryRecord
from vector.persistence.ports import MemoryRepository

EPISTEMIC_WEIGHT = {
    "user_confirmed": 1.0,
    "user_stated": 0.9,
    "system_record": 0.8,
    "temporary_context": 0.7,
    "inference": 0.5,
    "model_claim": 0.4,
    "hypothesis": 0.3,
}
SCAN_LIMIT = 5000  # V0 scans the scoped rows; fine for a personal store, see docs/memory.md
SEMANTIC_FLOOR = (
    0.80  # e5 cosine of unrelated text is ~0.70-0.80; chosen by scripts/memory/eval_semantic.py
)
SEMANTIC_WEIGHT = 3.0  # a near-paraphrase is worth about one rare shared term


class Retriever:
    def __init__(
        self, index: VectorIndex | None = None, *, semantic_floor: float = SEMANTIC_FLOOR
    ) -> None:
        self.index: VectorIndex = index or NoEmbeddings()
        self.semantic_floor = semantic_floor
        self.last_semantic_error: str | None = None

    def capabilities(self) -> dict[str, Any]:
        return {
            "exact": "available",
            "keyword": "available (lexical, Arabic/English normalisation)",
            "metadata_filter": "available",
            "project_scoped": "available",
            "recency": "available",
            "importance": "available",
            "source_aware": "available",
            "semantic_vector": self.index.status,
        }

    def search(self, repo: MemoryRepository, q: MemoryQuery, *, now: datetime) -> list[Retrieved]:
        projects: list[str | None] = [q.project_id] if q.project_only else [None]
        if q.project_id is not None and not q.project_only:
            projects.append(q.project_id)
        rows = repo.find(
            statuses=q.statuses,
            categories=q.categories,
            kinds=q.kinds,
            epistemic=q.epistemic,
            projects=projects,
            source_kind=q.source_kind,
            source_message_id=q.source_message_id,
            limit=SCAN_LIMIT,
        )
        visible = [r for r in rows if self._visible(r, q, now)]
        if q.ids is not None:
            wanted = set(q.ids)
            visible = [r for r in visible if r.id in wanted]
        if q.mode == "exact" and q.text:
            phrase = canonical(q.text)
            hits = [r for r in visible if phrase and phrase in canonical(r.content)]
            return [self._item(r, 10.0, ["exact phrase match"]) for r in hits][: q.limit]
        if q.mode == "recent" or (not q.text and q.mode != "important"):
            ordered = sorted(visible, key=lambda r: r.updated_at, reverse=True)
            return [self._item(r, 0.0, ["most recent"]) for r in ordered][: q.limit]
        if q.mode == "important":
            ordered = sorted(visible, key=lambda r: (r.importance, r.updated_at), reverse=True)
            return [
                self._item(r, float(r.importance), [f"importance {r.importance}"]) for r in ordered
            ][: q.limit]
        return self._keyword(repo, visible, q, now)

    # ---- internals -------------------------------------------------------------------

    @staticmethod
    def _visible(r: MemoryRecord, q: MemoryQuery, now: datetime) -> bool:
        if r.project_id is not None and r.project_id != q.project_id:
            return False  # strict project isolation
        if r.category == "short_term" and (
            q.conversation_id is None or r.conversation_id != q.conversation_id
        ):
            return False
        if r.expires_at is not None and r.expires_at <= now:
            return False
        if PRIVACY_ORDER.get(r.privacy, 2) > PRIVACY_ORDER[q.max_privacy]:
            return False
        if r.importance < q.min_importance:
            return False
        if q.created_after is not None and r.created_at < q.created_after:
            return False
        return bool(r.content)

    def _keyword(
        self, repo: MemoryRepository, rows: list[MemoryRecord], q: MemoryQuery, now: datetime
    ) -> list[Retrieved]:
        query_terms = terms(q.text or "")
        if not query_terms:
            return []
        docs = {r.id: r.terms.split() for r in rows}
        n = max(1, len(rows))
        df = {t: sum(1 for d in docs.values() if t in d) for t in query_terms}
        avg_len = sum(len(d) for d in docs.values()) / n or 1.0
        sims = self._semantic(q.text or "", rows)
        floor = self.semantic_floor
        scored: list[tuple[float, MemoryRecord, list[str]]] = []
        for r in rows:
            d = docs[r.id]
            matched = [t for t in query_terms if t in d]
            sim = sims.get(r.id)
            semantic = max(0.0, (sim - floor) / (1 - floor)) if sim is not None else 0.0
            if not matched and not semantic and q.require_match:
                continue
            lexical = 0.0
            for t in matched:
                idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
                lexical += idf * 2.2 / (1 + 1.2 * (0.25 + 0.75 * len(d) / avg_len))
            age_days = max(0.0, (now - r.updated_at).total_seconds() / 86400)
            score = (
                lexical
                + 0.15 * r.importance
                + 0.3 * math.exp(-age_days / 30)
                + 0.5 * EPISTEMIC_WEIGHT.get(r.epistemic, 0.3)
            )
            score += SEMANTIC_WEIGHT * semantic
            reasons = [f"matched terms: {', '.join(matched)}"] if matched else []
            if semantic:
                reasons.append(f"semantic similarity {sim:.2f}")
            reasons.append(f"importance {r.importance}")
            if age_days < 1:
                reasons.append("recent")
            scored.append((score, r, reasons))
        # one-hop concept links: a linked semantic memory of a strong hit gets a small boost
        top_ids = {r.id for s, r, _ in sorted(scored, key=lambda x: -x[0])[:3]}
        boosted: dict[str, str] = {}
        for mid in top_ids:
            for link in repo.links(mid):
                other = link.to_id if link.from_id == mid else link.from_id
                if link.relation in ("about_concept", "related_to"):
                    boosted[other] = mid
        rescored = []
        for score, r, reasons in scored:
            if r.id in boosted:
                score += 0.5
                reasons.append(f"linked concept of {boosted[r.id][:8]}")
            rescored.append((score, r, reasons))
        rescored.sort(key=lambda x: (-x[0], -x[1].updated_at.timestamp(), x[1].id))
        return [self._item(r, s, why) for s, r, why in rescored][: q.limit]

    def _semantic(self, text: str, rows: list[MemoryRecord]) -> dict[str, float]:
        """Similarities for already-scoped rows; any failure leaves retrieval lexical and is
        recorded (never raised into the chat path)."""
        if not self.index.available or not text.strip() or not rows:
            return {}
        try:
            sims = self.index.similarities(text, [(r.id, r.digest, r.content) for r in rows])
        except Exception as exc:  # the model is optional; lexical retrieval must still work
            self.last_semantic_error = f"{type(exc).__name__}: {exc}"[:200]
            return {}
        self.last_semantic_error = None
        return sims

    @staticmethod
    def _item(r: MemoryRecord, score: float, reasons: list[str]) -> Retrieved:
        return Retrieved(
            id=r.id,
            category=r.category,
            kind=r.kind,
            content=r.content,
            epistemic=r.epistemic,
            privacy=r.privacy,
            importance=r.importance,
            project_id=r.project_id,
            score=round(score, 4),
            reasons=[f"{r.category}/{r.kind}", *reasons],
            updated_at=r.updated_at,
            record=r.model_dump(mode="json"),
        )

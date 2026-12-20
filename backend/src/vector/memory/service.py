"""Memory management service: ingestion, retrieval for context and user-controlled
management (inspect, search, sources, update, archive, delete, project clear, conflict and
candidate review). All writes are transactional (``BEGIN IMMEDIATE``), so concurrent
observers serialise and deduplication cannot race.

Deletion vs. sources: deleting a *memory* wipes its content, value, search terms, version
snapshots and source quotes, keeps a content-free tombstone (id, digest, status, audit
history) so the same text is not re-learned automatically, and never touches the original
conversation message. Deleting a *conversation message* (or a project) is a separate
operation: the memory then loses its source reference (``ON DELETE SET NULL``), or - for
a deleted project - the project's memories are removed with it (``ON DELETE CASCADE``).
"""

from __future__ import annotations

import builtins
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from vector.memory.classification import Situation, category_of, classify
from vector.memory.conflicts import RESOLUTIONS, decide
from vector.memory.dedup import duplicate_of, same_scope, similar_to, tombstoned
from vector.memory.extraction import (
    MISSION_RULE,
    computation_candidates,
    concept_candidates,
    discovery_candidates,
    engineering_candidates,
    extract_user,
    mission_candidates,
    mission_subject,
    objective_candidate,
    plan_result_candidates,
    programming_candidates,
    research_candidates,
    task_outcome_candidates,
)
from vector.memory.models import (
    PRIVACY_ORDER,
    USER_EPISTEMIC,
    Candidate,
    MemoryQuery,
    Retrieved,
    SourceRef,
    strictest,
)
from vector.memory.retrieval import SEMANTIC_FLOOR, Retriever
from vector.memory.secrets import secret_reasons
from vector.memory.text import digest, language, term_string, terms
from vector.memory.vector_index import VectorIndex
from vector.persistence.models import (
    MemoryAccessRow,
    MemoryConflictRecord,
    MemoryLinkRow,
    MemoryRecord,
    MemorySourceRow,
    MemoryVersionRow,
)
from vector.persistence.ports import Store, UnitOfWork

SYSTEM_ACTOR = "system:memory"
EPISTEMIC_RANK = {
    "hypothesis": 0,
    "model_claim": 1,
    "inference": 1,
    "temporary_context": 2,
    "system_record": 3,
    "user_stated": 4,
    "user_confirmed": 5,
}
MAX_STANDING = 3


class MemoryServiceError(Exception):
    def __init__(self, code: str, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


@dataclass
class ObserveReport:
    created: list[str] = field(default_factory=list)
    candidates: list[str] = field(default_factory=list)
    reinforced: list[str] = field(default_factory=list)
    superseded: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    grouped: list[str] = field(default_factory=list)
    skipped: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {k: v for k, v in self.__dict__.items()}


def _snapshot(r: MemoryRecord) -> dict[str, Any]:
    return {
        "content": r.content,
        "value": r.value,
        "status": r.status,
        "category": r.category,
        "kind": r.kind,
        "importance": r.importance,
        "privacy": r.privacy,
        "epistemic": r.epistemic,
        "superseded_by": r.superseded_by,
    }


def require_user(actor: str) -> None:
    """Only an authenticated user may change memory; model output never can."""
    if not actor.startswith("user:"):
        raise MemoryServiceError("forbidden", "memory can only be changed by the user", 403)


# statuses whose content may be retrieved, so whose vectors are kept (never deleted or rejected)
INDEXED = ("active", "candidate", "archived", "superseded", "expired")


class MemoryService:
    def __init__(
        self,
        store: Store,
        *,
        clock: Callable[[], datetime] | None = None,
        index: VectorIndex | None = None,
        semantic_floor: float = SEMANTIC_FLOOR,
    ) -> None:
        self.store = store
        self._clock = clock or (lambda: datetime.now(UTC))
        self.retriever = Retriever(index, semantic_floor=semantic_floor)

    def sync_index(self, *, embed: bool = True) -> dict[str, int]:
        """Bring the vector index in line with the store: drop vectors of memories that are no
        longer retrievable (deleted, rejected, emptied) and, with ``embed``, embed the rest.
        Safe to run at start-up in the background; a no-op without an embedding model."""
        index = self.retriever.index
        if not index.available:
            return {"kept": 0, "pruned": 0, "embedded": 0}
        live: list[tuple[str, str, str]] = []
        with self.store.transaction() as uow:
            offset = 0
            while True:
                page = uow.memory.find(statuses=list(INDEXED), limit=500, offset=offset)
                live.extend((r.id, r.digest, r.content) for r in page if r.content)
                if len(page) < 500:
                    break
                offset += 500
        pruned = index.prune(m for m, _, _ in live)
        embedded = 0
        if embed:
            for start in range(0, len(live), 128):
                embedded += index.ensure(live[start : start + 128])
        return {"kept": len(live), "pruned": pruned, "embedded": embedded}

    def capabilities(self) -> dict[str, Any]:
        return {
            "categories": ["short_term", "long_term", "project", "semantic", "episodic"],
            "retrieval": self.retriever.capabilities(),
            "extraction": "rule-based (Arabic and English); no model is used to extract",
        }

    # ---- ingestion -------------------------------------------------------------------

    def observe_message(self, text: str, src: SourceRef) -> ObserveReport:
        report = ObserveReport()
        cands = extract_user(text, in_project=src.project_id is not None)
        # A message that states nothing memorable is a request: its objective becomes
        # short-term context. Statements are remembered as themselves instead.
        objective = None if cands else objective_candidate(text)
        if objective is not None:
            cands.append(objective)
        with self.store.transaction() as uow:
            for c in cands:
                self._ingest(uow, c, src, report, actor=SYSTEM_ACTOR)
        return report

    def observe_task(
        self,
        src: SourceRef,
        *,
        objective: str,
        mode: str,
        state: str,
        error_code: str | None = None,
        conclusion: str | None = None,
        conclusion_status: str | None = None,
        plan_title: str | None = None,
        plan_status: str | None = None,
        refs: dict[str, str] | None = None,
    ) -> ObserveReport:
        """Episodic records of a Core task. ``refs`` (for example the reasoning record that
        produced a conclusion) go into every record's provenance, so the full analysis can be
        found from the memory and Core context can say where a result came from."""
        report = ObserveReport()
        cands = task_outcome_candidates(
            objective=objective,
            mode=mode,
            state=state,
            error_code=error_code,
            conclusion=conclusion,
            conclusion_status=conclusion_status,
            plan_title=plan_title,
            plan_status=plan_status,
        )
        if refs:
            cands = [c.model_copy(update={"refs": {**c.refs, **refs}}) for c in cands]
        with self.store.transaction() as uow:
            for c in cands:
                self._ingest(uow, c, src, report, actor=SYSTEM_ACTOR)
        return report

    def observe_research(
        self,
        src: SourceRef,
        *,
        question: str,
        outcome: str,
        findings: Sequence[str] = (),
        hypotheses: Sequence[str] = (),
    ) -> ObserveReport:
        """Store a research outcome for its project (system record) and its findings and
        hypotheses as candidates the user must confirm."""
        report = ObserveReport()
        cands = research_candidates(
            question=question,
            outcome=outcome,
            findings=findings,
            hypotheses=hypotheses,
            privacy=src.privacy,
        )
        with self.store.transaction() as uow:
            for c in cands:
                self._ingest(uow, c, src, report, actor=SYSTEM_ACTOR)
        return report

    def observe_engineering(
        self,
        src: SourceRef,
        *,
        name: str,
        refs: dict[str, str],
        summary: str,
        conclusions: Sequence[str] = (),
    ) -> ObserveReport:
        """Reference an engineering analysis from project memory: a system record of the
        analysis (with its ids in provenance) and its conclusions as *candidates*. A model
        analysis is never turned into a confirmed fact; only the user can confirm one."""
        report = ObserveReport()
        cands = engineering_candidates(
            name=name, refs=refs, summary=summary, conclusions=conclusions, privacy=src.privacy
        )
        with self.store.transaction() as uow:
            for c in cands:
                self._ingest(uow, c, src, report, actor=SYSTEM_ACTOR)
        return report

    def observe_computation(
        self, src: SourceRef, *, kind: str, name: str, refs: dict[str, str], summary: str
    ) -> ObserveReport:
        """Reference a scientific computation or simulation from project memory (a system
        record with the computation id in provenance; the record itself stays in
        ``computation``)."""
        report = ObserveReport()
        cands = computation_candidates(
            kind=kind, name=name, refs=refs, summary=summary, privacy=src.privacy
        )
        with self.store.transaction() as uow:
            for c in cands:
                self._ingest(uow, c, src, report, actor=SYSTEM_ACTOR)
        return report

    def observe_concept(
        self, src: SourceRef, *, name: str, refs: dict[str, str], summary: str
    ) -> ObserveReport:
        """Reference a concept investigation from project memory (a system record with the
        concept id in provenance; the investigation itself stays in ``concept_project``)."""
        report = ObserveReport()
        with self.store.transaction() as uow:
            for c in concept_candidates(name=name, refs=refs, summary=summary, privacy=src.privacy):
                self._ingest(uow, c, src, report, actor=SYSTEM_ACTOR)
        return report

    def prior_missions(
        self, values: Sequence[str], objective: str, *, limit: int = 3
    ) -> builtins.list[MemoryRecord]:
        """Active records of earlier runs of the same mission (same stated values and
        objective, the key ``observe_mission`` files them under), newest first. Only records
        the user has not deleted or rejected; candidates are not offered as knowledge."""
        subject = mission_subject(values, objective)
        with self.store.read() as uow:
            rows = uow.memory.find(subject=subject, limit=50)
        active = [r for r in rows if r.status == "active"]
        active.sort(key=lambda r: r.updated_at, reverse=True)
        return active[:limit]

    def observe_mission(
        self,
        src: SourceRef,
        *,
        mission_id: str,
        title: str,
        objective: str,
        status: str,
        values: Sequence[str],
        results: Sequence[str],
    ) -> ObserveReport:
        """Keep a finished mission as an episodic system record (mission id in provenance);
        only stated values and results that passed their checks are kept.

        Lifecycle: the record's subject is the mission's canonical key (stated values +
        objective, see ``extraction.mission_key``). Running the same mission again with the
        same outcome status reinforces the existing record: one more source row (quoting the
        new mission id) and the id appended to ``provenance.references.missions``. A different
        outcome status creates a new record that supersedes the older one, which stays
        inspectable. Observing the same mission id twice changes nothing."""
        report = ObserveReport()
        cands = mission_candidates(
            mission_id=mission_id,
            title=title,
            objective=objective,
            status=status,
            values=values,
            results=results,
            privacy=src.privacy,
        )
        with self.store.transaction() as uow:
            for c in cands:
                if self._mission_seen(uow, c, mission_id):
                    report.skipped.append(
                        {
                            "rule": c.rule,
                            "kind": c.kind,
                            "reasons": [f"mission {mission_id} is already recorded"],
                        }
                    )
                    continue
                before = len(report.reinforced)
                self._ingest(uow, c, src, report, actor=SYSTEM_ACTOR)
                for rid in report.reinforced[before:]:
                    self._add_mission_ref(uow, rid, mission_id)
        return report

    def observe_plan_result(
        self,
        src: SourceRef,
        *,
        run_id: str,
        objective: str,
        answer: str,
        results: Sequence[str],
    ) -> ObserveReport:
        """Keep a verified plan result as an episodic system record (plan run id in
        provenance). The same objective verified again reinforces the record; recording the
        same run twice changes nothing."""
        report = ObserveReport()
        with self.store.transaction() as uow:
            for c in plan_result_candidates(
                run_id=run_id,
                objective=objective,
                answer=answer,
                results=results,
                privacy=src.privacy,
            ):
                if any(
                    (r.provenance.get("references") or {}).get("plan_run") == run_id
                    for r in uow.memory.find(subject=c.subject, limit=50)
                ):
                    report.skipped.append(
                        {"rule": c.rule, "kind": c.kind, "reasons": [f"{run_id} is recorded"]}
                    )
                    continue
                self._ingest(uow, c, src, report, actor=SYSTEM_ACTOR)
        return report

    @staticmethod
    def _mission_ids(r: MemoryRecord) -> builtins.list[str]:
        refs = r.provenance.get("references") or {}
        ids = builtins.list(r.provenance.get("missions") or [])
        first = refs.get("mission")
        return ids if first in ids or first is None else [first, *ids]

    def _mission_seen(self, uow: UnitOfWork, c: Candidate, mission_id: str) -> bool:
        if not c.subject:
            return False
        rows = uow.memory.find(subject=c.subject, limit=2000)
        return any(r.status != "deleted" and mission_id in self._mission_ids(r) for r in rows)

    def _add_mission_ref(self, uow: UnitOfWork, memory_id: str, mission_id: str) -> None:
        r = uow.memory.get(memory_id)
        if r is None or r.provenance.get("rule") != MISSION_RULE:
            return
        ids = self._mission_ids(r)
        if mission_id in ids:
            return
        self._write(
            uow,
            r,
            {"provenance": {**r.provenance, "missions": [*ids, mission_id]}},
            "reinforced",
            SYSTEM_ACTOR,
            f"mission {mission_id} repeated with the same outcome",
        )

    def observe_programming(
        self,
        src: SourceRef,
        *,
        kind: str,
        name: str,
        refs: dict[str, str],
        summary: str,
        items: Sequence[tuple[str, str]] = (),
    ) -> ObserveReport:
        """Reference a programming record from project memory: a system record (ids in
        provenance) and its findings as *candidates* only the user can confirm."""
        report = ObserveReport()
        cands = programming_candidates(
            kind=kind, name=name, refs=refs, summary=summary, items=items, privacy=src.privacy
        )
        with self.store.transaction() as uow:
            for c in cands:
                self._ingest(uow, c, src, report, actor=SYSTEM_ACTOR)
        return report

    def observe_discovery(
        self,
        src: SourceRef,
        *,
        name: str,
        refs: dict[str, str],
        summary: str,
        hypotheses: Sequence[str] = (),
    ) -> ObserveReport:
        """Reference a discovery project from project memory: a system record (ids in
        provenance) and hypotheses as *candidates* (epistemic ``hypothesis``)."""
        report = ObserveReport()
        cands = discovery_candidates(
            name=name, refs=refs, summary=summary, hypotheses=hypotheses, privacy=src.privacy
        )
        with self.store.transaction() as uow:
            for c in cands:
                self._ingest(uow, c, src, report, actor=SYSTEM_ACTOR)
        return report

    def referencing(
        self,
        key: str,
        value: str,
        *,
        project_id: str | None = None,
        statuses: Sequence[str] = ("active", "candidate", "archived", "rejected", "deleted"),
    ) -> builtins.list[MemoryRecord]:
        """Memories whose provenance refers to a record (e.g. ``engineering_analysis``), in
        the given project scope. Deleted and rejected ones are tombstones without content."""
        out: builtins.list[MemoryRecord] = []
        offset = 0
        while True:
            page = self.list(statuses=statuses, project_id=project_id, limit=200, offset=offset)
            out += [r for r in page if (r.provenance.get("references") or {}).get(key) == value]
            if len(page) < 200 or offset >= 10_000:
                return out
            offset += 200

    def remember(
        self,
        content: str,
        *,
        actor: str,
        kind: str = "explicit_memory",
        project_id: str | None = None,
        privacy: str = "personal",
        importance: int = 4,
        subject: str | None = None,
        value: str | None = None,
    ) -> ObserveReport:
        """A memory the user adds directly (management API): user-confirmed."""
        require_user(actor)
        if category_of(kind) is None:
            raise MemoryServiceError("invalid_kind", f"unknown memory kind {kind!r}")
        if privacy not in PRIVACY_ORDER:
            raise MemoryServiceError("invalid_privacy", f"unknown privacy {privacy!r}")
        why = secret_reasons(content)
        if why:
            raise MemoryServiceError("secret_rejected", "not stored: " + "; ".join(why), 422)
        cand = Candidate(
            kind=kind,
            content=content.strip()[:500],
            subject=subject,
            value=value,
            epistemic="user_confirmed",
            importance=max(1, min(5, importance)),
            privacy=privacy,
            rule="user_api",
            quote=content.strip()[:500],
            update_cue=True,
            language=language(content),
        )
        report = ObserveReport()
        src = SourceRef(source_kind="user_api", project_id=project_id, privacy="public")
        with self.store.transaction() as uow:
            if project_id is not None and uow.projects.get(project_id) is None:
                raise MemoryServiceError("not_found", "project not found", 404)
            self._ingest(uow, cand, src, report, actor=actor)
        return report

    def _ingest(
        self, uow: UnitOfWork, c: Candidate, src: SourceRef, report: ObserveReport, *, actor: str
    ) -> None:
        d = classify(c, Situation(src.project_id, src.conversation_id))
        if not d.remember or d.category is None:
            report.skipped.append({"rule": c.rule, "kind": c.kind, "reasons": d.reasons})
            return
        repo = uow.memory
        now = self._clock()
        project_id = src.project_id if d.project_scoped else None
        conv = src.conversation_id
        dg = digest(f"{c.subject}={c.value}" if c.subject and c.value else c.content)
        if src.source_kind != "user_api" and tombstoned(
            repo, digest=dg, category=d.category, project_id=project_id
        ):
            report.skipped.append(
                {
                    "rule": c.rule,
                    "kind": c.kind,
                    "reasons": ["the user deleted or rejected this memory before; not re-learned"],
                }
            )
            return
        dup = duplicate_of(
            repo, digest=dg, category=d.category, project_id=project_id, conversation_id=conv
        )
        if dup is not None:
            self._reinforce(uow, dup, c, src, d.status, now, actor, report)
            return
        supersede: list[MemoryRecord] = []
        conflicting: list[MemoryRecord] = []
        if c.subject:
            for e in same_scope(
                repo,
                category=d.category,
                project_id=project_id,
                conversation_id=conv,
                statuses=("active", "candidate"),
                subject=c.subject,
            ):
                verdict = decide(c, e)
                if verdict == "same":
                    self._reinforce(uow, e, c, src, d.status, now, actor, report)
                    return
                (
                    supersede if verdict == "supersede" and d.status == "active" else conflicting
                ).append(e)
        mid = str(uuid.uuid4())
        expires = now + timedelta(hours=d.ttl_hours) if d.ttl_hours else None
        record = MemoryRecord(
            id=mid,
            category=d.category,
            kind=c.kind,
            content=c.content,
            terms=term_string(c.content),
            digest=dg,
            subject=c.subject,
            value=c.value,
            epistemic=c.epistemic,
            confidence=d.confidence,
            status=d.status,
            importance=c.importance,
            privacy=strictest(c.privacy, src.privacy),
            project_id=project_id,
            conversation_id=conv,
            source_message_id=src.message_id,
            source_task_id=src.task_id,
            source_kind=src.source_kind,
            provenance={
                "rule": c.rule,
                "language": c.language,
                "classification": d.reasons,
                "persistence": d.persistence,
                "update_cue": c.update_cue,
                "extracted_by": "rules" if src.source_kind != "user_api" else "user",
                **({"references": dict(c.refs)} if c.refs else {}),
            },
            expiration=d.expiration,
            expires_at=expires,
            created_at=now,
            updated_at=now,
            last_seen_at=now,
        )
        sim = similar_to(
            repo,
            term_set=set(terms(c.content)),
            category=d.category,
            project_id=project_id,
            conversation_id=conv,
        )
        if sim is not None:
            record = record.model_copy(update={"group_id": sim.group_id or sim.id})
        repo.insert(record)
        repo.add_version(
            MemoryVersionRow(
                memory_id=mid,
                version=1,
                change="created",
                actor=actor,
                reason="; ".join(d.reasons)[:500],
                snapshot=_snapshot(record),
                created_at=now,
            )
        )
        repo.add_source(
            MemorySourceRow(
                memory_id=mid,
                seq=1,
                source_kind=src.source_kind,
                conversation_id=src.conversation_id,
                message_id=src.message_id,
                task_id=src.task_id,
                quote=c.quote,
                created_at=now,
            )
        )
        (report.created if d.status == "active" else report.candidates).append(mid)
        if sim is not None:
            if sim.group_id is None:
                self._write(uow, sim, {"group_id": sim.id}, "grouped", actor, f"similar to {mid}")
            repo.add_link(
                MemoryLinkRow(from_id=mid, to_id=sim.id, relation="similar_to", created_at=now)
            )
            report.grouped.append(mid)
        for stale in supersede:
            old = repo.get(stale.id) or stale  # grouping above may have written it already
            self._write(
                uow,
                old,
                {"status": "superseded", "superseded_by": mid},
                "superseded",
                actor,
                (
                    f"replaced by {mid} (newer mission outcome)"
                    if c.rule == MISSION_RULE
                    else f"replaced by {mid} (explicit update)"
                ),
            )
            repo.add_link(
                MemoryLinkRow(from_id=mid, to_id=old.id, relation="supersedes", created_at=now)
            )
            report.superseded.append(old.id)
            for cf in repo.conflicts(status="unresolved", memory_id=old.id):
                repo.update_conflict(
                    cf.model_copy(
                        update={
                            "status": "resolved",
                            "note": f"{cf.note}; closed: superseded by an explicit update {mid}",
                            "resolved_at": now,
                            "resolved_by": actor,
                        }
                    )
                )
        for other in conflicting:
            cid = str(uuid.uuid4())
            repo.add_conflict(
                MemoryConflictRecord(
                    id=cid,
                    memory_a=other.id,
                    memory_b=mid,
                    subject=c.subject or "",
                    status="unresolved",
                    note=f"different values for {c.subject}: {other.value!r} vs {c.value!r}",
                    created_at=now,
                )
            )
            repo.add_link(
                MemoryLinkRow(
                    from_id=mid, to_id=other.id, relation="conflicts_with", created_at=now
                )
            )
            report.conflicts.append(cid)
        self._link_concepts(uow, record, c, now)
        if record.status == "active":
            self.retriever.index.upsert(mid, record.content)

    def _link_concepts(self, uow: UnitOfWork, r: MemoryRecord, c: Candidate, now: datetime) -> None:
        """Concept linking: a memory that mentions a defined concept links to its definition;
        a relation links the concepts it names."""
        mine = set(r.terms.split())
        defs = uow.memory.find(
            statuses=["active"],
            categories=["semantic"],
            kinds=["definition"],
            projects=[None, r.project_id] if r.project_id else [None],
            limit=500,
        )
        names = {" ".join(terms(n)[:4]) for n in c.link_to}
        for d in defs:
            if d.id == r.id or not d.subject:
                continue
            key = d.subject.split(":", 1)[1]
            key_terms = set(key.split())
            if key in names or (key_terms and key_terms <= mine and r.kind != "definition"):
                uow.memory.add_link(
                    MemoryLinkRow(
                        from_id=r.id, to_id=d.id, relation="about_concept", created_at=now
                    )
                )

    def _reinforce(
        self,
        uow: UnitOfWork,
        existing: MemoryRecord,
        c: Candidate,
        src: SourceRef,
        status: str,
        now: datetime,
        actor: str,
        report: ObserveReport,
    ) -> None:
        sources = uow.memory.sources(existing.id)
        if src.message_id and any(s.message_id == src.message_id for s in sources):
            report.skipped.append(
                {"rule": c.rule, "kind": c.kind, "reasons": ["already recorded from this message"]}
            )
            return
        uow.memory.add_source(
            MemorySourceRow(
                memory_id=existing.id,
                seq=len(sources) + 1,
                source_kind=src.source_kind,
                conversation_id=src.conversation_id,
                message_id=src.message_id,
                task_id=src.task_id,
                quote=c.quote,
                created_at=now,
            )
        )
        changes: dict[str, Any] = {"seen_count": existing.seen_count + 1, "last_seen_at": now}
        reason = "seen again"
        if EPISTEMIC_RANK.get(c.epistemic, 0) > EPISTEMIC_RANK.get(existing.epistemic, 0):
            changes["epistemic"] = c.epistemic
            reason = f"seen again; now {c.epistemic.replace('_', ' ')}"
            if (
                existing.status == "candidate"
                and status == "active"
                and c.epistemic in USER_EPISTEMIC
            ):
                changes["status"] = "active"
                reason += "; activated"
        if existing.status == "archived" and c.epistemic in USER_EPISTEMIC:
            changes["status"] = "active"
            reason += "; restored from archive"
        changes["privacy"] = strictest(existing.privacy, c.privacy, src.privacy)
        if existing.expires_at is not None and existing.category == "short_term":
            changes["expires_at"] = now + timedelta(hours=24)
        self._write(uow, existing, changes, "reinforced", actor, reason)
        report.reinforced.append(existing.id)

    def _write(
        self,
        uow: UnitOfWork,
        r: MemoryRecord,
        changes: dict[str, Any],
        change: str,
        actor: str,
        reason: str,
        *,
        expected_version: int | None = None,
    ) -> MemoryRecord:
        now = self._clock()
        expected = r.version if expected_version is None else expected_version
        new = r.model_copy(update={**changes, "version": r.version + 1, "updated_at": now})
        if not uow.memory.update(new, expected_version=expected):
            raise MemoryServiceError(
                "version_conflict",
                f"memory {r.id} changed since version {expected}; reload and retry",
                409,
            )
        uow.memory.add_version(
            MemoryVersionRow(
                memory_id=r.id,
                version=new.version,
                change=change,
                actor=actor,
                reason=reason[:500],
                snapshot=_snapshot(new),
                created_at=now,
            )
        )
        return new

    # ---- retrieval -------------------------------------------------------------------

    def search(self, q: MemoryQuery) -> builtins.list[Retrieved]:
        with self.store.read() as uow:
            items = self.retriever.search(uow.memory, q, now=self._clock())
            flagged = {
                mid
                for c in uow.memory.conflicts(status="unresolved")
                for mid in (c.memory_a, c.memory_b)
            }
        for it in items:
            if it.id in flagged:
                it.conflicted = True
                it.reasons.append("has an unresolved conflict")
        return items

    def for_context(
        self,
        objective: str,
        *,
        project_id: str | None,
        conversation_id: str | None,
        limit: int = 8,
    ) -> builtins.list[Retrieved]:
        """Memories relevant to the current objective (a lexical or semantic match), plus at most
        ``MAX_STANDING`` standing user preferences. Only active memories, never candidates."""
        relevant = self.search(
            MemoryQuery(
                text=objective,
                mode="keyword",
                project_id=project_id,
                conversation_id=conversation_id,
                limit=limit,
            )
        )
        standing = self.search(
            MemoryQuery(
                mode="important",
                categories=["long_term"],
                kinds=["preference", "identity"],
                epistemic=sorted(USER_EPISTEMIC),
                project_id=project_id,
                conversation_id=conversation_id,
                limit=MAX_STANDING,
            )
        )
        seen = {r.id for r in relevant}
        for s in standing:
            if s.id not in seen:
                s.reasons.append("standing user preference (always considered)")
                relevant.append(s)
        return relevant

    def log_access(self, task_id: str, entries: Sequence[tuple[Retrieved, bool, str]]) -> None:
        now = self._clock()
        with self.store.transaction() as uow:
            # a task may retrieve the same memory twice (plan context, then the chat path when
            # the plan falls through): the first access row stands
            seen = {a.memory_id for a in uow.memory.accesses(task_id)}
            for rank, (item, included, note) in enumerate(entries, start=1):
                if item.id in seen:
                    continue
                seen.add(item.id)
                uow.memory.add_access(
                    MemoryAccessRow(
                        task_id=task_id,
                        memory_id=item.id,
                        rank=rank,
                        score=str(item.score),
                        included=included,
                        reasons=[*item.reasons, note],
                        created_at=now,
                    )
                )

    def accesses(self, task_id: str) -> builtins.list[MemoryAccessRow]:
        with self.store.read() as uow:
            return builtins.list(uow.memory.accesses(task_id))

    # ---- management ------------------------------------------------------------------

    def get(self, memory_id: str) -> MemoryRecord:
        with self.store.read() as uow:
            r = uow.memory.get(memory_id)
        if r is None:
            raise MemoryServiceError("not_found", "memory not found", 404)
        return r

    def detail(self, memory_id: str) -> dict[str, Any]:
        with self.store.read() as uow:
            r = uow.memory.get(memory_id)
            if r is None:
                raise MemoryServiceError("not_found", "memory not found", 404)
            return {
                "memory": r.model_dump(mode="json"),
                "versions": [v.model_dump(mode="json") for v in uow.memory.versions(memory_id)],
                "sources": [s.model_dump(mode="json") for s in uow.memory.sources(memory_id)],
                "links": [x.model_dump(mode="json") for x in uow.memory.links(memory_id)],
                "conflicts": [
                    c.model_dump(mode="json") for c in uow.memory.conflicts(memory_id=memory_id)
                ],
            }

    EXPORT_FORMAT = "vector.memory.export.v1"
    EXPORTABLE = ("active", "candidate", "archived", "superseded", "expired", "rejected")

    def export(self, statuses: Sequence[str] | None = None) -> dict[str, Any]:
        """Everything the user asked to keep, in one portable document: each record with its
        provenance, sources, version history and links, across all projects. Deleted records
        are never exported (their content was erased). Read-only; the caller audits it."""
        wanted = [s for s in (statuses or ("active", "candidate", "archived", "superseded"))]
        bad = [s for s in wanted if s not in self.EXPORTABLE]
        if bad:
            raise MemoryServiceError("invalid_status", f"cannot export status {bad}", 422)
        items: builtins.list[dict[str, Any]] = []
        with self.store.read() as uow:
            offset = 0
            while True:
                page = uow.memory.find(statuses=wanted, projects=None, limit=500, offset=offset)
                for r in page:
                    items.append(
                        {
                            "memory": r.model_dump(mode="json", exclude={"terms", "digest"}),
                            "sources": [
                                x.model_dump(mode="json") for x in uow.memory.sources(r.id)
                            ],
                            "versions": [
                                x.model_dump(mode="json") for x in uow.memory.versions(r.id)
                            ],
                            "links": [x.model_dump(mode="json") for x in uow.memory.links(r.id)],
                        }
                    )
                if len(page) < 500:
                    break
                offset += 500
        counts: dict[str, int] = {}
        for it in items:
            st = it["memory"]["status"]
            counts[st] = counts.get(st, 0) + 1
        return {
            "format": self.EXPORT_FORMAT,
            "exported_at": datetime.now(UTC).isoformat(),
            "statuses": wanted,
            "count": len(items),
            "counts": counts,
            "items": items,
        }

    def list(
        self,
        *,
        statuses: Sequence[str] | None = None,
        categories: Sequence[str] | None = None,
        project_id: str | None = None,
        all_projects: bool = False,
        limit: int = 100,
        offset: int = 0,
        kinds: Sequence[str] | None = None,
        rule: str | None = None,
        mission_id: str | None = None,
    ) -> builtins.list[MemoryRecord]:
        """Stored memories in a scope. ``rule`` (the extraction rule in provenance, e.g.
        ``mission_outcome``) and ``mission_id`` (any mission the record came from) are
        matched on provenance, then ``offset``/``limit`` apply to the matches."""
        projects = None if all_projects else [project_id]
        with self.store.read() as uow:
            if rule is None and mission_id is None:
                return builtins.list(
                    uow.memory.find(
                        statuses=statuses,
                        categories=categories,
                        kinds=kinds,
                        projects=projects,
                        limit=limit,
                        offset=offset,
                    )
                )
            matches: builtins.list[MemoryRecord] = []
            page_offset = 0
            while len(matches) < offset + limit and page_offset < 20_000:
                page = uow.memory.find(
                    statuses=statuses,
                    categories=categories,
                    kinds=kinds,
                    projects=projects,
                    limit=500,
                    offset=page_offset,
                )
                matches += [
                    r
                    for r in page
                    if (rule is None or r.provenance.get("rule") == rule)
                    and (mission_id is None or mission_id in self._mission_ids(r))
                ]
                if len(page) < 500:
                    break
                page_offset += 500
            return matches[offset : offset + limit]

    def update(
        self,
        memory_id: str,
        *,
        actor: str,
        expected_version: int,
        content: str | None = None,
        importance: int | None = None,
        privacy: str | None = None,
        reason: str = "",
    ) -> MemoryRecord:
        require_user(actor)
        changes: dict[str, Any] = {}
        if content is not None:
            why = secret_reasons(content)
            if why:
                raise MemoryServiceError("secret_rejected", "not stored: " + "; ".join(why), 422)
            content = content.strip()[:500]
            if not content:
                raise MemoryServiceError("invalid", "content cannot be empty")
            changes.update(
                content=content,
                terms=term_string(content),
                digest=digest(content),
                value=None,  # the user's wording replaces the extracted value
                epistemic="user_confirmed",
            )
        if importance is not None:
            changes["importance"] = max(1, min(5, importance))
        if privacy is not None:
            if privacy not in PRIVACY_ORDER:
                raise MemoryServiceError("invalid_privacy", f"unknown privacy {privacy!r}")
            changes["privacy"] = privacy
        if not changes:
            raise MemoryServiceError("invalid", "nothing to update")
        with self.store.transaction() as uow:
            r = self._live(uow, memory_id)
            return self._write(
                uow,
                r,
                changes,
                "updated",
                actor,
                reason or "edited by the user",
                expected_version=expected_version,
            )

    def set_status(
        self, memory_id: str, status: str, *, actor: str, reason: str = ""
    ) -> MemoryRecord:
        """archive / restore (active) / confirm (candidate -> active) / reject."""
        require_user(actor)
        allowed = {
            "archived": ("active", "candidate"),
            "active": ("archived", "candidate"),
            "rejected": ("candidate",),
        }
        if status not in allowed:
            raise MemoryServiceError("invalid", f"cannot set status {status!r} here")
        with self.store.transaction() as uow:
            r = self._live(uow, memory_id)
            if r.status not in allowed[status]:
                raise MemoryServiceError(
                    "invalid_state", f"a {r.status} memory cannot become {status}", 409
                )
            changes: dict[str, Any] = {"status": status}
            change = {"archived": "archived", "rejected": "rejected"}.get(status, "restored")
            if r.status == "candidate" and status == "active":
                changes["epistemic"] = "user_confirmed"
                changes["confidence"] = "high"
                change = "confirmed"
            if status == "rejected":
                changes.update(content="", terms="", value=None)
            new = self._write(uow, r, changes, change, actor, reason or change)
            if status == "rejected":
                uow.memory.redact_sources(memory_id)
        if new.status == "active":
            self.retriever.index.upsert(new.id, new.content)
        else:
            self.retriever.index.remove(new.id)
        return new

    def delete(self, memory_id: str, *, actor: str, reason: str) -> MemoryRecord:
        require_user(actor)
        with self.store.transaction() as uow:
            r = uow.memory.get(memory_id)
            if r is None or r.status == "deleted":
                raise MemoryServiceError("not_found", "memory not found", 404)
            new = self._delete(uow, r, actor, reason)
        return new

    def _delete(self, uow: UnitOfWork, r: MemoryRecord, actor: str, reason: str) -> MemoryRecord:
        uow.memory.redact_versions(r.id)
        uow.memory.redact_sources(r.id)
        new = self._write(
            uow,
            r,
            {"status": "deleted", "content": "", "terms": "", "value": None},
            "deleted",
            actor,
            reason or "deleted by the user",
        )
        now = self._clock()
        for c in uow.memory.conflicts(status="unresolved", memory_id=r.id):
            uow.memory.update_conflict(
                c.model_copy(
                    update={
                        "status": "resolved",
                        "resolution": "keep_both",
                        "note": c.note + "; closed: a memory was deleted",
                        "resolved_at": now,
                        "resolved_by": actor,
                    }
                )
            )
        self.retriever.index.remove(r.id)
        return new

    def clear_project(self, project_id: str, *, actor: str, reason: str) -> int:
        require_user(actor)
        with self.store.transaction() as uow:
            if uow.projects.get(project_id) is None:
                raise MemoryServiceError("not_found", "project not found", 404)
            rows = [
                r
                for r in uow.memory.find(projects=[project_id], limit=100_000)
                if r.status != "deleted"
            ]
            for r in rows:
                self._delete(uow, r, actor, reason or "project memory cleared")
        return len(rows)

    def conflicts(self, status: str | None = "unresolved") -> builtins.list[MemoryConflictRecord]:
        with self.store.read() as uow:
            return builtins.list(uow.memory.conflicts(status=status))

    def resolve(
        self, conflict_id: str, resolution: str, *, actor: str, note: str = ""
    ) -> MemoryConflictRecord:
        """``prefer_a``/``prefer_b`` supersede the other memory (kept with its history);
        ``keep_both`` records that both are valid (e.g. different contexts)."""
        require_user(actor)
        if resolution not in RESOLUTIONS:
            raise MemoryServiceError(
                "invalid", f"resolution must be one of {', '.join(RESOLUTIONS)}"
            )
        now = self._clock()
        with self.store.transaction() as uow:
            c = uow.memory.get_conflict(conflict_id)
            if c is None:
                raise MemoryServiceError("not_found", "conflict not found", 404)
            if c.status != "unresolved":
                raise MemoryServiceError("invalid_state", "conflict already resolved", 409)
            if resolution != "keep_both":
                keep, drop = (
                    (c.memory_a, c.memory_b)
                    if resolution == "prefer_a"
                    else (c.memory_b, c.memory_a)
                )
                loser = uow.memory.get(drop)
                if loser is not None and loser.status in ("active", "candidate"):
                    self._write(
                        uow,
                        loser,
                        {"status": "superseded", "superseded_by": keep},
                        "superseded",
                        actor,
                        f"conflict {conflict_id} resolved: {resolution}",
                    )
                winner = uow.memory.get(keep)
                if winner is not None and winner.status == "candidate":
                    self._write(
                        uow,
                        winner,
                        {"status": "active", "epistemic": "user_confirmed"},
                        "confirmed",
                        actor,
                        f"conflict {conflict_id} resolved",
                    )
            resolved = c.model_copy(
                update={
                    "status": "resolved",
                    "resolution": resolution,
                    "note": (c.note + ("; " + note if note else ""))[:1000],
                    "resolved_at": now,
                    "resolved_by": actor,
                }
            )
            uow.memory.update_conflict(resolved)
        return resolved

    def project_summary(self, project_id: str) -> dict[str, Any]:
        with self.store.read() as uow:
            project = uow.projects.get(project_id)
            if project is None:
                raise MemoryServiceError("not_found", "project not found", 404)
            rows = builtins.list(
                uow.memory.find(statuses=["active"], projects=[project_id], limit=5000)
            )
            unresolved = [
                c
                for c in uow.memory.conflicts(status="unresolved")
                if any(r.id in (c.memory_a, c.memory_b) for r in rows)
            ]
        groups: dict[str, builtins.list[dict[str, Any]]] = {}
        for r in sorted(rows, key=lambda r: (-r.importance, r.created_at)):
            groups.setdefault(r.kind, []).append(
                {
                    "id": r.id,
                    "content": r.content,
                    "epistemic": r.epistemic,
                    "updated_at": r.updated_at.isoformat(),
                }
            )
        return {
            "project": {"id": project.id, "name": project.name},
            "counts": {k: len(v) for k, v in groups.items()},
            "objectives": groups.get("project_objective", []),
            "architecture_decisions": groups.get("decision", []),
            "specifications": groups.get("specification", []),
            "constraints": groups.get("constraint", []),
            "milestones": groups.get("milestone", []),
            "issues": groups.get("issue", []),
            "resolutions": groups.get("resolution", []),
            "completed_work": groups.get("completed_work", []),
            "pending_work": groups.get("pending_task", []),
            "files": groups.get("file", []),
            "dependencies": groups.get("dependency", []),
            "history": groups.get("task_outcome", []) + groups.get("event", []),
            "unresolved_conflicts": len(unresolved),
            "generated_by": "rules (grouping of stored memories; no model summary)",
        }

    def expire(self) -> int:
        """Short-term context past its TTL becomes ``expired`` (not retrievable)."""
        now = self._clock()
        with self.store.transaction() as uow:
            rows = uow.memory.find(
                statuses=["active", "candidate"], expires_before=now.isoformat(), limit=100_000
            )
            for r in rows:
                self._write(uow, r, {"status": "expired"}, "expired", SYSTEM_ACTOR, "TTL reached")
        return len(rows)

    def cleanup(self, *, older_than: timedelta = timedelta(days=7)) -> int:
        """Remove expired short-term records entirely after a grace period."""
        cutoff = self._clock() - older_than
        with self.store.transaction() as uow:
            rows = [
                r
                for r in uow.memory.find(
                    statuses=["expired"], categories=["short_term"], limit=100_000
                )
                if r.updated_at < cutoff
            ]
            for r in rows:
                uow.memory.hard_delete(r.id)
        return len(rows)

    @staticmethod
    def _live(uow: UnitOfWork, memory_id: str) -> MemoryRecord:
        r = uow.memory.get(memory_id)
        if r is None or r.status == "deleted":
            raise MemoryServiceError("not_found", "memory not found", 404)
        return r

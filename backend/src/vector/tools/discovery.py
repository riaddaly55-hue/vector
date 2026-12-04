"""Discovery tools (Day 17): ``discovery.start``, ``discovery.map_knowledge``,
``discovery.find_gaps``, ``discovery.generate_hypotheses``, ``discovery.evaluate_hypothesis``,
``discovery.plan_investigation``, ``discovery.investigate``, ``discovery.add_knowledge``,
``discovery.update_status``, ``discovery.inspect`` and ``discovery.report``.

The Discovery Engine (``vector.discovery``) is a pure library. This service stores projects
(``discovery_project``, ``discovery_transition``), imports a linked research project's evidence,
contradictions, gaps and hypotheses with their provenance, and runs investigations: every
calculation or simulation an investigation plan contains is a separate tool call
(``science.statistics``, ``science.evaluate_model``, ``math.equivalent``,
``science.simulate_ode``, ``engineering.analyze``, ``programming.inspect_project``) made through
the tool service as the same actor, so Guardian decides each one and each has its own audit
record and computation id. Literature searches are proposed, never started; measurements and
experiments are never run.

All tools need the R0 capability ``discovery.analysis``. ``discovery.add_knowledge`` is for
the user only (it adds knowledge), and so are the ``rejected`` and ``confirmed_in_scope``
transitions of ``discovery.update_status``.
"""

from __future__ import annotations

import asyncio
import builtins
import hashlib
import json
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import Field

from vector.discovery import (
    ADD_KNOWLEDGE,
    COMPUTATION_NOTE,
    EVALUATE_HYPOTHESIS,
    FIND_GAPS,
    GENERATE_HYPOTHESES,
    INSPECT,
    INVESTIGATE,
    MAP_KNOWLEDGE,
    NOT_A_DISCOVERY,
    PLAN_INVESTIGATION,
    REPORT,
    START,
    lifecycle,
)
from vector.discovery import evidence as disc_evidence
from vector.discovery import project as disc_project
from vector.discovery import report as disc_report
from vector.discovery.investigate import COMPUTATIONAL_TOOLS
from vector.discovery.spec import DiscoverySpec, KnowledgeItem
from vector.memory.models import SourceRef, strictest
from vector.persistence.models import DiscoveryProjectRow, DiscoveryTransitionRow
from vector.persistence.ports import Store
from vector.tools.base import Args, Handler, Out, Tool, ToolContext, define
from vector.tools.models import Limits, ToolError

CAPABILITY = "discovery.analysis"
UPDATE_STATUS = "discovery.update_status"
MAX_STEPS = 8  # tool calls per investigate call
MAX_IMPORTED = 120  # research evidence items imported into a specification
SECTIONS = (
    "overview",
    "spec",
    "knowledge_map",
    "contradictions",
    "gaps",
    "hypotheses",
    "groups",
    "plans",
    "evidence",
    "evaluations",
    "ranking",
    "uncertainties",
    "history",
)


def _digest(data: Any) -> str:
    body = json.dumps(data, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(body.encode()).hexdigest()


def _bounded(data: Any, limit: int = 150_000) -> Any:
    text = json.dumps(data, ensure_ascii=False, default=str)
    if len(text) <= limit:
        return data
    return {"truncated": True, "size": len(text), "preview": text[:limit]}


class DiscoveryService:
    """Stores discovery projects and runs their investigations. ``tools`` is set once the tool
    service exists (the service and the tools refer to each other)."""

    def __init__(
        self,
        store: Store,
        *,
        tools: Any = None,
        memory: Any = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.store = store
        self.tools = tools  # vector.tools.service.ToolService
        self.memory = memory  # vector.memory.MemoryService (optional)
        self._clock = clock or (lambda: datetime.now(UTC))
        self._lock = asyncio.Lock()

    def available(self) -> set[str]:
        """Computational tools that are operational now (health, not authorization: Guardian
        still decides every call)."""
        if self.tools is None:
            return set()
        return {
            h["tool_id"]
            for h in self.tools.health()
            if h["operational"] and h["tool_id"] in COMPUTATIONAL_TOOLS
        }

    # ---- research import --------------------------------------------------------------------

    def _import_research(self, research_id: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        with self.store.read() as uow:
            if uow.research.get_research(research_id) is None:
                raise ToolError("not_found", "research not found", status=404)
            runs = [r for r in uow.research.research_runs(research_id) if r.status == "completed"]
            if not runs:
                return [], {"research_id": research_id, "run_id": None, "items": 0}
            run = max(runs, key=lambda r: r.seq)
            ev = list(uow.research.evidence(run.id))
            contradictions = list(uow.research.items("research_contradiction", run.id))
            hyps = list(uow.research.items("research_hypothesis", run.id))
            stages = {s.stage: s.output for s in uow.research.stages(run.id)}
        ids: dict[str, str] = {}
        items: list[dict[str, Any]] = []
        for n, row in enumerate(ev[:MAX_IMPORTED], 1):
            b = row.body
            iid = f"KR.{n}"
            ids[row.id] = iid
            items.append(
                {
                    "id": iid,
                    "kind": "source_supported",
                    "statement": str(b.get("claim") or b.get("excerpt") or "")[:2000] or "(empty)",
                    "polarity": b.get("polarity")
                    if b.get("polarity") in ("increase", "decrease", "null", "neutral")
                    else None,
                    "conditions": "; ".join(map(str, b.get("conditions") or []))[:300],
                    "provenance": [
                        {
                            "source": "research_evidence",
                            "ref": row.id,
                            "note": f"research {research_id}, run {run.id}, "
                            f"source {row.source_id}, "
                            f"{row.evidence_type}, verification {row.verification_status}"[:500],
                        }
                    ],
                }
            )
        by_id = {i["id"]: i for i in items}
        for c in contradictions:
            a, b2 = ids.get(str(c.body.get("evidence_a"))), ids.get(str(c.body.get("evidence_b")))
            if a and b2 and a != b2:
                by_id[a].setdefault("conflicts_with", []).append(b2)
        imported = {
            "research_id": research_id,
            "run_id": run.id,
            "items": len(items),
            "evidence_total": len(ev),
            "hypotheses": [
                {
                    "statement": h.body.get("statement", ""),
                    "provenance": [
                        {
                            "source": "research_hypothesis",
                            "ref": h.id,
                            "note": f"research {research_id}, run {run.id}",
                        }
                    ],
                }
                for h in hyps[:20]
            ],
            "gaps": [
                {
                    "kind": g.get("kind"),
                    "statement": g.get("description", ""),
                    "provenance": [
                        {
                            "source": "research_gap",
                            "ref": str(g.get("id")),
                            "note": f"research {research_id}, run {run.id}",
                        }
                    ],
                }
                for g in (stages.get("gaps") or {}).get("gaps", [])[:30]
            ],
        }
        return items, imported

    # ---- storage ----------------------------------------------------------------------------

    def get(self, discovery_id: str) -> DiscoveryProjectRow | None:
        with self.store.read() as uow:
            return uow.discovery.get_project(discovery_id)

    def require(self, discovery_id: str) -> DiscoveryProjectRow:
        row = self.get(discovery_id)
        if row is None:
            raise ToolError("not_found", "discovery project not found", status=404)
        return row

    def list(
        self, *, research_id: str | None = None, limit: int = 50, offset: int = 0
    ) -> builtins.list[DiscoveryProjectRow]:
        with self.store.read() as uow:
            return list(uow.discovery.projects(research_id=research_id, limit=limit, offset=offset))

    def transitions(self, discovery_id: str) -> builtins.list[DiscoveryTransitionRow]:
        self.require(discovery_id)
        with self.store.read() as uow:
            return list(uow.discovery.transitions(discovery_id))

    def delete(self, discovery_id: str, *, actor: str) -> None:
        if not actor.startswith("user:"):
            raise ToolError("forbidden", "only the user can delete a discovery project", status=403)
        with self.store.transaction() as uow:
            if not uow.discovery.delete_project(discovery_id):
                raise ToolError("not_found", "discovery project not found", status=404)

    def _save(
        self,
        row: DiscoveryProjectRow,
        state: dict[str, Any],
        transitions: builtins.list[dict[str, Any]] | None = None,
    ) -> DiscoveryProjectRow:
        new = row.model_copy(
            update={
                "state": state,
                "version": row.version + 1,
                "updated_at": self._clock(),
                "spec_digest": _digest(state["spec"]),
            }
        )
        with self.store.transaction() as uow:
            if not uow.discovery.update_project(new, expected_version=row.version):
                raise ToolError(
                    "conflict", "the discovery project changed meanwhile; retry", status=409
                )
            for t in transitions or []:
                uow.discovery.insert_transition(
                    DiscoveryTransitionRow(
                        id=str(uuid.uuid4()),
                        discovery_id=row.id,
                        hypothesis_id=t["hypothesis"],
                        from_status=t["from"],
                        to_status=t["to"],
                        actor=t["actor"],
                        record=t,
                        created_at=self._clock(),
                    )
                )
        return new

    @staticmethod
    def _hypothesis(state: dict[str, Any], hid: str) -> dict[str, Any]:
        for x in state["hypotheses"]:
            if x["id"] == hid:
                found: dict[str, Any] = x
                return found
        raise ToolError("not_found", f"no hypothesis {hid}", status=404)

    # ---- operations -------------------------------------------------------------------------

    async def start(
        self,
        spec: DiscoverySpec,
        *,
        actor: str,
        execution_id: str | None = None,
        research_id: str | None = None,
    ) -> DiscoveryProjectRow:
        imported: dict[str, Any] = {}
        if research_id is not None:
            items, imported = self._import_research(research_id)
            if items:
                room = 300 - len(spec.knowledge)
                data = spec.model_dump(mode="json")
                data["knowledge"] = [*data["knowledge"], *items[: max(room, 0)]]
                try:
                    spec = DiscoverySpec.model_validate(data)
                except ValueError as exc:
                    raise ToolError(
                        "invalid_spec", f"research import: {exc}"[:500], status=422
                    ) from exc
        state = disc_project.build(spec, available=self.available(), imported=imported)
        now = self._clock()
        state["origin"] = {
            "actor": actor,
            "tool_execution": execution_id,
            "research_id": research_id,
        }
        row = DiscoveryProjectRow(
            id=str(uuid.uuid4()),
            name=spec.objective[:200],
            domain=spec.domain,
            language=spec.language,
            status="active",
            spec_digest=_digest(state["spec"]),
            execution_id=execution_id,
            actor=actor,
            research_id=research_id,
            version=1,
            state=state,
            created_at=now,
            updated_at=now,
        )
        with self.store.transaction() as uow:
            uow.discovery.insert_project(row)
        return row

    def generate(self, discovery_id: str) -> tuple[DiscoveryProjectRow, builtins.list[str]]:
        row = self.require(discovery_id)
        state = row.state
        added = disc_project.regenerate(state, self.available())
        return self._save(row, state), added

    def plan(self, discovery_id: str, hid: str) -> tuple[DiscoveryProjectRow, dict[str, Any]]:
        row = self.require(discovery_id)
        state = row.state
        self._hypothesis(state, hid)
        disc_project.replan(state, self.available(), only=[hid])
        row = self._save(row, state)
        return row, state["plans"][hid]

    async def investigate(
        self,
        discovery_id: str,
        hid: str,
        *,
        steps: builtins.list[str] | None,
        actor: str,
        execution_id: str | None,
    ) -> tuple[DiscoveryProjectRow, builtins.list[dict[str, Any]]]:
        if self.tools is None:
            raise ToolError("unavailable", "the tool service is not configured", status=503)
        async with self._lock:  # one investigation at a time; each makes up to 8 tool calls
            row = self.require(discovery_id)
            state = row.state
            h = self._hypothesis(state, hid)
            if h["status"] in ("rejected", "confirmed_in_scope"):
                raise ToolError(
                    "invalid_state",
                    f"{hid} is {h['status']}; the user must re-open it first",
                    status=409,
                )
            disc_project.replan(state, self.available(), only=[hid])
            plan = state["plans"][hid]
            chosen = [s for s in plan["steps"] if steps is None or s["id"] in steps]
            if steps is not None:
                unknown = sorted(set(steps) - {s["id"] for s in plan["steps"]})
                if unknown:
                    raise ToolError("not_found", f"no step {', '.join(unknown)}", status=404)
                blocked = [f"{s['id']}: {s['reason']}" for s in chosen if not s["executable"]]
                if blocked:
                    raise ToolError("not_executable", "; ".join(blocked)[:500], status=422)
            run = [s for s in chosen if s["executable"]][:MAX_STEPS]
            if not run:
                raise ToolError(
                    "not_executable",
                    "no executable computational step: " + "; ".join(plan["evidence_needed"])[:400],
                    status=422,
                )
            transitions: builtins.list[dict[str, Any]] = []
            if h["status"] == "proposed":
                t = lifecycle.transition(
                    h,
                    "under_investigation",
                    actor=actor,
                    evidence=disc_project.evidence_for(state, hid),
                    has_plan=True,
                    reason="investigation started",
                    at=self._clock().isoformat(),
                )
                h["status"] = "under_investigation"
                state["history"].append(t)
                transitions.append(t)
            new: builtins.list[dict[str, Any]] = []
            for s in run:
                rec = await self.tools.submit(
                    s["tool"],
                    s["args"],
                    actor=actor,
                    origin={
                        "discovery_project": row.id,
                        "hypothesis": hid,
                        "step": s["id"],
                        "research_id": row.research_id,
                    },
                    within=execution_id,
                )
                e = disc_evidence.interpret(
                    s,
                    {
                        "execution_id": rec.id,
                        "status": rec.status,
                        "output": (rec.result or {}).get("output"),
                        "error": rec.error
                        or ({"code": rec.status} if rec.status not in ("completed",) else None),
                    },
                )
                e["id"] = f"E{len(state['evidence']) + 1}"
                e["hypothesis"] = hid
                e["recorded_at"] = self._clock().isoformat()
                state["evidence"].append(e)
                new.append(e)
            disc_project.reevaluate(state)
            row = self._save(row, state, transitions)
        if row.research_id:
            self._link_computations(row, new, actor)
        return row, new

    def _link_computations(
        self, row: DiscoveryProjectRow, evidence: builtins.list[dict[str, Any]], actor: str
    ) -> None:
        """Computations made for a linked research are recorded against it as computations
        (with their own verification status), never as research evidence."""
        with self.store.transaction() as uow:
            for e in evidence:
                if e.get("computation_id"):
                    uow.scientific.update_computation_context(
                        str(e["computation_id"]),
                        research_id=row.research_id,
                        context={
                            "purpose": f"discovery {row.id} {e['hypothesis']} {e['step']}",
                            "inputs": "user_provided",
                            "execution_id": e.get("execution_id"),
                            "discovery_project": row.id,
                            "linked_by": actor,
                            "linked_at": self._clock().isoformat(),
                        },
                    )

    def add_knowledge(
        self,
        discovery_id: str,
        item: KnowledgeItem,
        *,
        actor: str,
        evidence_for: str | None = None,
        outcome: str | None = None,
        source: str | None = None,
    ) -> tuple[DiscoveryProjectRow, dict[str, Any] | None]:
        if not actor.startswith("user:"):
            raise ToolError(
                "forbidden", "only the user can add knowledge to a discovery project", status=403
            )
        row = self.require(discovery_id)
        state = row.state
        ev = None
        if evidence_for is not None:
            self._hypothesis(state, evidence_for)
            if outcome not in ("supports", "contradicts") or source not in (
                "source",
                "measurement",
            ):
                raise ToolError(
                    "invalid_arguments",
                    "evidence needs outcome supports|contradicts and source source|measurement",
                    status=422,
                )
            if item.kind not in ("established", "source_supported", "derived"):
                raise ToolError(
                    "invalid_arguments",
                    f"a {item.kind} item cannot be evidence; record a source or measurement",
                    status=422,
                )
            ev = {
                "hypothesis": evidence_for,
                "outcome": outcome,
                "source": source,
                "actor": actor,
                "id": f"E{len(state['evidence']) + 1}",
            }
        try:
            record = disc_project.add_knowledge(
                state, item, available=self.available(), evidence=ev
            )
        except ValueError as exc:
            raise ToolError("invalid_spec", str(exc)[:500], status=422) from exc
        if record is not None:
            record["recorded_at"] = self._clock().isoformat()
        return self._save(row, state), record

    def update_status(
        self,
        discovery_id: str,
        hid: str,
        status: str,
        *,
        actor: str,
        reason: str = "",
        scope: str = "",
        limitations: builtins.list[str] | None = None,
    ) -> tuple[DiscoveryProjectRow, dict[str, Any]]:
        row = self.require(discovery_id)
        state = row.state
        h = self._hypothesis(state, hid)
        try:
            t = lifecycle.transition(
                h,
                status,
                actor=actor,
                evidence=disc_project.evidence_for(state, hid),
                has_plan=hid in state["plans"],
                reason=reason,
                scope=scope,
                limitations=limitations,
                at=self._clock().isoformat(),
            )
        except lifecycle.TransitionRefused as exc:
            raise ToolError(
                exc.code,
                exc.message,
                status=403 if exc.code == "user_decision_required" else 409,
            ) from exc
        h["status"] = status
        state["history"].append(t)
        disc_project.reevaluate(state)
        return self._save(row, state, [t]), t

    def report(self, discovery_id: str) -> dict[str, Any]:
        row = self.require(discovery_id)
        rep: dict[str, Any] = disc_report.build(
            row.state, project_id=row.id, generated_at=self._clock().isoformat()
        )
        return {**rep, "markdown": disc_report.markdown(rep)}

    # ---- memory -----------------------------------------------------------------------------

    def _memory(self) -> Any:
        if self.memory is None:
            raise ToolError("unavailable", "the memory engine is not configured", status=503)
        return self.memory

    def remember(self, discovery_id: str, *, project_id: str, actor: str) -> dict[str, Any]:
        """Reference a discovery project from a project's memory (user action only). The
        reference is a system record; open hypotheses become candidates (epistemic
        ``hypothesis``); hypotheses the user confirmed within a scope are stored as the user's
        confirmed knowledge, with the scope and limitations in the content."""
        if not actor.startswith("user:"):
            raise ToolError("forbidden", "only the user can add discovery memories", status=403)
        row = self.require(discovery_id)
        levels = ["personal"]
        with self.store.read() as uow:
            project = uow.projects.get(project_id)
            if project is None:
                raise ToolError("not_found", "project not found", status=404)
            levels.append(str(project.metadata.get("privacy", "personal")))
            if row.research_id:
                research = uow.research.get_research(row.research_id)
                if research is not None:
                    levels.append(research.privacy)
        st = row.state
        counts: dict[str, int] = {}
        for h in st["hypotheses"]:
            counts[h["status"]] = counts.get(h["status"], 0) + 1
        summary = (
            f"{len(st['gaps'])} gap(s), {len(st['hypotheses'])} hypothesis(es) "
            + ", ".join(f"{k} {v}" for k, v in sorted(counts.items()))
            + f", {len(st['evidence'])} evidence record(s)"
        )
        refs = {
            "discovery_project": row.id,
            "spec_digest": row.spec_digest,
            **({"execution_id": row.execution_id} if row.execution_id else {}),
            **({"research_id": row.research_id} if row.research_id else {}),
        }
        privacy = strictest(*levels)
        open_h = [
            f"{h['id']} [{h['status']}] {h['statement']}"
            for h in st["hypotheses"]
            if h["status"] in ("supported", "under_investigation", "inconclusive")
        ]
        rep = self._memory().observe_discovery(
            SourceRef(source_kind="discovery", project_id=project_id, privacy=privacy),
            name=row.name,
            refs=refs,
            summary=summary,
            hypotheses=open_h,
        )
        confirmed = []
        for t in st["history"]:
            if t["to"] != "confirmed_in_scope":
                continue
            h = self._hypothesis(st, t["hypothesis"])
            if h["status"] != "confirmed_in_scope":
                continue
            r = self._memory().remember(
                f"Confirmed within scope (discovery {row.id}, {h['id']}): {h['statement']}. "
                f"Scope: {t['scope']}. Limitations: {'; '.join(t['limitations'])}.",
                actor=actor,
                kind="relation",
                project_id=project_id,
                privacy=privacy,
                subject=f"discovery_confirmed:{row.id}:{h['id']}",
            )
            confirmed.append(r.as_dict())
        return {
            "discovery_id": row.id,
            "project_id": project_id,
            **rep.as_dict(),
            "confirmed": confirmed,
        }

    def memory_references(
        self, discovery_id: str, *, project_id: str | None = None
    ) -> builtins.list[dict[str, Any]]:
        self.require(discovery_id)
        return [
            {
                "memory_id": m.id,
                "kind": m.kind,
                "status": m.status,
                "epistemic": m.epistemic,
                "privacy": m.privacy,
                "project_id": m.project_id,
                "content": m.content,
                "references": m.provenance.get("references", {}),
                "created_at": m.created_at.isoformat(),
            }
            for m in self._memory().referencing(
                "discovery_project", discovery_id, project_id=project_id
            )
        ]


# ---- summaries ----------------------------------------------------------------------------------


def overview(row: DiscoveryProjectRow) -> dict[str, Any]:
    st = row.state
    counts: dict[str, int] = {}
    for h in st["hypotheses"]:
        counts[h["status"]] = counts.get(h["status"], 0) + 1
    return {
        "discovery_id": row.id,
        "objective": st["spec"]["objective"],
        "domain": row.domain,
        "language": row.language,
        "research_id": row.research_id,
        "knowledge": st["knowledge_map"]["coverage"]["by_kind"],
        "contradictions": len(st["contradictions"]),
        "gaps": len(st["gaps"]),
        "gap_kinds": sorted({g["kind"] for g in st["gaps"]}),
        "hypotheses": len(st["hypotheses"]),
        "groups": len(st["groups"]),
        "status_counts": counts,
        "evidence": len(st["evidence"]),
        "top_ranked": (st.get("ranking") or {}).get("overall", [])[:5],
        "version": row.version,
        "note": NOT_A_DISCOVERY,
    }


def _text(row: DiscoveryProjectRow, head: str) -> str:
    o = overview(row)
    return (
        f"{head}: discovery project {row.id} '{row.name[:120]}'. Knowledge {o['knowledge']}; "
        f"{o['contradictions']} contradiction(s); {o['gaps']} gap(s) (local only, not "
        f"claimed globally new); {o['hypotheses']} hypothesis(es) in {o['groups']} competing "
        f"group(s), statuses {o['status_counts']}; {o['evidence']} evidence record(s). "
        + NOT_A_DISCOVERY
    )[:3000]


# ---- tools --------------------------------------------------------------------------------------

_ID = Field(max_length=64)
_HID = Field(pattern=r"^H[0-9]{1,3}$")


class StartArgs(Args):
    spec: DiscoverySpec
    research_id: str | None = Field(default=None, max_length=64)


class ProjectOut(Out):
    discovery_id: str
    overview: dict[str, Any]
    text: str


class IdArgs(Args):
    discovery_id: str = _ID


class MapOut(Out):
    discovery_id: str
    coverage: dict[str, Any]
    layers: dict[str, list[str]]
    variables: dict[str, Any]
    relations: list[dict[str, Any]]
    text: str


class GapsArgs(Args):
    discovery_id: str = _ID
    kinds: list[str] | None = Field(default=None, max_length=10)


class GapsOut(Out):
    discovery_id: str
    gaps: list[dict[str, Any]]
    contradictions: list[dict[str, Any]]
    novelty: Literal["local_only"] = "local_only"
    text: str


class GenerateOut(Out):
    discovery_id: str
    added: list[str]
    groups: list[dict[str, Any]]
    hypotheses: list[dict[str, Any]]
    not_generated: list[dict[str, Any]]
    text: str


class HypArgs(Args):
    discovery_id: str = _ID
    hypothesis: str = _HID


class EvaluateOut(Out):
    discovery_id: str
    hypothesis: str
    evaluation: dict[str, Any]
    group_ranking: dict[str, Any]
    is_probability: Literal[False] = False
    text: str


class PlanOut(Out):
    discovery_id: str
    hypothesis: str
    plan: dict[str, Any]
    text: str


class InvestigateArgs(Args):
    discovery_id: str = _ID
    hypothesis: str = _HID
    steps: list[str] | None = Field(default=None, max_length=MAX_STEPS)


class InvestigateOut(Out):
    discovery_id: str
    hypothesis: str
    status: str
    evidence: list[dict[str, Any]]
    evaluation: dict[str, Any]
    text: str


class AddKnowledgeArgs(Args):
    discovery_id: str = _ID
    item: KnowledgeItem
    evidence_for: str | None = Field(default=None, pattern=r"^H[0-9]{1,3}$")
    outcome: Literal["supports", "contradicts"] | None = None
    source: Literal["source", "measurement"] | None = None


class AddKnowledgeOut(Out):
    discovery_id: str
    item: str
    evidence: dict[str, Any] | None
    gaps: int
    text: str


class StatusArgs(Args):
    discovery_id: str = _ID
    hypothesis: str = _HID
    status: Literal[
        "under_investigation",
        "supported",
        "contradicted",
        "inconclusive",
        "rejected",
        "confirmed_in_scope",
    ]
    reason: str = Field(default="", max_length=2000)
    scope: str = Field(default="", max_length=2000)
    limitations: list[str] = Field(default_factory=list, max_length=20)


class StatusOut(Out):
    discovery_id: str
    hypothesis: str
    status: str
    transition: dict[str, Any]
    text: str


class InspectArgs(Args):
    discovery_id: str = _ID
    section: Literal[SECTIONS] = "overview"  # type: ignore[valid-type]
    hypothesis: str | None = Field(default=None, pattern=r"^H[0-9]{1,3}$")


class InspectOut(Out):
    discovery_id: str
    section: str
    data: Any
    text: str


class ReportArgs(Args):
    discovery_id: str = _ID
    format: Literal["json", "markdown"] = "markdown"


class ReportOut(Out):
    discovery_id: str
    report: dict[str, Any] | None
    markdown: str | None
    text: str


def _svc(ctx: ToolContext) -> DiscoveryService:
    svc: DiscoveryService | None = ctx.discovery
    if svc is None:
        raise ToolError("unavailable", "the discovery engine is not configured", status=503)
    return svc


def _health(ctx: ToolContext) -> tuple[str, list[str]]:
    if ctx.discovery is None:
        return "unavailable", ["the discovery engine is not configured"]
    return "available", []


def _scopes(tool_id: str) -> Callable[[Any, ToolContext], list[tuple[str, str | None]]]:
    return lambda args, ctx: [(CAPABILITY, tool_id)]


def _sources(args: Any, out: Any) -> tuple[str, str, str | None, list[str]]:
    return ("tool", f"discovery:{out.discovery_id}", None, [getattr(out, "text", "")])


async def _start(a: StartArgs, ctx: ToolContext) -> ProjectOut:
    row = await _svc(ctx).start(
        a.spec, actor=ctx.actor, execution_id=ctx.execution_id or None, research_id=a.research_id
    )
    return ProjectOut(
        discovery_id=row.id, overview=overview(row), text=_text(row, "Discovery project started")
    )


async def _map(a: IdArgs, ctx: ToolContext) -> MapOut:
    row = _svc(ctx).require(a.discovery_id)
    k = row.state["knowledge_map"]
    cov = k["coverage"]
    return MapOut(
        discovery_id=row.id,
        coverage=cov,
        layers=k["layers"],
        variables=_bounded(k["variables"], 40_000),
        relations=k["relations"][:100],
        text=(
            f"Knowledge map of {row.id}: {cov['items']} item(s) {cov['by_kind']}; "
            f"{cov['variables']} variable(s), measured {cov['measured_variables'][:20]}; "
            f"{len(k['relations'])} relation(s). {k['note']}"
        )[:3000],
    )


async def _gaps(a: GapsArgs, ctx: ToolContext) -> GapsOut:
    row = _svc(ctx).require(a.discovery_id)
    gaps = [g for g in row.state["gaps"] if a.kinds is None or g["kind"] in a.kinds]
    lines = [f"{g['id']} [{g['kind']}, {g['severity']}] {g['statement'][:160]}" for g in gaps[:20]]
    return GapsOut(
        discovery_id=row.id,
        gaps=gaps,
        contradictions=row.state["contradictions"],
        text=(
            f"{len(gaps)} gap(s) in {row.id} (relative to this project's "
            "knowledge only; not claimed globally new):\n" + "\n".join(lines)
        )[:3000],
    )


async def _generate(a: IdArgs, ctx: ToolContext) -> GenerateOut:
    row, added = _svc(ctx).generate(a.discovery_id)
    st = row.state
    hs = [h for h in st["hypotheses"] if not added or h["id"] in added]
    return GenerateOut(
        discovery_id=row.id,
        added=added,
        groups=st["groups"],
        hypotheses=[
            {
                k: h[k]
                for k in ("id", "group", "statement", "status", "rule", "competing_with", "label")
            }
            for h in hs
        ][:60],
        not_generated=st["not_generated"],
        text=(
            f"{len(added)} new hypothesis(es); {len(st['hypotheses'])} in "
            f"{len(st['groups'])} competing group(s). " + NOT_A_DISCOVERY
        )[:3000],
    )


async def _evaluate(a: HypArgs, ctx: ToolContext) -> EvaluateOut:
    row = _svc(ctx).require(a.discovery_id)
    st = row.state
    h = DiscoveryService._hypothesis(st, a.hypothesis)
    ev = st["evaluations"][h["id"]]
    crit = "; ".join(f"{c['criterion']} {c['level']}" for c in ev["criteria"])
    return EvaluateOut(
        discovery_id=row.id,
        hypothesis=h["id"],
        evaluation=ev,
        group_ranking=st["ranking"]["groups"].get(h["group"], {}),
        text=(
            f"{h['id']} ({h['status']}): {ev['classification']}, heuristic score "
            f"{ev['heuristic_score']}/{ev['max_score']} (not a probability). {crit}"
        )[:3000],
    )


async def _plan(a: HypArgs, ctx: ToolContext) -> PlanOut:
    row, plan = _svc(ctx).plan(a.discovery_id, a.hypothesis)
    lines = [
        f"{s['id']} {s['method']} via {s['tool'] or s.get('proposed_tool') or 'people'}"
        f" ({'executable' if s['executable'] else 'not executable: ' + str(s['reason'])})"
        for s in plan["steps"]
    ]
    return PlanOut(
        discovery_id=row.id,
        hypothesis=a.hypothesis,
        plan=plan,
        text=(f"Investigation plan for {a.hypothesis} (not executed):\n" + "\n".join(lines))[:3000],
    )


async def _investigate(a: InvestigateArgs, ctx: ToolContext) -> InvestigateOut:
    row, ev = await _svc(ctx).investigate(
        a.discovery_id,
        a.hypothesis,
        steps=list(a.steps) if a.steps else None,
        actor=ctx.actor,
        execution_id=ctx.execution_id or None,
    )
    h = DiscoveryService._hypothesis(row.state, a.hypothesis)
    lines = [
        f"{e['id']} {e['step']} {e['tool']}: {e['outcome']} ({e['basis'][:160]}; "
        f"verification {e.get('verification_status')}; execution {e.get('execution_id')})"
        for e in ev
    ]
    return InvestigateOut(
        discovery_id=row.id,
        hypothesis=h["id"],
        status=h["status"],
        evidence=ev,
        evaluation=row.state["evaluations"][h["id"]],
        text=(
            f"Investigation of {h['id']} (status {h['status']}; status changes need an "
            "explicit update):\n" + "\n".join(lines) + "\n" + COMPUTATION_NOTE
        )[:3000],
    )


async def _add(a: AddKnowledgeArgs, ctx: ToolContext) -> AddKnowledgeOut:
    row, ev = _svc(ctx).add_knowledge(
        a.discovery_id,
        a.item,
        actor=ctx.actor,
        evidence_for=a.evidence_for,
        outcome=a.outcome,
        source=a.source,
    )
    return AddKnowledgeOut(
        discovery_id=row.id,
        item=a.item.id,
        evidence=ev,
        gaps=len(row.state["gaps"]),
        text=f"Added {a.item.kind} item {a.item.id} to {row.id}"
        + (f" as {ev['outcome']} evidence for {ev['hypothesis']}" if ev else ""),
    )


async def _status(a: StatusArgs, ctx: ToolContext) -> StatusOut:
    row, t = _svc(ctx).update_status(
        a.discovery_id,
        a.hypothesis,
        a.status,
        actor=ctx.actor,
        reason=a.reason,
        scope=a.scope,
        limitations=list(a.limitations),
    )
    return StatusOut(
        discovery_id=row.id,
        hypothesis=a.hypothesis,
        status=a.status,
        transition=t,
        text=f"{a.hypothesis}: {t['from']} → {t['to']} "
        f"(checks: {', '.join(c['check'] for c in t['checks'])})",
    )


async def _inspect(a: InspectArgs, ctx: ToolContext) -> InspectOut:
    row = _svc(ctx).require(a.discovery_id)
    st = row.state
    data: Any
    if a.section == "overview":
        data = overview(row)
    elif a.section == "history":
        data = st["history"]
    elif a.hypothesis is not None and a.section in (
        "hypotheses",
        "plans",
        "evidence",
        "evaluations",
    ):
        h = DiscoveryService._hypothesis(st, a.hypothesis)
        data = {
            "hypotheses": h,
            "plans": st["plans"].get(h["id"]),
            "evidence": disc_project.evidence_for(st, h["id"]),
            "evaluations": st["evaluations"].get(h["id"]),
        }[a.section]
    else:
        data = st.get(a.section)
    return InspectOut(
        discovery_id=row.id,
        section=a.section,
        data=_bounded(data),
        text=_text(row, f"Section {a.section}"),
    )


async def _report(a: ReportArgs, ctx: ToolContext) -> ReportOut:
    rep = _svc(ctx).report(a.discovery_id)
    md = rep.pop("markdown")
    return ReportOut(
        discovery_id=a.discovery_id,
        report=_bounded(rep) if a.format == "json" else None,
        markdown=md if a.format == "markdown" else None,
        text=md[:3000],
    )


_DOC = (
    " Requires only the capability discovery.analysis (R0). No code, paths, URLs or commands "
    "are accepted (a programming path in the specification is inspected only through "
    "programming.inspect_project, which Guardian checks separately). Hypotheses are never "
    "findings; gaps are local to the project; rankings are heuristic, not probabilities."
)


def discovery_tools() -> list[Tool]:
    defs: list[tuple[str, str, str, type[Args], type[Out], Handler, str, float]] = [
        (
            START,
            "Discovery Start",
            "Create a discovery project from a discovery.problem.v0 "
            "specification (optionally importing a research project's evidence, contradictions, "
            "gaps and hypotheses with provenance): knowledge map, contradictions, gaps, competing "
            "hypotheses, plans and evaluations.",
            StartArgs,
            ProjectOut,
            _start,
            "compute",
            60.0,
        ),
        (
            MAP_KNOWLEDGE,
            "Discovery Knowledge Map",
            "Read the knowledge map: epistemic layers, "
            "variables, relations, provenance and coverage.",
            IdArgs,
            MapOut,
            _map,
            "none",
            20.0,
        ),
        (
            FIND_GAPS,
            "Discovery Gaps",
            "Read the knowledge gaps and contradictions, each with "
            "the items and provenance behind it (novelty: local_only).",
            GapsArgs,
            GapsOut,
            _gaps,
            "none",
            20.0,
        ),
        (
            GENERATE_HYPOTHESES,
            "Discovery Hypotheses",
            "Generate competing hypotheses for gaps "
            "that have none (rules; existing hypotheses keep their ids and status).",
            IdArgs,
            GenerateOut,
            _generate,
            "compute",
            60.0,
        ),
        (
            EVALUATE_HYPOTHESIS,
            "Discovery Evaluate",
            "Evaluate a hypothesis against explicit "
            "criteria with a heuristic ranking (not a probability).",
            HypArgs,
            EvaluateOut,
            _evaluate,
            "none",
            20.0,
        ),
        (
            PLAN_INVESTIGATION,
            "Discovery Plan",
            "Plan the computational investigation of a "
            "hypothesis: tool calls with arguments and decision rules, and the evidence that "
            "only sources or measurements can give (never executed).",
            HypArgs,
            PlanOut,
            _plan,
            "compute",
            30.0,
        ),
        (
            INVESTIGATE,
            "Discovery Investigate",
            "Run the executable steps of a plan: each "
            "computation is a separate Guardian-checked tool call; results are interpreted by the "
            "plan's stated rules into evidence records.",
            InvestigateArgs,
            InvestigateOut,
            _investigate,
            "compute",
            290.0,
        ),
        (
            ADD_KNOWLEDGE,
            "Discovery Add Knowledge",
            "User only: add a knowledge item, optionally "
            "as source or measurement evidence for or against a hypothesis.",
            AddKnowledgeArgs,
            AddKnowledgeOut,
            _add,
            "compute",
            30.0,
        ),
        (
            UPDATE_STATUS,
            "Discovery Update Status",
            "Change a hypothesis's status; refused "
            "unless the recorded evidence and verification satisfy the lifecycle checks. "
            "'rejected' and 'confirmed_in_scope' are user-only.",
            StatusArgs,
            StatusOut,
            _status,
            "compute",
            20.0,
        ),
        (
            INSPECT,
            "Discovery Inspect",
            "Read a section of a stored discovery project (bounded).",
            InspectArgs,
            InspectOut,
            _inspect,
            "none",
            20.0,
        ),
        (
            REPORT,
            "Discovery Report",
            "The traceable discovery report (13 sections) as Markdown or JSON.",
            ReportArgs,
            ReportOut,
            _report,
            "none",
            30.0,
        ),
    ]
    tools = []
    for tid, name, desc, a_model, o_model, handler, side, timeout in defs:
        d = define(
            id=tid,
            name=name,
            description=desc,
            category="discovery",
            input_model=a_model,
            output_model=o_model,
            capabilities=(CAPABILITY,),
            risk=0,
            side_effect=side,
            status="partial" if tid in (START, GENERATE_HYPOTHESES, INVESTIGATE) else "implemented",
            note="Rule-based gap, contradiction and hypothesis generation; no model-based "
            "reasoning in V0."
            if tid in (START, GENERATE_HYPOTHESES)
            else "Computational steps only; literature, measurements and experiments are not run."
            if tid == INVESTIGATE
            else "",
            timeout_s=timeout,
            limits=Limits(max_input_bytes=400_000, max_output_bytes=400_000),
            idempotent=side == "none",
            documentation=desc + _DOC,
        )
        tools.append(Tool(d, a_model, o_model, handler, _scopes(tid), _sources, _health))
    return tools

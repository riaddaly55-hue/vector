"""Discovery tools (Day 17): ``discovery.start``, ``discovery.map_knowledge``,
``discovery.find_gaps``, ``discovery.generate_hypotheses``, ``discovery.evaluate_hypothesis``,
``discovery.plan_investigation``, ``discovery.investigate``, ``discovery.add_knowledge``,
``discovery.update_status``, ``discovery.inspect`` and ``discovery.report``; plus
``discovery.analyze_dataset`` (``vector.tools.discovery_data``, dataset pattern discovery).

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
    CAUSAL_ANALYSIS,
    CAUSAL_CHECK,
    COMPARE,
    COMPUTATION_NOTE,
    CRITIQUE,
    EVALUATE_HYPOTHESIS,
    FIND_GAPS,
    GENERATE_HYPOTHESES,
    INSPECT,
    INVESTIGATE,
    MAP_KNOWLEDGE,
    NOT_A_DISCOVERY,
    PLAN_INVESTIGATION,
    REFINE,
    REPORT,
    START,
    UNDERSTAND,
    lifecycle,
)
from vector.discovery import causal as disc_causal
from vector.discovery import compete as disc_compete
from vector.discovery import critic as disc_critic
from vector.discovery import evidence as disc_evidence
from vector.discovery import modelassist as disc_model
from vector.discovery import project as disc_project
from vector.discovery import refine as disc_refine
from vector.discovery import report as disc_report
from vector.discovery import semantics as disc_semantics
from vector.discovery.investigate import COMPUTATIONAL_TOOLS
from vector.discovery.spec import DiscoverySpec, KnowledgeItem
from vector.memory.models import SourceRef, strictest
from vector.persistence.models import DiscoveryProjectRow, DiscoveryTransitionRow
from vector.persistence.ports import Store
from vector.tools.base import Args, Handler, Out, Tool, ToolContext, define
from vector.tools.discovery_data import dataset_tools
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
    "causal",
    "causal_checks",
    "refinements",
    "refinement_proposals",
    "critiques",
    "model_runs",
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
        router: Any = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.store = store
        self.tools = tools  # vector.tools.service.ToolService
        self.memory = memory  # vector.memory.MemoryService (optional)
        self.router = router  # vector.router.ModelRouter (optional; Day 18 model assistance)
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
            if h["status"] == "superseded":
                raise ToolError(
                    "invalid_state",
                    f"{hid} was superseded by {h.get('superseded_by')}; investigate that version",
                    status=409,
                )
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

    # ---- Day 18: reasoning ----------------------------------------------------------------

    def _privacy(self, row: DiscoveryProjectRow | None) -> str:
        if row is None or not row.research_id:
            return "personal"
        with self.store.read() as uow:
            r = uow.research.get_research(row.research_id)
        return strictest("personal", r.privacy) if r is not None else "personal"

    async def _model_json(
        self,
        task: str,
        content: str,
        parse: Callable[[str], Any],
        *,
        privacy: str,
        actor: str,
        repairs: int = 1,
    ) -> tuple[Any, dict[str, Any]]:
        """One model task through the Model Router (policy, privacy, budget, Guardian), with
        one repair round for invalid output. Never raises for an unavailable or failing
        model: the caller gets ``(None, meta)`` with ``status`` and ``reason`` and keeps its
        rule-based result."""
        meta: dict[str, Any] = {"task": task, "status": "unavailable", "decision_ids": []}
        if self.router is None:
            meta["reason"] = "no model router is configured"
            return None, meta
        from vector.providers import ChatMessage, ErrorKind, ProviderError, TextDelta
        from vector.router import RouteRequest, RoutingError, TaskCategory
        from vector.router.service import RouteAttempt, StreamIncomplete

        messages = [ChatMessage(role="user", content=content)]
        errors: list[str] = []
        for attempt in range(1 + repairs):
            route = RouteRequest(
                task=TaskCategory.MATH_SCIENCE,
                complexity="medium",
                privacy=privacy,
                input_tokens=len(content.encode()) // 3 + 400,
                max_output_tokens=2400,
            )
            parts: list[str] = []
            try:
                async for ev in self.router.stream(
                    route, messages, system=disc_model.SYSTEM, actor=actor, timeout_s=120
                ):
                    if isinstance(ev, RouteAttempt):
                        meta["decision_ids"].append(ev.decision_id)
                        meta["provider"], meta["model"] = ev.provider, ev.model
                    elif isinstance(ev, TextDelta):
                        parts.append(ev.text)
            except RoutingError as exc:
                meta.update(status="unavailable", reason=f"{exc.code}: {exc}"[:300])
                return None, meta
            except ProviderError as exc:
                meta.update(
                    status="refused" if exc.kind is ErrorKind.FORBIDDEN else "failed",
                    reason=f"{exc.kind.value}: {exc}"[:300],
                )
                return None, meta
            except StreamIncomplete as exc:
                meta.update(status="failed", reason=f"stream_incomplete: {exc}"[:300])
                return None, meta
            raw = "".join(parts)
            try:
                result = parse(raw)
            except disc_model.ModelOutputError as exc:
                errors += [f"attempt {attempt + 1}: {e}" for e in exc.errors]
                messages = [
                    *messages,
                    ChatMessage(role="assistant", content=(raw or "(empty)")[:8000]),
                    ChatMessage(role="user", content=disc_model.repair_prompt(exc.errors)),
                ]
                continue
            meta.update(status="completed", attempts=attempt + 1, errors=errors)
            meta["decision_ids"] = list(dict.fromkeys(meta["decision_ids"]))
            return result, meta
        meta.update(status="invalid_output", reason="; ".join(errors)[:600], errors=errors)
        meta["decision_ids"] = list(dict.fromkeys(meta["decision_ids"]))
        return None, meta

    async def understand(self, text: str, *, domain: str, mode: str, actor: str) -> dict[str, Any]:
        frame = disc_semantics.understand(text)
        assist: dict[str, Any] = {"status": "not_requested"}
        if mode in ("model", "auto"):
            extra, assist = await self._model_json(
                "understanding",
                disc_model.prompt("understanding", text=text, language=frame["language"]),
                lambda raw: disc_model.parse_understanding(raw, text),
                privacy="personal",
                actor=actor,
            )
            if extra:
                frame["model_additions"] = extra
                frame["method"] = "rules+model"
        return {
            "frame": frame,
            "draft_spec": disc_semantics.draft_spec(frame, domain=domain),
            "model_assist": assist,
        }

    async def generate_model(
        self, discovery_id: str, *, actor: str
    ) -> tuple[DiscoveryProjectRow, builtins.list[str], dict[str, Any]]:
        row = self.require(discovery_id)
        state = row.state
        res, meta = await self._model_json(
            "hypotheses",
            disc_model.prompt("hypotheses", state=state, language=row.language),
            lambda raw: disc_model.parse_hypotheses(raw, state),
            privacy=self._privacy(row),
            actor=actor,
        )
        if res is None:
            return row, [], meta
        row = self.require(discovery_id)  # re-read: the model call took time
        state = row.state
        accepted = res["accepted"]  # citations stay valid: knowledge items are only appended
        added = disc_project.add_model_hypotheses(
            state,
            accepted,
            available=self.available(),
            model={**meta, "decision_id": (meta.get("decision_ids") or [None])[-1]},
            question=f"Model-proposed alternatives for: {state['spec']['objective'][:300]}",
        )
        meta["accepted"] = added
        meta["rejected"] = res["rejected"]
        state.setdefault("model_runs", []).append(
            {
                k: meta.get(k)
                for k in (
                    "task",
                    "status",
                    "provider",
                    "model",
                    "decision_ids",
                    "accepted",
                    "rejected",
                    "attempts",
                )
            }
            | {"at": self._clock().isoformat(), "actor": actor}
        )
        state["model_runs"] = state["model_runs"][-20:]
        return self._save(row, state), added, meta

    def causal(self, discovery_id: str, pair: builtins.list[str] | None = None) -> dict[str, Any]:
        st = self.require(discovery_id).state
        analysis = st.get("causal") or disc_causal.analyse(st)
        if pair:
            key = sorted(pair)[:2]
            return {**analysis, "pairs": [p for p in analysis["pairs"] if p["pair"] == key]}
        return analysis

    async def causal_check(
        self,
        discovery_id: str,
        factor: str,
        outcome: str,
        third: str,
        *,
        actor: str,
        execution_id: str | None,
    ) -> tuple[DiscoveryProjectRow, dict[str, Any]]:
        """Is the factor–outcome association explained by a third variable? Three correlations
        and the partial correlation, each a separate Guardian-checked tool call."""
        if self.tools is None:
            raise ToolError("unavailable", "the tool service is not configured", status=503)
        async with self._lock:
            row = self.require(discovery_id)
            plan = disc_causal.confounding_steps(row.state["spec"], factor, outcome, third)
            if plan["reason"]:
                raise ToolError("not_executable", plan["reason"], status=422)
            origin = {
                "discovery_project": row.id,
                "causal_check": [factor, outcome, third],
                "research_id": row.research_id,
            }
            r: dict[str, float | None] = {}
            records: dict[str, str] = {}
            statuses: dict[str, str | None] = {}
            for name, args in plan["correlations"].items():
                rec = await self.tools.submit(
                    "science.statistics", args, actor=actor, origin=origin, within=execution_id
                )
                records[name] = rec.id
                out = (rec.result or {}).get("output") or {}
                statuses[name] = (out.get("verification") or {}).get("status")
                val = ((out.get("result") or {}).get("descriptive") or {}).get("pearson_r")
                r[name] = float(val) if rec.status == "completed" and val is not None else None
            partial = None
            if all(v is not None for v in r.values()):
                rec = await self.tools.submit(
                    "science.evaluate_model",
                    {
                        "definitions": [
                            {"name": "rpartial", "expression": plan["partial_expression"]}
                        ],
                        "cases": [{"id": "adj", "values": dict(r)}],
                    },
                    actor=actor,
                    origin=origin,
                    within=execution_id,
                )
                records["partial"] = rec.id
                out = (rec.result or {}).get("output") or {}
                statuses["partial"] = (out.get("verification") or {}).get("status")
                cases = (out.get("result") or {}).get("cases") or []
                val = (cases[0].get("values") or {}).get("rpartial") if cases else None
                partial = float(val) if rec.status == "completed" and val is not None else None
            verdict = (
                disc_causal.interpret_confounding(r["rab"], partial, third)
                if r["rab"] is not None
                else {"outcome": "failed", "basis": "the factor–outcome correlation failed"}
            )
            state = row.state
            check = {
                "id": f"CC{len(state.get('causal_checks', [])) + 1}",
                "pair": [factor, outcome],
                "third": third,
                "dataset": plan["dataset"],
                "rows": plan["rows"],
                "r": r,
                "partial_r": partial,
                "executions": records,
                "verification": statuses,
                **verdict,
                "computational": True,
                "note": "an adjustment for one measured variable; it cannot rule out unmeasured "
                "confounders and never establishes causation",
                "actor": actor,
                "at": self._clock().isoformat(),
            }
            state.setdefault("causal_checks", []).append(check)
            row = self._save(row, state)
        return row, check

    async def compare(
        self,
        discovery_id: str,
        *,
        group: str | None,
        hypotheses: builtins.list[str] | None,
        scan_models: bool,
        actor: str,
        execution_id: str | None,
    ) -> dict[str, Any]:
        row = self.require(discovery_id)
        st = row.state
        try:
            out = (
                disc_compete.compare_group(st, group)
                if group
                else disc_compete.compare(st, hypotheses or [])
            )
        except KeyError as exc:
            raise ToolError("not_found", f"no group {group}", status=404) from exc
        if not out["hypotheses"]:
            raise ToolError("invalid_arguments", "no hypotheses to compare", status=422)
        if scan_models:
            out["model_discrimination"] = await self._scan_models(
                row, out, actor=actor, execution_id=execution_id
            )
        return out

    async def _scan_models(
        self,
        row: DiscoveryProjectRow,
        cmp: dict[str, Any],
        *,
        actor: str,
        execution_id: str | None,
    ) -> dict[str, Any]:
        if self.tools is None:
            return {"status": "unavailable", "reason": "the tool service is not configured"}
        st = row.state
        ids = {h["id"] for h in cmp["hypotheses"]}
        models = sorted(
            {m for h in st["hypotheses"] if h["id"] in ids for m in h.get("models", [])}
        )
        spec = st["spec"]
        kinds = {m["id"]: m["kind"] for m in spec.get("models", [])}
        origin = {
            "discovery_project": row.id,
            "comparison": sorted(ids),
            "research_id": row.research_id,
        }
        alg = [m for m in models if kinds.get(m) == "algebraic"]
        ode = [m for m in models if kinds.get(m) == "ode"]
        if len(alg) >= 2:
            scan = disc_compete.model_discrimination(spec, alg)
            if scan["reason"]:
                return {"status": "not_executable", "reason": scan["reason"]}
            rec = await self.tools.submit(
                "science.evaluate_model",
                scan["args"],
                actor=actor,
                origin=origin,
                within=execution_id,
            )
            if rec.status != "completed":
                return {"status": rec.status, "execution_id": rec.id, "error": rec.error}
            res = ((rec.result or {}).get("output") or {}).get("result") or {}
            return {
                "status": "completed",
                "method": "evaluate competing models over the recorded input range",
                "execution_id": rec.id,
                **disc_compete.interpret_discrimination(res, scan),
                "note": COMPUTATION_NOTE,
            }
        if len(ode) >= 2:
            from vector.discovery.investigate import Planner

            planner = Planner(disc_project.spec_of(st), st["knowledge_map"], self.available())
            trajectories: dict[str, dict[str, float]] = {}
            execs = {}
            target = None
            for m in ode:
                step = planner.model_fit({"model": m})[0]
                if not step["executable"]:
                    return {"status": "not_executable", "reason": f"{m}: {step['reason']}"}
                rec = await self.tools.submit(
                    step["tool"], step["args"], actor=actor, origin=origin, within=execution_id
                )
                execs[m] = rec.id
                res = ((rec.result or {}).get("output") or {}).get("result") or {}
                target = step.get("target")
                ys = (res.get("states") or {}).get(target) or []
                trajectories[m] = {
                    repr(float(t)): float(y) for t, y in zip(res.get("t") or [], ys, strict=False)
                }
            tol = float(spec.get("tolerance", 0.05))
            common = sorted(set.intersection(*(set(v) for v in trajectories.values())), key=float)
            differ = []
            for t in common:
                vals = [trajectories[m][t] for m in ode]
                scale = max(max(abs(v) for v in vals), 1e-12)
                if (max(vals) - min(vals)) / scale > tol:
                    differ.append({"t": float(t), "predictions": dict(zip(ode, vals, strict=True))})
            return {
                "status": "completed",
                "method": "simulate competing ODE models over the recorded time points",
                "executions": execs,
                "target": target,
                "differ_at": differ,
                "distinguishable_within_range": bool(differ),
                "basis": f"relative difference above {tol:g} at {len(differ)} of {len(common)} "
                "time points",
                "note": COMPUTATION_NOTE,
            }
        return {"status": "not_applicable", "reason": "fewer than two models of one kind"}

    def refine(
        self,
        discovery_id: str,
        hid: str,
        *,
        changes: dict[str, Any],
        reason: str,
        actor: str,
        evidence: builtins.list[str] | None = None,
    ) -> tuple[DiscoveryProjectRow, dict[str, Any], dict[str, Any]]:
        row = self.require(discovery_id)
        state = row.state
        self._hypothesis(state, hid)
        try:
            new, t = disc_refine.refine(
                state,
                hid,
                changes=changes,
                reason=reason,
                actor=actor,
                at=self._clock().isoformat(),
                evidence=evidence,
            )
        except disc_refine.RefinementError as exc:
            raise ToolError(exc.code, exc.message, status=422) from exc
        except lifecycle.TransitionRefused as exc:
            raise ToolError(
                exc.code,
                exc.message,
                status=403 if exc.code == "user_decision_required" else 409,
            ) from exc
        disc_project.replan(state, self.available(), only=[new["id"]])
        return self._save(row, state, [t]), new, t

    async def critique(
        self,
        discovery_id: str | None,
        *,
        hypotheses: builtins.list[str] | None,
        claim: str | None,
        mode: str,
        actor: str,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        assist: dict[str, Any] = {"status": "not_requested"}
        if discovery_id is None:
            if not claim:
                raise ToolError("invalid_arguments", "give a discovery_id or a claim", status=422)
            return disc_critic.critique_text(claim), assist
        row = self.require(discovery_id)
        st = row.state
        causal = st.get("causal") or disc_causal.analyse(st)
        result = (
            disc_critic.critique_text(claim, st, causal)
            if claim
            else disc_critic.critique(st, causal, targets=hypotheses)
        )
        if mode in ("model", "auto") and not claim:
            extra, assist = await self._model_json(
                "critique",
                disc_model.prompt(
                    "critique",
                    state=st,
                    language=row.language,
                    extra={
                        "rule_criticisms": [
                            {k: c[k] for k in ("category", "target", "message")}
                            for c in result["criticisms"][:30]
                        ]
                    },
                ),
                lambda raw: disc_model.parse_critique(raw, st),
                privacy=self._privacy(row),
                actor=actor,
            )
            if extra:
                result = disc_critic.merge_model(result, extra)
        record = {
            "at": self._clock().isoformat(),
            "actor": actor,
            "scope": result.get("scope"),
            "claim": (claim or "")[:500] or None,
            "verdict": result["verdict"],
            "counts": result["counts"],
            "criticisms": result["criticisms"][:60],
            "model_assist": {k: assist.get(k) for k in ("status", "provider", "model", "reason")},
        }
        row = self.require(discovery_id)
        state = row.state
        state["critiques"] = [*state.get("critiques", []), record][-10:]
        self._save(row, state)
        return result, assist

    def lineage(self, discovery_id: str, hid: str) -> builtins.list[dict[str, Any]]:
        st = self.require(discovery_id).state
        self._hypothesis(st, hid)
        return disc_refine.lineage(st, hid)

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
            f"{h['id']} [{h['status']}"
            + (", model-proposed, unverified" if h.get("origin") == "model" else "")
            + (f", v{h['version']}" if h.get("version", 1) > 1 else "")
            + f"] {h['statement']}"
            for h in st["hypotheses"]
            # superseded and rejected versions stay in the project, never in memory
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
    model_assist: dict[str, Any] = Field(default_factory=dict)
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


class GenerateArgs(Args):
    discovery_id: str = _ID
    # rules: explicit templates; model: also ask a reasoning model through the Model Router
    # (validated, labelled model proposals); auto: model when available, rules always
    mode: Literal["rules", "model", "auto"] = "rules"


async def _generate(a: GenerateArgs, ctx: ToolContext) -> GenerateOut:
    svc = _svc(ctx)
    row, added = svc.generate(a.discovery_id)
    assist: dict[str, Any] = {"status": "not_requested"}
    if a.mode in ("model", "auto"):
        row, more, assist = await svc.generate_model(a.discovery_id, actor=ctx.actor)
        added = [*added, *more]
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
        model_assist={k: v for k, v in assist.items() if k != "errors"},
        text=(
            f"{len(added)} new hypothesis(es); {len(st['hypotheses'])} in "
            f"{len(st['groups'])} competing group(s). Model assistance: "
            f"{assist.get('status')}{' (' + str(assist.get('reason')) + ')' if assist.get('reason') else ''}. "  # noqa: E501
            + NOT_A_DISCOVERY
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


# ---- Day 18 tools -------------------------------------------------------------------------------

_MODE = Literal["rules", "model", "auto"]
_VAR = Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,23}$")


class UnderstandArgs(Args):
    text: str = Field(min_length=1, max_length=20_000)
    domain: Literal[
        "physics",
        "chemistry",
        "biology",
        "earth_science",
        "mathematics",
        "engineering",
        "materials",
        "software",
        "data",
        "other",
    ] = "other"
    mode: _MODE = "rules"


class UnderstandOut(Out):
    frame: dict[str, Any]
    draft_spec: dict[str, Any]
    model_assist: dict[str, Any]
    text: str


class CausalArgs(Args):
    discovery_id: str = _ID
    pair: list[str] | None = Field(default=None, min_length=2, max_length=2)


class CausalOut(Out):
    discovery_id: str
    analysis: dict[str, Any]
    text: str


class CausalCheckArgs(Args):
    discovery_id: str = _ID
    factor: str = _VAR
    outcome: str = _VAR
    third: str = _VAR


class CausalCheckOut(Out):
    discovery_id: str
    check: dict[str, Any]
    text: str


class CompareArgs(Args):
    discovery_id: str = _ID
    group: str | None = Field(default=None, pattern=r"^HG[0-9]{1,3}$")
    hypotheses: list[str] | None = Field(default=None, min_length=2, max_length=12)
    scan_models: bool = False


class CompareOut(Out):
    discovery_id: str
    comparison: dict[str, Any]
    text: str


class RefineArgs(Args):
    discovery_id: str = _ID
    hypothesis: str = _HID
    reason: str = Field(min_length=3, max_length=2000)
    statement: str | None = Field(default=None, min_length=8, max_length=1000)
    conditions: str | None = Field(default=None, max_length=300)
    assumptions: list[str] | None = Field(default=None, max_length=12)
    evidence: list[str] = Field(default_factory=list, max_length=20)


class RefineOut(Out):
    discovery_id: str
    superseded: str
    hypothesis: dict[str, Any]
    transition: dict[str, Any]
    text: str


class CritiqueArgs(Args):
    discovery_id: str | None = Field(default=None, max_length=64)
    hypotheses: list[str] | None = Field(default=None, max_length=30)
    claim: str | None = Field(default=None, min_length=1, max_length=20_000)
    mode: _MODE = "rules"


class CritiqueOut(Out):
    discovery_id: str | None
    critique: dict[str, Any]
    model_assist: dict[str, Any]
    text: str


def _plain_sources(args: Any, out: Any) -> tuple[str, str, str | None, list[str]]:
    ref = getattr(out, "discovery_id", None) or "text"
    return ("tool", f"discovery:{ref}", None, [getattr(out, "text", "")])


async def _understand(a: UnderstandArgs, ctx: ToolContext) -> UnderstandOut:
    res = await _svc(ctx).understand(a.text, domain=a.domain, mode=a.mode, actor=ctx.actor)
    f = res["frame"]
    rels = "; ".join(
        f"{r['source_label']} → {r['target_label']} ({r['direction']}, {r['claim_type']}, "
        f"{r['asserted_as']})"
        for r in f["relationships"][:8]
    )
    return UnderstandOut(
        frame=_bounded(f, 120_000),
        draft_spec=res["draft_spec"],
        model_assist={k: v for k, v in res["model_assist"].items() if k != "errors"},
        text=(
            f"Understanding ({f['language']}, {f['method']}): objective type "
            f"{f['objective_type']}; {len(f['variables'])} variable(s); relationships: "
            f"{rels or 'none'}; {len(f['ambiguities'])} ambiguity(ies); missing: "
            + ", ".join(m["kind"] for m in f["missing_information"][:8])
            + ". The draft is not run; its statements are assumptions until classified."
        )[:3000],
    )


async def _causal(a: CausalArgs, ctx: ToolContext) -> CausalOut:
    an = _svc(ctx).causal(a.discovery_id, list(a.pair) if a.pair else None)
    lines = [
        f"{p['pair'][0]}–{p['pair'][1]}: {p['causal_status']} (causal reading "
        f"{'allowed in scope' if p['causal_claim_allowed'] else 'not allowed'}; confounders: "
        f"{', '.join(c['variable'] for c in p['potential_confounders'][:4]) or 'none recorded'})"
        for p in an["pairs"][:12]
    ]
    return CausalOut(
        discovery_id=a.discovery_id,
        analysis=_bounded(an),
        text=(
            "\n".join(lines) + f"\n{len(an['warnings'])} causal-overreach warning(s). " + an["note"]
        )[:3000],
    )


async def _causal_check(a: CausalCheckArgs, ctx: ToolContext) -> CausalCheckOut:
    row, c = await _svc(ctx).causal_check(
        a.discovery_id,
        a.factor,
        a.outcome,
        a.third,
        actor=ctx.actor,
        execution_id=ctx.execution_id or None,
    )
    return CausalCheckOut(
        discovery_id=row.id,
        check=c,
        text=f"{c['id']} {a.factor}–{a.outcome} adjusted for {a.third}: {c['outcome']} "
        f"({c['basis']}). {c['note']}"[:3000],
    )


async def _compare(a: CompareArgs, ctx: ToolContext) -> CompareOut:
    if not a.group and not a.hypotheses:
        raise ToolError("invalid_arguments", "give a group or two or more hypotheses", status=422)
    cmp = await _svc(ctx).compare(
        a.discovery_id,
        group=a.group,
        hypotheses=list(a.hypotheses or []) or None,
        scan_models=a.scan_models,
        actor=ctx.actor,
        execution_id=ctx.execution_id or None,
    )
    disc = [p for p in cmp["pairs"] if p["distinguishable"]]
    return CompareOut(
        discovery_id=a.discovery_id,
        comparison=_bounded(cmp),
        text=(
            f"Compared {len(cmp['hypotheses'])} hypothesis(es): {len(disc)} pair(s) with "
            f"discriminating predictions, {len(cmp['undistinguishable_pairs'])} not "
            f"distinguishable with the recorded predictions; {len(cmp['recommended_tests'])} "
            "discriminating test(s) designed"
            + (
                f"; model scan: {cmp['model_discrimination'].get('status')}"
                if "model_discrimination" in cmp
                else ""
            )
            + ". Nothing is resolved by comparison."
        )[:3000],
    )


async def _refine(a: RefineArgs, ctx: ToolContext) -> RefineOut:
    changes = {
        k: v
        for k, v in (
            ("statement", a.statement),
            ("conditions", a.conditions),
            ("assumptions", list(a.assumptions) if a.assumptions is not None else None),
        )
        if v is not None
    }
    row, new, t = _svc(ctx).refine(
        a.discovery_id,
        a.hypothesis,
        changes=changes,
        reason=a.reason,
        actor=ctx.actor,
        evidence=list(a.evidence),
    )
    return RefineOut(
        discovery_id=row.id,
        superseded=a.hypothesis,
        hypothesis={
            k: new.get(k)
            for k in (
                "id",
                "statement",
                "status",
                "version",
                "refines",
                "lineage",
                "refinement",
                "conditions",
            )
        },
        transition=t,
        text=f"{a.hypothesis} superseded by {new['id']} (version {new['version']}, proposed): "
        f"{a.reason[:300]}",
    )


async def _critique(a: CritiqueArgs, ctx: ToolContext) -> CritiqueOut:
    res, assist = await _svc(ctx).critique(
        a.discovery_id,
        hypotheses=list(a.hypotheses) if a.hypotheses else None,
        claim=a.claim,
        mode=a.mode,
        actor=ctx.actor,
    )
    top = "\n".join(
        f"{c['id']} [{c['severity']}, {c['category']}] {c['target']}: {c['message'][:200]}"
        for c in res["criticisms"][:12]
    )
    return CritiqueOut(
        discovery_id=a.discovery_id,
        critique=_bounded(res),
        model_assist={k: v for k, v in assist.items() if k != "errors"},
        text=(f"Critique: {res['verdict']} ({res['counts']}).\n{top}\n{res['note']}")[:3000],
    )


def reasoning_tools() -> list[Tool]:
    defs: list[tuple[str, str, str, type[Args], type[Out], Handler, str, float, str]] = [
        (
            UNDERSTAND,
            "Discovery Understand",
            "Understand an English or Arabic scientific problem description: objective and its "
            "type, variables and roles, relationships (direction; causal vs associational; "
            "observation, question or supposition), measurements, constraints, ambiguities and "
            "missing information, each grounded in its sentence; plus a draft specification "
            "(statements as assumptions, never as established). Optional model assistance "
            "(grounding-checked).",
            UnderstandArgs,
            UnderstandOut,
            _understand,
            "none",
            150.0,
            "partial",
        ),
        (
            CAUSAL_ANALYSIS,
            "Discovery Causal Analysis",
            "Causal status of each variable pair (association only, with mechanism, "
            "interventional support, contested), explicit causal assumptions with their status, "
            "potential confounders, alternative explanations and causal-overreach warnings. "
            "Correlation alone never yields a causal reading.",
            CausalArgs,
            CausalOut,
            _causal,
            "none",
            30.0,
            "implemented",
        ),
        (
            CAUSAL_CHECK,
            "Discovery Causal Check",
            "Check whether a measured third variable explains a factor–outcome association: "
            "three correlations and the partial correlation, each a separate Guardian-checked "
            "computation. Never establishes causation.",
            CausalCheckArgs,
            CausalCheckOut,
            _causal_check,
            "compute",
            120.0,
            "implemented",
        ),
        (
            COMPARE,
            "Discovery Compare Hypotheses",
            "Compare competing hypotheses: explanatory coverage, consistency, evidence balance "
            "(computational vs empirical), discriminating and shared predictions, and "
            "discriminating tests with outcome tables; optionally scan competing models through "
            "science.evaluate_model or science.simulate_ode to find where they differ.",
            CompareArgs,
            CompareOut,
            _compare,
            "compute",
            180.0,
            "implemented",
        ),
        (
            REFINE,
            "Discovery Refine Hypothesis",
            "Refine a hypothesis: a new version (new id) with the change, the reason and the "
            "evidence recorded; the old version is superseded, never deleted. Superseding a "
            "rejected or confirmed hypothesis needs the user.",
            RefineArgs,
            RefineOut,
            _refine,
            "compute",
            30.0,
            "implemented",
        ),
        (
            CRITIQUE,
            "Discovery Critique",
            "Scientific Critic: structured criticism of a project's hypotheses or of a free-text "
            "conclusion (unsupported conclusions, overconfidence, unsupported assumptions, logical "
            "errors, causal overreach, alternative explanations, missing evidence, scope, novelty "
            "claims, unverified numbers). Optional model criticisms, validated and labelled.",
            CritiqueArgs,
            CritiqueOut,
            _critique,
            "compute",
            150.0,
            "implemented",
        ),
    ]
    tools = []
    for tid, name, desc, a_model, o_model, handler, side, timeout, status in defs:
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
            status=status,
            note="Rule-based extraction; a model may add grounded elements (tested with mock "
            "providers only)."
            if tid == UNDERSTAND
            else "",
            timeout_s=timeout,
            limits=Limits(max_input_bytes=200_000, max_output_bytes=400_000),
            idempotent=side == "none",
            documentation=desc + _DOC,
        )
        tools.append(Tool(d, a_model, o_model, handler, _scopes(tid), _plain_sources, _health))
    return tools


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
            GenerateArgs,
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
    tools: list[Tool] = []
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
            note="Rule-based gap, contradiction and hypothesis generation; optional "
            "model-proposed hypotheses (validated, labelled, tested with mock providers only)."
            if tid == GENERATE_HYPOTHESES
            else "Rule-based gap, contradiction and hypothesis generation."
            if tid == START
            else "Computational steps only; literature, measurements and experiments are not run."
            if tid == INVESTIGATE
            else "",
            timeout_s=timeout,
            limits=Limits(max_input_bytes=400_000, max_output_bytes=400_000),
            idempotent=side == "none",
            documentation=desc + _DOC,
        )
        tools.append(Tool(d, a_model, o_model, handler, _scopes(tid), _sources, _health))
    return [*tools, *reasoning_tools(), *dataset_tools()]

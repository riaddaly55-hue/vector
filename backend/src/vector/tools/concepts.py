"""Concept-to-Reality tools (Day 19): ``concepts.create``, ``concepts.decompose``,
``concepts.assess``, ``concepts.generate_architectures``, ``concepts.evaluate``,
``concepts.plan_prototype``, ``concepts.inspect``, ``concepts.report`` and
``concepts.update_status``.

The engine (``vector.concepts``) is a pure library. This service stores concept projects
(``concept_project``, ``concept_transition``), keeps the version history of each
specification, optionally imports a research project's evidence (as ``research_finding``
evidence with its reference), and runs evaluations: every calculation, simulation,
engineering analysis and discovery project is a separate tool call (``science.evaluate_model``,
``science.simulate_ode``, ``engineering.analyze``, ``discovery.start``) through the tool service
as the same actor, so Guardian decides each one and each has its own audit record. Literature
searches are proposed, never started; measurements and experiments are never run; nothing is
built or bought.

All tools need the R0 capability ``concepts.analysis``. A major change to a specification and
the ``rejected`` and ``demonstrated_in_scope`` transitions are for the user only.
"""

from __future__ import annotations

import asyncio
import builtins
import json
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import Field, model_validator

from vector.concepts import TOOL_IDS, lifecycle
from vector.concepts import architectures as c_arch
from vector.concepts import assess as c_assess
from vector.concepts import dimensions as c_dims
from vector.concepts import evaluate as c_eval
from vector.concepts import evidence as c_evidence
from vector.concepts import intake as c_intake
from vector.concepts import investigate as c_inv
from vector.concepts import modelassist as c_model
from vector.concepts import parameters as c_params
from vector.concepts import project as c_project
from vector.concepts import prototype as c_proto
from vector.concepts import report as c_report
from vector.concepts import research as c_research
from vector.concepts.spec import ConceptSpec
from vector.memory.models import SourceRef, strictest
from vector.persistence.models import ConceptProjectRow, ConceptTransitionRow
from vector.persistence.ports import Store
from vector.tools.base import Args, Handler, Out, Tool, ToolContext, define
from vector.tools.models import Limits, ToolError

(CREATE, DECOMPOSE, ASSESS, ARCHITECTURES, EVALUATE, PROTOTYPE, INSPECT, REPORT) = TOOL_IDS
UPDATE_STATUS = "concepts.update_status"
ASSIST = "concepts.assist"
RESEARCH = "concepts.research"
ALL_TOOL_IDS = (*TOOL_IDS, UPDATE_STATUS, ASSIST, RESEARCH)
CAPABILITY = "concepts.analysis"
MAX_STEPS = 8
MAX_IMPORTED = 60
MAX_RESEARCH_STARTS = 3  # research runs one call may start
MAX_MODEL_RUNS_KEPT = 20
MODEL_TIMEOUT_S = 120
NOT_AN_INVENTION = (
    "This is an investigation, not an invention: completing a report, a calculation or a "
    "simulation does not show that the concept works."
)
SECTIONS = (
    "overview",
    "spec",
    "explicit_vs_inferred",
    "decomposition",
    "parameters",
    "assessment",
    "architectures",
    "plan",
    "results",
    "evaluation",
    "prototype",
    "history",
    "lifecycle",
    "links",
    "dimensions",
    "evidence",
    "research_tasks",
    "model_runs",
    "model_proposals",
)


def _bounded(data: Any, limit: int = 150_000) -> Any:
    text = json.dumps(data, ensure_ascii=False, default=str)
    if len(text) <= limit:
        return data
    return {"truncated": True, "size": len(text), "preview": text[:limit]}


def _user(actor: str) -> bool:
    return actor.startswith("user:")


def decomposition(spec: dict[str, Any]) -> dict[str, Any]:
    """Functions -> requirements -> targets, with constraints, inputs and unknowns."""
    reqs = spec.get("requirements", [])
    tree = []
    for f in [r for r in reqs if r.get("kind") == "function"]:
        tree.append(
            {
                "requirement": f["id"],
                "text": f["text"],
                "function_classes": c_assess.function_keys_for(spec, f),
                "targets": [
                    {"id": r["id"], "target": r["target"], "origin": r.get("origin")}
                    for r in reqs
                    if r.get("function") == f["id"] and r.get("target")
                ],
            }
        )
    unattached = [
        {"id": r["id"], "target": r.get("target"), "text": r["text"]}
        for r in reqs
        if r.get("kind") != "function" and not r.get("function")
    ]
    return {
        "functions": tree,
        "unattached_requirements": unattached,
        "constraints": [
            {"id": c["id"], "target": c.get("target"), "text": c["text"]}
            for c in spec.get("constraints", [])
        ],
        "inputs": [i["text"] for i in spec.get("inputs", [])],
        "environment": [e["text"] for e in spec.get("environment", [])],
        "unknowns": [u["text"] for u in spec.get("unknowns", [])],
        "parameters": c_params.summary(spec),
    }


class ConceptService:
    """Stores concept projects and runs their evaluations. ``tools`` is set once the tool
    service exists (the service and the tools refer to each other)."""

    def __init__(
        self,
        store: Store,
        *,
        tools: Any = None,
        router: Any = None,
        research: Any = None,
        research_enabled: bool = True,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.store = store
        self.tools = tools  # vector.tools.service.ToolService
        self.router = router  # vector.router.ModelRouter (optional model assistance)
        self.research = research  # vector.research.ResearchEngine (optional)
        self.research_enabled = research_enabled
        self._clock = clock or (lambda: datetime.now(UTC))
        self._lock = asyncio.Lock()

    def available(self) -> set[str]:
        """Engines that are operational now (health, not authorization: Guardian still
        decides every call)."""
        if self.tools is None:
            return set()
        return {
            h["tool_id"]
            for h in self.tools.health()
            if h["operational"] and h["tool_id"] in c_inv.COMPUTATIONAL
        }

    # ---- storage ----------------------------------------------------------------------------

    def get(self, concept_id: str) -> ConceptProjectRow | None:
        with self.store.read() as uow:
            return uow.concepts.get_project(concept_id)

    def require(self, concept_id: str) -> ConceptProjectRow:
        row = self.get(concept_id)
        if row is None:
            raise ToolError("not_found", "concept project not found", status=404)
        return row

    def list(self, *, limit: int = 50, offset: int = 0) -> builtins.list[ConceptProjectRow]:
        with self.store.read() as uow:
            return list(uow.concepts.projects(limit=limit, offset=offset))

    def transitions(self, concept_id: str) -> builtins.list[ConceptTransitionRow]:
        self.require(concept_id)
        with self.store.read() as uow:
            return list(uow.concepts.transitions(concept_id))

    def remember(
        self, concept_id: str, *, project_id: str, actor: str, memory: Any
    ) -> dict[str, Any]:
        """Reference a concept investigation from a project's memory (the user's action only):
        one system record with its state, classification, counts and the concept id, spec
        digest and tool execution in provenance."""
        if not actor.startswith("user:"):
            raise ToolError("forbidden", "only the user can add concept memories", status=403)
        if memory is None:
            raise ToolError("unavailable", "the memory engine is not configured", status=503)
        row = self.require(concept_id)
        with self.store.read() as uow:
            project = uow.projects.get(project_id)
        if project is None:
            raise ToolError("not_found", "project not found", status=404)
        o = overview(row)
        summary = (
            f"state {o['status_label']}, spec v{o['spec_version']}; classification "
            f"{o['classification'] or 'not assessed'}; {o['requirements']} requirement(s), "
            f"{o['constraints']} constraint(s), {o['unknowns']} unknown(s), {o['conflicts']} "
            f"principle conflict(s), {o['gaps']} gap(s), {o['architectures']} architecture(s)"
        )
        refs = {
            "concept": row.id,
            "spec_digest": row.spec_digest,
            **({"execution_id": row.execution_id} if row.execution_id else {}),
        }
        report = memory.observe_concept(
            SourceRef(
                source_kind="concept",
                project_id=project_id,
                privacy=strictest("personal", str(project.metadata.get("privacy", "personal"))),
            ),
            name=row.name,
            refs=refs,
            summary=summary,
        )
        return {"concept_id": row.id, "project_id": project_id, **report.as_dict()}

    def delete(self, concept_id: str, *, actor: str) -> None:
        if not _user(actor):
            raise ToolError("forbidden", "only the user can delete a concept project", status=403)
        with self.store.transaction() as uow:
            if not uow.concepts.delete_project(concept_id):
                raise ToolError("not_found", "concept project not found", status=404)

    def _record(
        self, state: dict[str, Any], target: str, *, actor: str, reason: str, **extra: Any
    ) -> dict[str, Any]:
        t = {
            "from": state["status"],
            "to": target,
            "actor": actor,
            "reason": reason,
            "spec_version": state["version"],
            "at": self._clock().isoformat(),
            **extra,
        }
        state["status"] = target
        state.setdefault("lifecycle", []).append(t)
        return t

    def _advance(
        self, state: dict[str, Any], targets: builtins.list[str], *, actor: str, reason: str
    ) -> builtins.list[dict[str, Any]]:
        """Automatic forward moves only (never backwards, never to a user-only state)."""
        out = []
        for target in targets:
            cur = state["status"]
            if cur in ("rejected", "demonstrated_in_scope", "inconclusive"):
                break
            order = lifecycle.STATES.index
            if order(target) <= order(cur) or target in lifecycle.USER_ONLY:
                continue
            if lifecycle.check(cur, target, by_user=False, spec=state["spec"]) is None:
                out.append(self._record(state, target, actor=actor, reason=reason))
        return out

    def _save(
        self,
        row: ConceptProjectRow,
        state: dict[str, Any],
        transitions: builtins.list[dict[str, Any]] | None = None,
    ) -> ConceptProjectRow:
        new = row.model_copy(
            update={
                "state": state,
                "status": state["status"],
                "version": row.version + 1,
                "updated_at": self._clock(),
                "spec_digest": c_project.digest(state["spec"]),
                "name": state["spec"]["title"][:200],
                "language": state["spec"].get("language", "en"),
            }
        )
        with self.store.transaction() as uow:
            if not uow.concepts.update_project(new, expected_version=row.version):
                raise ToolError("conflict", "the concept changed meanwhile; retry", status=409)
            for t in transitions or []:
                uow.concepts.insert_transition(
                    ConceptTransitionRow(
                        id=str(uuid.uuid4()),
                        concept_id=row.id,
                        from_status=t["from"],
                        to_status=t["to"],
                        actor=t["actor"],
                        record=t,
                        created_at=self._clock(),
                    )
                )
        return new

    @staticmethod
    def _open(row: ConceptProjectRow) -> dict[str, Any]:
        st = row.state
        if st["status"] == "rejected":
            raise ToolError(
                "invalid_state",
                "the concept was rejected; the user must re-open it (status 'structured')",
                status=409,
            )
        return st

    @staticmethod
    def _not_hazardous(st: dict[str, Any]) -> None:
        if "hazardous_application" in st["spec"].get("flags", []):
            raise ToolError(
                "hazardous_application",
                "the concept describes a hazardous application (weapons, explosives or "
                "similar); architectures, evaluations and prototype plans are not produced",
                status=422,
            )

    # ---- operations -------------------------------------------------------------------------

    @staticmethod
    def _draft(
        text: str | None, spec: ConceptSpec | None, title: str | None
    ) -> tuple[dict[str, Any], str]:
        if spec is not None:
            return spec.model_dump(mode="json"), "structured specification supplied"
        assert text is not None
        return (
            c_intake.draft(text, title=title),
            "drafted from the idea by the intake rules (inferred elements unconfirmed)",
        )

    def create(
        self,
        *,
        text: str | None,
        spec: ConceptSpec | None,
        title: str | None,
        actor: str,
        execution_id: str | None,
        data: dict[str, Any] | None = None,
        how: str | None = None,
        model_runs: builtins.list[dict[str, Any]] | None = None,
    ) -> ConceptProjectRow:
        if data is None:
            data, how = self._draft(text, spec, title)
        now = self._clock()
        state = c_project.new(data, actor=actor, at=now.isoformat())
        state["status"] = "submitted"
        how = how or "structured specification supplied"
        state["origin"] = {"actor": actor, "tool_execution": execution_id, "intake": how}
        state["links"] = {"discovery": [], "research": []}
        state["privacy"] = "personal"
        state["model_runs"] = list(model_runs or [])
        t = self._record(state, "structured", actor=actor, reason=how)
        row = ConceptProjectRow(
            id=str(uuid.uuid4()),
            name=state["spec"]["title"][:200],
            language=state["spec"].get("language", "en"),
            status=state["status"],
            spec_digest=c_project.digest(state["spec"]),
            execution_id=execution_id,
            actor=actor,
            version=1,
            state=state,
            created_at=now,
            updated_at=now,
        )
        with self.store.transaction() as uow:
            uow.concepts.insert_project(row)
            uow.concepts.insert_transition(
                ConceptTransitionRow(
                    id=str(uuid.uuid4()),
                    concept_id=row.id,
                    from_status="submitted",
                    to_status="structured",
                    actor=actor,
                    record=t,
                    created_at=now,
                )
            )
        return row

    def correct(
        self, concept_id: str, corrections: dict[str, Any], *, actor: str, reason: str
    ) -> tuple[ConceptProjectRow, str, dict[str, Any]]:
        row = self.require(concept_id)
        state = row.state
        try:
            new_spec = c_project.correct(state["spec"], corrections)
            st, kind, diff = c_project.update(
                state,
                new_spec,
                actor=actor,
                by_user=_user(actor),
                reason=reason,
                at=self._clock().isoformat(),
            )
        except PermissionError as exc:
            raise ToolError("user_decision_required", str(exc), status=403) from exc
        except ValueError as exc:
            raise ToolError("invalid_correction", str(exc)[:500], status=422) from exc
        transitions = []
        if kind == "major" and st["status"] != "structured":
            transitions.append(
                self._record(
                    st,
                    "structured",
                    actor=actor,
                    reason=f"major change (spec v{st['version']}): {reason}"[:500],
                )
            )
        return self._save(row, st, transitions), kind, diff

    async def assess(
        self,
        concept_id: str,
        *,
        actor: str,
        execution_id: str | None,
        research_id: str | None = None,
        discovery: bool = False,
    ) -> ConceptProjectRow:
        row = self.require(concept_id)
        state = self._open(row)
        if research_id is not None:
            items = self._research_items(research_id, None)
            state, _ids = self._add_research_evidence(
                state,
                items,
                actor=actor,
                reason=f"imported {len(items)} research evidence item(s) from {research_id}",
            )
            state["links"]["research"] = sorted({*state["links"]["research"], research_id})
        result = c_assess.assess(state["spec"])
        state["assessment"] = result
        transitions = self._advance(
            state,
            ["under_investigation", "scientific_assessment_complete"],
            actor=actor,
            reason="scientific assessment: " + result["classification"]["classification"],
        )
        if discovery:
            if self.tools is None:
                raise ToolError("unavailable", "the tool service is not configured", status=503)
            args = {"spec": c_inv.discovery_spec(state["spec"], result)}
            rec = await self.tools.submit(
                c_inv.DISCOVERY,
                args,
                actor=actor,
                origin={"concept_project": row.id, "purpose": "scientific questions"},
                within=execution_id,
            )
            out = (rec.result or {}).get("output") or {}
            state["links"]["discovery"].append(
                {
                    "execution_id": rec.id,
                    "status": rec.status,
                    "discovery_id": out.get("discovery_id"),
                    "error": rec.error or None,
                    "at": self._clock().isoformat(),
                }
            )
        return self._save(row, state, transitions)

    def generate_architectures(self, concept_id: str, *, actor: str) -> ConceptProjectRow:
        row = self.require(concept_id)
        state = self._open(row)
        self._not_hazardous(state)
        if state.get("assessment") is None:
            state["assessment"] = c_assess.assess(state["spec"])
        archs = c_arch.generate(state["spec"])
        prop = (state.get("model_proposals") or {}).get("architectures")
        if prop:  # earlier model proposals stay candidates (re-structured for the current spec)
            archs += c_arch.from_model(state["spec"], prop["accepted"], archs, prop["provenance"])
        state["architectures"] = archs
        state["evaluation"] = None
        state["prototype"] = None
        transitions = self._advance(
            state,
            ["under_investigation", "scientific_assessment_complete", "architectures_proposed"],
            actor=actor,
            reason=f"{len(archs)} candidate architecture(s) proposed",
        )
        return self._save(row, state, transitions)

    async def evaluate(
        self,
        concept_id: str,
        *,
        actor: str,
        execution_id: str | None,
        steps: builtins.list[str] | None = None,
        architectures: builtins.list[str] | None = None,
    ) -> tuple[ConceptProjectRow, builtins.list[dict[str, Any]]]:
        if self.tools is None:
            raise ToolError("unavailable", "the tool service is not configured", status=503)
        async with self._lock:
            row = self.require(concept_id)
            state = self._open(row)
            self._not_hazardous(state)
            if state.get("assessment") is None:
                state["assessment"] = c_assess.assess(state["spec"])
            if state.get("architectures") is None:
                state["architectures"] = c_arch.generate(state["spec"])
            archs = state["architectures"]
            if architectures:
                unknown = sorted(set(architectures) - {a["id"] for a in archs})
                if unknown:
                    raise ToolError(
                        "not_found", f"no architecture {', '.join(unknown)}", status=404
                    )
            scope = [a for a in archs if not architectures or a["id"] in architectures]
            plan = c_inv.plan(state["spec"], scope, self.available(), state["assessment"])
            state["plan"] = plan
            chosen = [s for s in plan if steps is None or s["id"] in steps]
            if steps is not None:
                unknown = sorted(set(steps) - {s["id"] for s in plan})
                if unknown:
                    raise ToolError("not_found", f"no step {', '.join(unknown)}", status=404)
                blocked = [f"{s['id']}: {s['reason']}" for s in chosen if not s["executable"]]
                if blocked:
                    raise ToolError("not_executable", "; ".join(blocked)[:500], status=422)
            run = [s for s in chosen if s["executable"]][:MAX_STEPS]
            results = [
                r for r in (state.get("results") or []) if r.get("spec_version") == state["version"]
            ]
            new: builtins.list[dict[str, Any]] = []
            for s in run:
                rec = await self.tools.submit(
                    s["tool"],
                    s["args"],
                    actor=actor,
                    origin={"concept_project": row.id, "step": s["id"]},
                    within=execution_id,
                )
                r = c_inv.interpret(
                    s,
                    {
                        "execution_id": rec.id,
                        "status": rec.status,
                        "output": (rec.result or {}).get("output"),
                        "error": rec.error
                        or ({"code": rec.status} if rec.status != "completed" else None),
                    },
                )
                r["spec_version"] = state["version"]
                r["recorded_at"] = self._clock().isoformat()
                # a re-run replaces the earlier result of the same step and architecture
                results = [
                    x
                    for x in results
                    if not (
                        x["step"] == r["step"] and x.get("architecture") == r.get("architecture")
                    )
                ]
                results.append(r)
                new.append(r)
            state["results"] = results
            state["evaluation"] = c_eval.evaluate(
                state["spec"], archs, results, state["assessment"]
            )
            targets = ["under_investigation", "scientific_assessment_complete"]
            targets.append("architectures_proposed")
            ok = [r for r in new if r["outcome"] not in ("failed", "inconclusive")]
            if any(r["method"] in ("calculation", "simulation") for r in ok):
                targets.append("computationally_evaluated")
            if any(r["method"] == "engineering_analysis" for r in ok):
                targets.append("engineering_assessment_complete")
            transitions = self._advance(
                state,
                targets,
                actor=actor,
                reason=f"evaluation: {len(new)} tool call(s), {len(ok)} completed",
            )
            row = self._save(row, state, transitions)
        return row, new

    def plan_prototype(
        self, concept_id: str, *, actor: str, architecture: str | None
    ) -> ConceptProjectRow:
        row = self.require(concept_id)
        state = self._open(row)
        if state.get("assessment") is None:
            state["assessment"] = c_assess.assess(state["spec"])
        archs = state.get("architectures")
        if archs is None and "hazardous_application" not in state["spec"].get("flags", []):
            archs = state["architectures"] = c_arch.generate(state["spec"])
        plan = c_proto.plan(
            state["spec"], state["assessment"], archs or [], state.get("evaluation"), architecture
        )
        state["prototype"] = plan
        transitions = []
        if plan["status"] == "proposed":
            transitions = self._advance(
                state,
                [
                    "under_investigation",
                    "scientific_assessment_complete",
                    "architectures_proposed",
                    "prototype_plan_proposed",
                ],
                actor=actor,
                reason="staged prototype roadmap proposed (documents only)",
            )
        return self._save(row, state, transitions)

    def update_status(
        self,
        concept_id: str,
        status: str,
        *,
        actor: str,
        reason: str,
        evidence: builtins.list[str],
        scope: str,
    ) -> tuple[ConceptProjectRow, dict[str, Any]]:
        row = self.require(concept_id)
        state = row.state
        why = lifecycle.check(
            state["status"],
            status,
            by_user=_user(actor),
            spec=state["spec"],
            evidence=evidence,
            scope=scope,
        )
        if why is not None:
            code = "user_decision_required" if "only the user" in why else "invalid_transition"
            raise ToolError(code, why, status=403 if code == "user_decision_required" else 409)
        t = self._record(state, status, actor=actor, reason=reason, evidence=evidence, scope=scope)
        return self._save(row, state, [t]), t

    # ---- Day 19.1: model assistance (Model Router) --------------------------------------------

    def _privacy(self, state: dict[str, Any]) -> str:
        """The concept's privacy, made stricter by every linked research project."""
        levels = [str(state.get("privacy") or "personal")]
        ids = state.get("links", {}).get("research", [])
        if ids:
            with self.store.read() as uow:
                for rid in ids:
                    r = uow.research.get_research(rid)
                    if r is not None:
                        levels.append(r.privacy)
        return strictest(*levels)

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
        """One model task through the Model Router (routing policy, privacy, spending budget and
        Guardian all apply), with one repair round for output that fails validation. Never
        raises for an unavailable, refused or failing model: the caller gets ``(None, meta)``
        with ``status`` and ``reason`` and keeps the rule-based result."""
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
                max_output_tokens=3000,
            )
            parts: list[str] = []
            size = 0
            try:
                async for ev in self.router.stream(
                    route, messages, system=c_model.SYSTEM, actor=actor, timeout_s=MODEL_TIMEOUT_S
                ):
                    if isinstance(ev, RouteAttempt):
                        meta["decision_ids"].append(ev.decision_id)
                        meta["provider"], meta["model"] = ev.provider, ev.model
                    elif isinstance(ev, TextDelta):
                        size += len(ev.text)
                        if size > c_model.MAX_RAW:  # bounded: stop reading an oversized answer
                            break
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
            except c_model.ModelOutputError as exc:
                errors += [f"attempt {attempt + 1}: {e}" for e in exc.errors]
                messages = [
                    *messages,
                    ChatMessage(role="assistant", content=(raw or "(empty)")[:8000]),
                    ChatMessage(role="user", content=c_model.repair_prompt(exc.errors)),
                ]
                continue
            meta.update(status="completed", attempts=attempt + 1, errors=errors)
            meta["decision_ids"] = list(dict.fromkeys(meta["decision_ids"]))
            return result, meta
        meta.update(status="invalid_output", reason="; ".join(errors)[:600], errors=errors[:10])
        meta["decision_ids"] = list(dict.fromkeys(meta["decision_ids"]))
        return None, meta

    def _run_record(self, meta: dict[str, Any], actor: str, **extra: Any) -> dict[str, Any]:
        rec = {
            k: meta.get(k)
            for k in ("task", "status", "reason", "provider", "model", "decision_ids", "attempts")
        }
        rec["fallback"] = "rule-based result kept" if meta.get("status") != "completed" else None
        return {**rec, **extra, "at": self._clock().isoformat(), "actor": actor}

    @staticmethod
    def _provenance(meta: dict[str, Any]) -> dict[str, Any]:
        return {
            "decision_id": (meta.get("decision_ids") or [None])[-1],
            "provider": meta.get("provider"),
            "model": meta.get("model"),
        }

    async def create_assisted(
        self,
        *,
        text: str | None,
        spec: ConceptSpec | None,
        title: str | None,
        actor: str,
        execution_id: str | None,
        mode: str,
    ) -> tuple[ConceptProjectRow, dict[str, Any]]:
        """Create with optional model interpretation (``auto`` or ``model``): accepted
        proposals enter the first version as inferred, unconfirmed elements with model
        provenance; anything else keeps the rule-based draft."""
        data, how = self._draft(text, spec, title)
        assist: dict[str, Any] = {"status": "not_requested"}
        runs: builtins.list[dict[str, Any]] = []
        if mode in ("auto", "model"):
            res, meta = await self._model_json(
                "interpretation",
                c_model.prompt("interpretation", data),
                lambda raw: c_model.parse("interpretation", raw, data),
                privacy="personal",
                actor=actor,
            )
            accepted = rejected = 0
            if res is not None:
                add = c_model.merge(data, res["accepted"], self._provenance(meta))
                try:
                    data = c_project.correct(data, {"add": add})
                    how = f"{how}; model interpretation merged as inferred, unconfirmed elements"
                    accepted = sum(len(v) for v in res["accepted"].values())
                    rejected = len(res["rejected"])
                except ValueError as exc:  # the merged spec must still validate
                    meta.update(status="invalid_output", reason=f"merge failed: {exc}"[:300])
            assist = {**meta, "accepted": accepted, "rejected": rejected,
                      "rejected_items": (res or {}).get("rejected", [])[:20]}  # fmt: skip
            runs.append(self._run_record(meta, actor, accepted=accepted, rejected=rejected))
        row = self.create(
            text=text,
            spec=spec,
            title=title,
            actor=actor,
            execution_id=execution_id,
            data=data,
            how=how,
            model_runs=runs,
        )
        return row, assist

    async def assist(
        self,
        concept_id: str,
        *,
        tasks: builtins.list[str],
        actor: str,
    ) -> tuple[ConceptProjectRow, dict[str, Any]]:
        """Run model tasks and keep their validated proposals. Interpretation proposals are
        stored for the user to apply; architecture proposals join the candidates (as model
        proposals, never selected). Failures fall back to the rule-based results."""
        row = self.require(concept_id)
        state = self._open(row)
        out: dict[str, Any] = {}
        privacy = self._privacy(state)
        spec = state["spec"]
        for task in dict.fromkeys(tasks):
            if task == "architectures":
                self._not_hazardous(state)
                assessment = state.get("assessment") or c_assess.assess(spec)
                archs = state.get("architectures") or c_arch.generate(spec)
                res, meta = await self._model_json(
                    task,
                    c_model.prompt(task, spec, assessment=assessment, archs=archs),
                    lambda raw: c_model.parse("architectures", raw, spec),
                    privacy=privacy,
                    actor=actor,
                )
            else:
                res, meta = await self._model_json(
                    task,
                    c_model.prompt(task, spec),
                    lambda raw: c_model.parse("interpretation", raw, spec),
                    privacy=privacy,
                    actor=actor,
                )
            out[task] = {**meta, "result": res}
        # the model calls took time: apply to the current state (version-checked save)
        row = self.require(concept_id)
        state = self._open(row)
        transitions: builtins.list[dict[str, Any]] = []
        summary: dict[str, Any] = {}
        for task, r in out.items():
            res = r.pop("result")
            accepted = (
                len(res["accepted"])
                if res and task == "architectures"
                else (sum(len(v) for v in res["accepted"].values()) if res else 0)
            )
            rejected = len(res["rejected"]) if res else 0
            prov = self._provenance(r)
            if res is not None and task == "interpretation":
                state.setdefault("model_proposals", {})["interpretation"] = {
                    "accepted": res["accepted"],
                    "rejected": res["rejected"][:40],
                    "provenance": prov,
                    "spec_version": state["version"],
                    "applied": False,
                    "note": "proposals only: the user applies them (concepts.assist "
                    "action 'apply'); they enter as inferred, unconfirmed elements",
                }
            if res is not None and task == "architectures":
                state.setdefault("model_proposals", {})["architectures"] = {
                    "accepted": res["accepted"],
                    "rejected": res["rejected"][:40],
                    "provenance": prov,
                }
                if state.get("assessment") is None:
                    state["assessment"] = c_assess.assess(state["spec"])
                base = [
                    a
                    for a in (state.get("architectures") or c_arch.generate(state["spec"]))
                    if a.get("origin") != "model"
                ]
                added = c_arch.from_model(state["spec"], res["accepted"], base, prov)
                state["architectures"] = base + added
                state["evaluation"] = None
                state["prototype"] = None
                r["architectures_added"] = [a["id"] for a in added]
                accepted = len(added)
                transitions += self._advance(
                    state,
                    ["under_investigation", "scientific_assessment_complete",
                     "architectures_proposed"],
                    actor=actor,
                    reason=f"{len(added)} model-proposed architecture(s) added (unverified)",
                )  # fmt: skip
            rec = self._run_record(r, actor, accepted=accepted, rejected=rejected)
            state["model_runs"] = [*(state.get("model_runs") or []), rec][-MAX_MODEL_RUNS_KEPT:]
            summary[task] = {
                **{k: r.get(k) for k in ("status", "reason", "provider", "model",
                                         "decision_ids", "attempts", "architectures_added")},
                "accepted": accepted,
                "rejected": rejected,
                "rejected_items": (res or {}).get("rejected", [])[:20],
                "fallback": rec["fallback"],
            }  # fmt: skip
        return self._save(row, state, transitions), summary

    def apply_interpretation(
        self, concept_id: str, *, actor: str
    ) -> tuple[ConceptProjectRow, str, dict[str, Any]]:
        """Apply the stored interpretation proposals (user only: new functions or requirements
        are a major change). They enter as inferred, unconfirmed elements."""
        row = self.require(concept_id)
        state = self._open(row)
        prop = (state.get("model_proposals") or {}).get("interpretation")
        if not prop or prop.get("applied"):
            raise ToolError("not_found", "no unapplied interpretation proposals", status=404)
        if not _user(actor):
            raise ToolError(
                "user_decision_required",
                "applying model proposals to the specification needs the user",
                status=403,
            )
        add = c_model.merge(state["spec"], prop["accepted"], prop["provenance"])
        row, kind, diff = self.correct(
            concept_id,
            {"add": add},
            actor=actor,
            reason="applied model interpretation proposals (inferred, unconfirmed)",
        )
        st = row.state
        st["model_proposals"]["interpretation"]["applied"] = True
        return self._save(row, st), kind, diff

    # ---- Day 19.1: research tasks ----------------------------------------------------------------

    def research_plan(self, concept_id: str, *, actor: str) -> ConceptProjectRow:
        row = self.require(concept_id)
        state = self._open(row)
        if state.get("assessment") is None:
            state["assessment"] = c_assess.assess(state["spec"])
        old = {t["question"]: t for t in state.get("research_tasks") or []}
        tasks = c_research.tasks(state["spec"], state["assessment"], state.get("architectures"))
        for t in tasks:  # keep the links and imports of an unchanged task
            prev = old.get(t["question"])
            if prev:
                for k in ("status", "research_id", "imported_evidence", "run_status", "error"):
                    if prev.get(k) is not None:
                        t[k] = prev[k]
        state["research_tasks"] = tasks
        return self._save(row, state)

    async def research_start(
        self, concept_id: str, task_ids: builtins.list[str], *, actor: str
    ) -> ConceptProjectRow:
        """Start a research run for each task (user only; at most three per call). The
        research engine retrieves sources only through its own Guardian-checked tools and
        source restrictions; network retrievals wait for the user's approval there."""
        if not _user(actor):
            raise ToolError(
                "user_decision_required",
                "research reads external sources: only the user starts it",
                status=403,
            )
        if not self.research_enabled:
            raise ToolError("research_disabled", "research is disabled in this profile", status=403)
        if self.research is None:
            raise ToolError("unavailable", "the research engine is not configured", status=503)
        if len(task_ids) > MAX_RESEARCH_STARTS:
            raise ToolError(
                "limit_exceeded",
                f"at most {MAX_RESEARCH_STARTS} research runs per call",
                status=422,
            )
        row = self.require(concept_id)
        state = self._open(row)
        tasks = {t["id"]: t for t in state.get("research_tasks") or []}
        unknown = sorted(set(task_ids) - set(tasks))
        if unknown:
            raise ToolError("not_found", f"no research task {', '.join(unknown)}", status=404)
        privacy = self._privacy(state)
        started: dict[str, dict[str, Any]] = {}
        for tid in task_ids:
            t = tasks[tid]
            if t.get("research_id"):
                started[tid] = {"status": t["status"], "research_id": t["research_id"]}
                continue
            try:
                # bounded: few sources, no agent fan-out; retrievals still wait for approval
                res = await self.research.create(
                    t["question"],
                    actor=actor,
                    privacy=privacy,
                    options={"max_sources": 5, "agents": False, "mode": "rules"},
                )
                run = res.get("run") or {}
                started[tid] = {
                    "status": "research_started",
                    "research_id": run.get("research_id"),
                    "run_status": run.get("status"),
                    "error": None,
                }
            except Exception as exc:  # recorded on the task; the concept stays consistent
                code = getattr(exc, "code", type(exc).__name__)
                started[tid] = {
                    "status": "failed",
                    "error": {"code": str(code), "message": str(exc)[:300]},
                }
        row = self.require(concept_id)
        state = self._open(row)
        for t in state.get("research_tasks") or []:
            if t["id"] in started:
                t.update(
                    {k: v for k, v in started[t["id"]].items() if v is not None or k == "error"}
                )
        ids = [v["research_id"] for v in started.values() if v.get("research_id")]
        state["links"]["research"] = sorted({*state["links"]["research"], *ids})
        return self._save(row, state)

    def _research_items(
        self, research_id: str, task: dict[str, Any] | None
    ) -> builtins.list[dict[str, Any]]:
        """Evidence of the latest completed run with its full provenance: source identifier,
        citation label and publication metadata, research run and relevance."""
        with self.store.read() as uow:
            r = uow.research.get_research(research_id)
            if r is None:
                raise ToolError("not_found", "research not found", status=404)
            runs = [x for x in uow.research.research_runs(research_id) if x.status == "completed"]
            if not runs:
                return []
            run = max(runs, key=lambda x: x.seq)
            ev = list(uow.research.evidence(run.id))
            sources = {s.id: s for s in uow.research.sources([research_id])}
            for row in ev:
                if row.source_id not in sources:
                    src = uow.research.get_source(row.source_id)
                    if src is not None:
                        sources[src.id] = src
            labels = {c.source_id: c for c in uow.research.citations(research_id)}
        out = []
        for row in ev[:MAX_IMPORTED]:
            b = row.body
            stmt = str(b.get("claim") or b.get("excerpt") or "")[:1000]
            if not stmt:
                continue
            src = sources.get(row.source_id)
            meta = (src.body.get("provider_metadata") or {}) if src else {}
            cit = labels.get(row.source_id)
            loc = b.get("location") or {}
            authors = meta.get("authors") or []
            if isinstance(authors, str):
                authors = [authors]
            rel_cls, rel_why = (
                c_research.relevance(task, stmt, b.get("source_relevance"))
                if task
                else ("unclassified", "no research task")
            )
            limitations = "; ".join(b.get("limitations") or [])
            out.append(
                {
                    "statement": stmt,
                    "kind": "research_finding",
                    "origin": "research",
                    "source": {
                        "kind": "research",
                        "ref": f"research_evidence:{row.id}",
                        "note": f"research {research_id}, run {run.id}, source {row.source_id}, "
                        f"{row.evidence_type}, verification {row.verification_status}; "
                        f"relevance: {rel_why}"[:1000],
                    },
                    "citation": {
                        "label": (cit.label if cit else "")[:40],
                        "title": (src.title if src else "")[:400],
                        "authors": [str(a)[:200] for a in authors][:20],
                        "published": str(meta.get("published") or b.get("publication_date")
                                         or "")[:40] or None,
                        "venue": (str(meta["venue"])[:300] if meta.get("venue") else None),
                        "doi": (str(meta["doi"])[:200] if meta.get("doi") else None),
                        "arxiv_id": (str(meta["arxiv_id"])[:60] if meta.get("arxiv_id") else None),
                        "url": (src.ref[:1000] if src else None),
                        "provider": (src.provider[:60] if src else None),
                        "publication_type": (
                            str(meta.get("publication_type") or meta.get("work_type") or "")[:60]
                            or None
                        ),
                        "research_id": research_id,
                        "run_id": run.id,
                        "source_id": row.source_id,
                        "evidence_id": row.id,
                        "retrieved_at": (str(b.get("retrieved_at") or "")[:40] or None),
                        "location": (
                            f"chars {loc.get('char_start')}-{loc.get('char_end')}"
                            + (f", page {loc['page']}" if loc.get("page") else "")
                        )[:200]
                        if loc
                        else None,
                    },
                    "relevance": rel_cls,
                    "task": task["id"] if task else None,
                    "scope": (f"limitations: {limitations}" if limitations else "")[:1000],
                }
            )  # fmt: skip
        return out

    def _add_research_evidence(
        self,
        state: dict[str, Any],
        items: builtins.list[dict[str, Any]],
        *,
        actor: str,
        reason: str,
    ) -> tuple[dict[str, Any], builtins.list[str]]:
        have = {e["source"].get("ref") for e in state["spec"].get("evidence", [])}
        new = [i for i in items if i["source"]["ref"] not in have]
        if not new:
            return state, []
        taken = {e["id"] for e in state["spec"].get("evidence", [])}
        n = 1
        for i in new:
            while f"RE{n}" in taken:
                n += 1
            i["id"] = f"RE{n}"
            taken.add(i["id"])
        try:
            spec = c_project.correct(state["spec"], {"add": {"evidence": new}})
            state, _kind, _d = c_project.update(
                state, spec, actor=actor, by_user=_user(actor), reason=reason,
                at=self._clock().isoformat(),
            )  # fmt: skip
        except (ValueError, PermissionError) as exc:
            raise ToolError("invalid_spec", f"research import: {exc}"[:500], status=422) from exc
        return state, [i["id"] for i in new]

    def research_import(
        self, concept_id: str, task_ids: builtins.list[str] | None, *, actor: str
    ) -> tuple[ConceptProjectRow, dict[str, builtins.list[str]]]:
        """Import the evidence of each task's research run (local store only; nothing is
        fetched), with provenance and a relevance class against the task."""
        row = self.require(concept_id)
        state = self._open(row)
        imported: dict[str, builtins.list[str]] = {}
        for t in state.get("research_tasks") or []:
            if (task_ids and t["id"] not in task_ids) or not t.get("research_id"):
                continue
            items = self._research_items(t["research_id"], t)
            state, ids = self._add_research_evidence(
                state, items, actor=actor,
                reason=f"imported {len(items)} research evidence item(s) for {t['id']}",
            )  # fmt: skip
            for x in state["research_tasks"]:
                if x["id"] == t["id"]:
                    x["imported_evidence"] = sorted({*x.get("imported_evidence", []), *ids})
                    if ids:
                        x["status"] = "evidence_imported"
            imported[t["id"]] = ids
        if imported:
            state["assessment"] = c_assess.assess(state["spec"])
        return self._save(row, state), imported

    def report(self, concept_id: str) -> dict[str, Any]:
        row = self.require(concept_id)
        secs = c_report.sections(row.state, row.id)
        return {
            "concept_id": row.id,
            "generated_at": self._clock().isoformat(),
            "sections": secs,
            "markdown": c_report.markdown(row.state, row.id),
            "note": NOT_AN_INVENTION,
        }


def overview(row: ConceptProjectRow) -> dict[str, Any]:
    st = row.state
    s = st["spec"]
    a = st.get("assessment") or {}
    origins: dict[str, int] = {}
    for g, items in c_intake.explicit_vs_inferred(s).items():
        origins[g] = len(items)
    return {
        "concept_id": row.id,
        "title": s["title"],
        "language": s.get("language", "en"),
        "status": st["status"],
        "status_label": lifecycle.LABELS.get(st["status"], st["status"]),
        "spec_version": st["version"],
        "functions": len(s.get("functions", [])),
        "requirements": len(s.get("requirements", [])),
        "constraints": len(s.get("constraints", [])),
        "parameters": len(s.get("parameters", [])),
        "unknowns": len(s.get("unknowns", [])),
        "elements_by_origin": origins,
        "flags": s.get("flags", []),
        "classification": (a.get("classification") or {}).get("classification"),
        "conflicts": len(a.get("conflicts", [])),
        "gaps": len(a.get("gaps", [])),
        "architectures": len(st.get("architectures") or []),
        "results": len(st.get("results") or []),
        "prototype": (st.get("prototype") or {}).get("status"),
        "version": row.version,
        "note": NOT_AN_INVENTION,
    }


def _text(row: ConceptProjectRow, head: str) -> str:
    o = overview(row)
    cls = o["classification"] or "not assessed"
    return (
        f"{head}: concept {row.id} '{row.name[:120]}' (state {o['status_label']}, spec "
        f"v{o['spec_version']}). {o['functions']} function(s), {o['requirements']} "
        f"requirement(s), {o['constraints']} constraint(s), {o['parameters']} parameter(s), "
        f"{o['unknowns']} unknown(s); elements by origin {o['elements_by_origin']}. "
        f"Classification: {cls}; {o['conflicts']} principle conflict(s); {o['gaps']} gap(s); "
        f"{o['architectures']} architecture(s); {o['results']} result(s). " + NOT_AN_INVENTION
    )[:3000]


# ---- tools --------------------------------------------------------------------------------------

_ID = Field(max_length=64)


class CreateArgs(Args):
    text: str | None = Field(default=None, min_length=1, max_length=20_000)
    title: str | None = Field(default=None, min_length=1, max_length=200)
    spec: ConceptSpec | None = None
    mode: Literal["rules", "auto", "model"] = "rules"

    @model_validator(mode="after")
    def _one(self) -> CreateArgs:
        if (self.text is None) == (self.spec is None):
            raise ValueError("give either 'text' (an idea in English or Arabic) or 'spec'")
        return self


class ProjectOut(Out):
    concept_id: str
    overview: dict[str, Any]
    text: str


class CreateOut(ProjectOut):
    spec: dict[str, Any]
    explicit_vs_inferred: dict[str, Any]
    unknowns: list[str]
    model_assist: dict[str, Any] = Field(default_factory=dict)


class Corrections(Args):
    confirm: list[str] = Field(default_factory=list, max_length=100)
    remove: list[str] = Field(default_factory=list, max_length=100)
    set: dict[str, Any] = Field(default_factory=dict, max_length=10)
    add: dict[str, list[Any]] = Field(default_factory=dict, max_length=16)


class DecomposeArgs(Args):
    concept_id: str = _ID
    corrections: Corrections | None = None
    reason: str = Field(default="", max_length=2000)


class DecomposeOut(Out):
    concept_id: str
    spec_version: int
    change: str | None
    diff: dict[str, Any]
    decomposition: dict[str, Any]
    explicit_vs_inferred: dict[str, Any]
    text: str


class AssessArgs(Args):
    concept_id: str = _ID
    research_id: str | None = Field(default=None, max_length=64)
    discovery: bool = False


class AssessOut(Out):
    concept_id: str
    classification: dict[str, Any]
    conflicts: list[dict[str, Any]]
    gaps: list[dict[str, Any]]
    claims: list[dict[str, Any]]
    parameter_issues: list[dict[str, Any]]
    links: dict[str, Any]
    text: str


class IdArgs(Args):
    concept_id: str = _ID


class ArchitecturesOut(Out):
    concept_id: str
    architectures: list[dict[str, Any]]
    comparison: list[dict[str, Any]]
    text: str


class EvaluateArgs(Args):
    concept_id: str = _ID
    architectures: list[str] | None = Field(default=None, max_length=8)
    steps: list[str] | None = Field(default=None, max_length=MAX_STEPS)


class EvaluateOut(Out):
    concept_id: str
    plan: list[dict[str, Any]]
    results: list[dict[str, Any]]
    evaluation: dict[str, Any]
    status: str
    text: str


class PrototypeArgs(Args):
    concept_id: str = _ID
    architecture: str | None = Field(default=None, pattern=r"^[A-Z]{1,3}[0-9]{1,3}$")


class PrototypeOut(Out):
    concept_id: str
    prototype: dict[str, Any]
    text: str


class InspectArgs(Args):
    concept_id: str = _ID
    section: Literal[
        "overview",
        "spec",
        "explicit_vs_inferred",
        "decomposition",
        "parameters",
        "assessment",
        "architectures",
        "plan",
        "results",
        "evaluation",
        "prototype",
        "history",
        "lifecycle",
        "links",
        "dimensions",
        "evidence",
        "research_tasks",
        "model_runs",
        "model_proposals",
    ] = "overview"


class InspectOut(Out):
    concept_id: str
    section: str
    data: Any = None
    text: str


class ReportArgs(Args):
    concept_id: str = _ID
    format: Literal["json", "markdown"] = "markdown"


class ReportOut(Out):
    concept_id: str
    report: dict[str, Any] | None
    markdown: str | None
    text: str


class StatusArgs(Args):
    concept_id: str = _ID
    status: Literal[
        "under_investigation",
        "scientific_assessment_complete",
        "architectures_proposed",
        "computationally_evaluated",
        "engineering_assessment_complete",
        "prototype_plan_proposed",
        "experimental_validation_pending",
        "demonstrated_in_scope",
        "rejected",
        "inconclusive",
        "structured",
    ]
    reason: str = Field(min_length=3, max_length=2000)
    evidence: list[str] = Field(default_factory=list, max_length=20)
    scope: str = Field(default="", max_length=2000)


AssistTask = Literal["interpretation", "architectures"]


class AssistArgs(Args):
    concept_id: str = _ID
    action: Literal["propose", "apply"] = "propose"
    tasks: list[AssistTask] = Field(
        default_factory=lambda: list[AssistTask](["interpretation"]), min_length=1, max_length=2
    )


class AssistOut(Out):
    concept_id: str
    action: str
    model_assist: dict[str, Any]
    spec_version: int
    change: str | None = None
    text: str


class ResearchArgs(Args):
    concept_id: str = _ID
    action: Literal["plan", "start", "import"] = "plan"
    tasks: list[str] = Field(default_factory=list, max_length=10)


class ResearchOut(Out):
    concept_id: str
    action: str
    research_tasks: list[dict[str, Any]]
    imported: dict[str, list[str]] = Field(default_factory=dict)
    text: str


class StatusOut(Out):
    concept_id: str
    status: str
    transition: dict[str, Any]
    text: str


def _svc(ctx: ToolContext) -> ConceptService:
    svc: ConceptService | None = ctx.concepts
    if svc is None:
        raise ToolError("unavailable", "the concept engine is not configured", status=503)
    return svc


def _health(ctx: ToolContext) -> tuple[str, list[str]]:
    if ctx.concepts is None:
        return "unavailable", ["the concept engine is not configured"]
    return "available", []


def _scopes(tool_id: str) -> Callable[[Any, ToolContext], list[tuple[str, str | None]]]:
    return lambda args, ctx: [(CAPABILITY, tool_id)]


def _sources(args: Any, out: Any) -> tuple[str, str, str | None, list[str]]:
    return ("tool", f"concept:{out.concept_id}", None, [getattr(out, "text", "")])


async def _create(a: CreateArgs, ctx: ToolContext) -> CreateOut:
    row, assist = await _svc(ctx).create_assisted(
        text=a.text,
        spec=a.spec,
        title=a.title,
        actor=ctx.actor,
        execution_id=ctx.execution_id or None,
        mode=a.mode,
    )
    s = row.state["spec"]
    return CreateOut(
        concept_id=row.id,
        overview=overview(row),
        spec=s,
        explicit_vs_inferred=c_intake.explicit_vs_inferred(s),
        unknowns=[u["text"] for u in s.get("unknowns", [])],
        model_assist=assist,
        text=(
            _text(row, "Concept structured")
            + " Inferred elements are unconfirmed: inspect and correct them with "
            "concepts.decompose." + _assist_text(assist)
        )[:3000],
    )


def _assist_text(assist: dict[str, Any]) -> str:
    st = assist.get("status")
    if st in (None, "not_requested"):
        return ""
    if st == "completed":
        return (
            f" Model assistance: {assist.get('accepted', 0)} proposal(s) accepted, "
            f"{assist.get('rejected', 0)} rejected by validation (all inferred, unconfirmed)."
        )
    return f" Model assistance {st} ({assist.get('reason', '')[:160]}): rule-based result kept."


async def _decompose(a: DecomposeArgs, ctx: ToolContext) -> DecomposeOut:
    svc = _svc(ctx)
    change: str | None = None
    diff: dict[str, Any] = {}
    if a.corrections is not None:
        row, change, diff = svc.correct(
            a.concept_id,
            a.corrections.model_dump(),
            actor=ctx.actor,
            reason=a.reason or "corrections",
        )
    else:
        row = svc.require(a.concept_id)
    s = row.state["spec"]
    d = decomposition(s)
    return DecomposeOut(
        concept_id=row.id,
        spec_version=row.state["version"],
        change=change,
        diff=diff,
        decomposition=_bounded(d, 120_000),
        explicit_vs_inferred=c_intake.explicit_vs_inferred(s),
        text=(
            _text(row, f"Decomposition ({change} change)" if change else "Decomposition")
            + f" Parameter issues: {d['parameters']['errors']} error(s)."
        )[:3000],
    )


async def _assess(a: AssessArgs, ctx: ToolContext) -> AssessOut:
    row = await _svc(ctx).assess(
        a.concept_id,
        actor=ctx.actor,
        execution_id=ctx.execution_id or None,
        research_id=a.research_id,
        discovery=a.discovery,
    )
    r = row.state["assessment"]
    cls = r["classification"]
    lines = [
        f"{c['principle_name']}: '{c['matched'][:100]}' ({c['statement']})"
        for c in r["conflicts"][:5]
    ]
    return AssessOut(
        concept_id=row.id,
        classification=cls,
        conflicts=r["conflicts"],
        gaps=r["gaps"],
        claims=r["claims"][:200],
        parameter_issues=r["parameters"]["issues"],
        links=row.state.get("links", {}),
        text=(
            f"Assessment of {row.id}: {cls['label']}. {cls['reasoning']} "
            + ("Conflicts: " + "; ".join(lines) + ". " if lines else "")
            + f"{len(r['gaps'])} knowledge gap(s). Novelty not assessed. "
            + NOT_AN_INVENTION
        )[:3000],
    )


async def _architectures(a: IdArgs, ctx: ToolContext) -> ArchitecturesOut:
    row = _svc(ctx).generate_architectures(a.concept_id, actor=ctx.actor)
    archs = row.state["architectures"]
    return ArchitecturesOut(
        concept_id=row.id,
        architectures=_bounded(archs, 200_000),
        comparison=c_arch.compare(row.state["spec"], archs),
        text=(
            f"{len(archs)} competing architecture(s) for {row.id}; none selected: "
            + "; ".join(f"{x['id']} {x['name']} ({x['origin']})" for x in archs)
            + ". Parameter values are never filled in."
        )[:3000],
    )


async def _evaluate(a: EvaluateArgs, ctx: ToolContext) -> EvaluateOut:
    row, new = await _svc(ctx).evaluate(
        a.concept_id,
        actor=ctx.actor,
        execution_id=ctx.execution_id or None,
        steps=list(a.steps) if a.steps else None,
        architectures=list(a.architectures) if a.architectures else None,
    )
    lines = [
        f"{r['step']} {r['tool']} for {r.get('architecture')}: {r['outcome']} "
        f"({r['basis'][:120]}; execution {r.get('execution_id')})"
        for r in new
    ]
    blocked = [s for s in row.state["plan"] if not s["executable"]]
    return EvaluateOut(
        concept_id=row.id,
        plan=row.state["plan"],
        results=new,
        evaluation=row.state["evaluation"],
        status=row.state["status"],
        text=(
            f"Evaluation of {row.id}: {len(new)} Guardian-checked tool call(s); "
            f"{len(blocked)} step(s) not executable here (missing inputs, proposals or "
            "unavailable engines).\n" + "\n".join(lines) + "\nLevels stay separate: "
            "computation is not engineering or experimental feasibility."
        )[:3000],
    )


async def _prototype(a: PrototypeArgs, ctx: ToolContext) -> PrototypeOut:
    row = _svc(ctx).plan_prototype(a.concept_id, actor=ctx.actor, architecture=a.architecture)
    p = row.state["prototype"]
    return PrototypeOut(
        concept_id=row.id,
        prototype=p,
        text=(
            f"Prototype roadmap for {row.id}: {p['status']}. "
            + (
                "; ".join(p.get("reasons", []))
                if p["status"] != "proposed"
                else f"{len(p['stages'])} stages with pass/fail criteria; {p['safety']}"
            )
            + " Documents only: no construction instructions, no purchasing."
        )[:3000],
    )


async def _inspect(a: InspectArgs, ctx: ToolContext) -> InspectOut:
    row = _svc(ctx).require(a.concept_id)
    st = row.state
    data: Any
    if a.section == "overview":
        data = overview(row)
    elif a.section == "spec":
        data = st["spec"]
    elif a.section == "explicit_vs_inferred":
        data = c_intake.explicit_vs_inferred(st["spec"])
    elif a.section == "decomposition":
        data = decomposition(st["spec"])
    elif a.section == "parameters":
        data = c_params.summary(st["spec"])
    elif a.section == "dimensions":
        data = c_dims.check(st["spec"])
    elif a.section == "evidence":
        data = {
            ar["id"]: c_evidence.profile(st["spec"], ar, st.get("assessment"))
            for ar in st.get("architectures") or []
        }
    else:
        data = st.get(a.section)
    return InspectOut(
        concept_id=row.id,
        section=a.section,
        data=_bounded(data),
        text=_text(row, f"Section {a.section}"),
    )


async def _report(a: ReportArgs, ctx: ToolContext) -> ReportOut:
    rep = _svc(ctx).report(a.concept_id)
    md = rep["markdown"]
    return ReportOut(
        concept_id=a.concept_id,
        report=None if a.format == "markdown" else _bounded(rep, 350_000),
        markdown=md[:350_000] if a.format == "markdown" else None,
        text=f"Concept report ({len(rep['sections'])} sections). {NOT_AN_INVENTION}",
    )


async def _status(a: StatusArgs, ctx: ToolContext) -> StatusOut:
    row, t = _svc(ctx).update_status(
        a.concept_id,
        a.status,
        actor=ctx.actor,
        reason=a.reason,
        evidence=list(a.evidence),
        scope=a.scope,
    )
    return StatusOut(
        concept_id=row.id,
        status=a.status,
        transition=t,
        text=f"{row.id}: {t['from']} → {t['to']} ({a.reason[:200]})",
    )


async def _assist(a: AssistArgs, ctx: ToolContext) -> AssistOut:
    svc = _svc(ctx)
    if a.action == "apply":
        row, kind, diff = svc.apply_interpretation(a.concept_id, actor=ctx.actor)
        return AssistOut(
            concept_id=row.id,
            action="apply",
            model_assist={"applied": True, "diff": diff},
            spec_version=row.state["version"],
            change=kind,
            text=f"Model interpretation applied to {row.id} as inferred, unconfirmed elements "
            f"({kind} change, spec v{row.state['version']}).",
        )
    row, summary = await svc.assist(a.concept_id, tasks=list(a.tasks), actor=ctx.actor)
    lines = [
        f"{t}: {m['status']}"
        + (f", {m['accepted']} accepted, {m['rejected']} rejected" if m["status"] == "completed"
           else f" ({(m.get('reason') or '')[:160]}); rule-based result kept")
        for t, m in summary.items()
    ]  # fmt: skip
    return AssistOut(
        concept_id=row.id,
        action="propose",
        model_assist=_bounded(summary, 100_000),
        spec_version=row.state["version"],
        text=(
            f"Model assistance for {row.id}: " + "; ".join(lines) + ". Proposals are "
            "unverified; the rule-based assessment, conflicts and feasibility levels are not "
            "changed by a model."
        )[:3000],
    )


async def _research(a: ResearchArgs, ctx: ToolContext) -> ResearchOut:
    svc = _svc(ctx)
    imported: dict[str, list[str]] = {}
    if a.action == "plan":
        row = svc.research_plan(a.concept_id, actor=ctx.actor)
    elif a.action == "start":
        if not a.tasks:
            raise ToolError("invalid_arguments", "name the research tasks to start", status=422)
        row = await svc.research_start(a.concept_id, list(a.tasks), actor=ctx.actor)
    else:
        row, imported = svc.research_import(a.concept_id, list(a.tasks) or None, actor=ctx.actor)
    tasks = row.state.get("research_tasks") or []
    return ResearchOut(
        concept_id=row.id,
        action=a.action,
        research_tasks=_bounded(tasks, 100_000),
        imported=imported,
        text=(
            f"Research tasks for {row.id} ({a.action}): "
            + "; ".join(f"{t['id']} {t['category']} [{t['status']}]" for t in tasks)
            + (f". Imported: {imported}" if imported else "")
            + ". "
            + c_research.NOVELTY_NOTE
        )[:3000],
    )


_DOC = (
    " Requires only the capability concepts.analysis (R0). No code, paths, URLs or commands "
    "are accepted; expressions are checked by the scientific engine's safe expression "
    "language. Calculations, simulations, engineering analyses and discovery projects are "
    "separate tool calls that Guardian decides on its own. Unknown values are never invented; "
    "nothing is built or bought. " + NOT_AN_INVENTION
)


def concept_tools() -> list[Tool]:
    defs: list[tuple[str, str, str, type[Args], type[Out], Handler, str, float]] = [
        (
            CREATE,
            "Concept Create",
            "Structure an idea (English or Arabic text, or a concept.spec.v0 specification): "
            "functions, targets, constraints, environment, inputs, assumptions, unknowns, "
            "domains and candidate technologies, with stated and inferred elements kept apart.",
            CreateArgs,
            CreateOut,
            _create,
            "compute",
            30.0,
        ),
        (
            DECOMPOSE,
            "Concept Decompose",
            "Read the functional decomposition, parameter graph and checks; or apply "
            "corrections (confirm, remove, set, add) as a new specification version. Major "
            "changes are user-only.",
            DecomposeArgs,
            DecomposeOut,
            _decompose,
            "compute",
            30.0,
        ),
        (
            ASSESS,
            "Concept Assess",
            "Scientific assessment: relevant principles, conflicts with their basis and the "
            "assumption causing them, existing technology classes, claim categories, knowledge "
            "gaps and a five-way classification with reasoning, evidence and limitations. "
            "Optionally imports research evidence and opens a Discovery project (a separate "
            "Guardian-checked call).",
            AssessArgs,
            AssessOut,
            _assess,
            "compute",
            90.0,
        ),
        (
            ARCHITECTURES,
            "Concept Architectures",
            "Generate competing candidate architectures (baseline, alternative, exploratory, "
            "and reframes that avoid a principle conflict) next to the user's; none selected.",
            IdArgs,
            ArchitecturesOut,
            _architectures,
            "compute",
            30.0,
        ),
        (
            EVALUATE,
            "Concept Evaluate",
            "Plan and run the computational investigation: the user's models evaluated at "
            "nominal and range-bound inputs (science.evaluate_model), simulated "
            "(science.simulate_ode) and engineering problems analysed (engineering.analyze), "
            "each a separate Guardian-checked call; feasibility levels reported separately.",
            EvaluateArgs,
            EvaluateOut,
            _evaluate,
            "compute",
            290.0,
        ),
        (
            PROTOTYPE,
            "Concept Prototype Plan",
            "A staged prototype roadmap (subsystems, measurements, stages with pass/fail "
            "criteria, expertise, safety review) or 'cannot be responsibly specified' with "
            "reasons. Documents only.",
            PrototypeArgs,
            PrototypeOut,
            _prototype,
            "compute",
            30.0,
        ),
        (
            INSPECT,
            "Concept Inspect",
            "Read a section of a stored concept project (bounded).",
            InspectArgs,
            InspectOut,
            _inspect,
            "none",
            20.0,
        ),
        (
            REPORT,
            "Concept Report",
            "The traceable concept report (18 sections) as Markdown or JSON.",
            ReportArgs,
            ReportOut,
            _report,
            "none",
            30.0,
        ),
        (
            ASSIST,
            "Concept Model Assist",
            "Optional model assistance through the Model Router (policy, privacy, spending "
            "budget and Guardian apply): interpretation (functions, requirements, domains, "
            "missing parameters, assumptions) and alternative architectures, validated against a "
            "strict versioned schema; ungrounded statements and unsupported numbers are "
            "rejected. Interpretation proposals are applied only by the user. Falls back to the "
            "rule-based results when no model is available or the output is rejected.",
            AssistArgs,
            AssistOut,
            _assist,
            "compute",
            300.0,
        ),
        (
            RESEARCH,
            "Concept Research Tasks",
            "Plan structured research tasks (existing technologies, scientific principles, "
            "similar systems, known limitations, open questions); start research runs for them "
            "(user only; sources only through the research engine's Guardian-checked tools); "
            "import their evidence with source, citation, publication metadata and relevance. "
            "Never a novelty finding.",
            ResearchArgs,
            ResearchOut,
            _research,
            "compute",
            290.0,
        ),
        (
            UPDATE_STATUS,
            "Concept Update Status",
            "Move a concept through its lifecycle; 'rejected' and 'demonstrated_in_scope' are "
            "user-only, and a demonstration needs measurement evidence with a stated scope.",
            StatusArgs,
            StatusOut,
            _status,
            "compute",
            20.0,
        ),
    ]
    tools: list[Tool] = []
    for tid, name, desc, a_model, o_model, handler, side, timeout in defs:
        d = define(
            id=tid,
            name=name,
            description=desc,
            category="concepts",
            input_model=a_model,
            output_model=o_model,
            capabilities=(CAPABILITY,),
            risk=0,
            side_effect=side,
            status="partial"
            if tid in (CREATE, ASSESS, ARCHITECTURES, EVALUATE, ASSIST, RESEARCH)
            else "implemented",
            note={
                CREATE: "Rule-based EN/AR intake (optional model interpretation); inferred "
                "elements need the user's review.",
                ASSIST: "Model proposals are validated and unverified; tested with mock providers.",
                RESEARCH: "Research covers configured sources only; novelty is never assessed.",
                ASSESS: "Textbook principle and technology catalogue; not a literature review.",
                ARCHITECTURES: "Structured candidates from catalogue classes; qualitative flows, "
                "no figures.",
                EVALUATE: "Runs the user's models; literature and measurements are proposals.",
            }.get(tid, ""),
            timeout_s=timeout,
            limits=Limits(max_input_bytes=400_000, max_output_bytes=400_000),
            idempotent=side == "none",
            documentation=desc + _DOC,
        )
        tools.append(Tool(d, a_model, o_model, handler, _scopes(tid), _sources, _health))
    return tools

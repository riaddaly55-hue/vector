"""Parametric design tools (Day 20): ``design.create``, ``design.update``, ``design.generate``,
``design.evaluate``, ``design.sensitivity``, ``design.optimize``, ``design.verify``,
``design.inspect`` and ``design.report``.

The engine (``vector.design``) is a pure library. This service stores designs
(``design_project``) and every specification version (``design_version``, append-only), links
each design to its parent concept investigation and architecture (recording the concept's
specification version), and runs computations: every calculation and simulation is a separate
tool call (``science.evaluate_model``, ``science.simulate_ode``; optionally
``engineering.analyze`` for a supplied engineering problem) through the tool service as the
same actor, so Guardian decides each one and each has its own audit record.

Limits: at most ``configs.MAX_CONFIGS`` configurations per generation and
``configs.MAX_TOTAL`` per design version, at most ``MAX_CALLS`` nested calls per tool call,
the scientific worker's own limits per call (40 definitions, 50 cases, its time and memory
limits), cancellation checked between calls, bounded outputs. Nothing is built, bought or
controlled; no code is executed.

All tools need the R0 capability ``design.analysis``. Values whose origin claims the user,
a measurement or a manufacturer (``user_supplied``, ``measured``, ``manufacturer_specified``)
can be entered only by the user.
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

from vector.design import TOOL_IDS
from vector.design import configs as d_configs
from vector.design import convert as d_convert
from vector.design import evaluate as d_eval
from vector.design import optimize as d_opt
from vector.design import project as d_project
from vector.design import report as d_report
from vector.design import sensitivity as d_sens
from vector.design import verify as d_verify
from vector.design.spec import DesignSpec
from vector.memory.models import SourceRef, strictest
from vector.persistence.models import DesignProjectRow, DesignVersionRow
from vector.persistence.ports import Store
from vector.tools.base import Args, Handler, Out, Tool, ToolContext, define
from vector.tools.models import Limits, ToolError

(CREATE, UPDATE, GENERATE, EVALUATE, SENSITIVITY, OPTIMIZE, VERIFY, INSPECT, REPORT) = TOOL_IDS
CAPABILITY = "design.analysis"
MAX_CALLS = 8  # nested tool calls one design tool call may make
USER_ORIGINS = ("user_supplied", "measured", "manufacturer_specified")
NOT_MANUFACTURING = (
    "A design model, not a device: computed results describe the model; nothing has been "
    "built, measured or validated, and passing the checks is not readiness for manufacturing."
)
SECTIONS = (
    "overview",
    "spec",
    "checks",
    "structure",
    "configurations",
    "calculations",
    "simulations",
    "sensitivity",
    "comparison",
    "verification",
    "versions",
    "lifecycle",
    "links",
    "engineering",
)


def _bounded(data: Any, limit: int = 150_000) -> Any:
    text = json.dumps(data, ensure_ascii=False, default=str)
    if len(text) <= limit:
        return data
    return {"truncated": True, "size": len(text), "preview": text[:limit]}


def _user(actor: str) -> bool:
    return actor.startswith("user:")


def _claimed_values(spec: dict[str, Any]) -> dict[str, str]:
    """Parameter (and option setting) -> its value and source, where the origin claims the
    user, a measurement or a manufacturer."""
    out: dict[str, str] = {}
    params = list(spec.get("parameters", []))
    for v in spec.get("variables", []):
        for o in v.get("options", []):
            params += [{**p, "name": f"{v['name']}.{o['label']}.{p['name']}"} for p in o["sets"]]
    for p in params:
        if p.get("origin") in USER_ORIGINS and p.get("value") is not None:
            out[p["name"]] = json.dumps([p["value"], p.get("unit"), p.get("origin"),
                                         p.get("source")], sort_keys=True)  # fmt: skip
    return out


def _claims_user(spec_or_changes: Any) -> list[str]:
    """Names of parameters whose origin claims the user, a measurement or a manufacturer."""
    found: list[str] = []

    def walk(x: Any) -> None:
        if isinstance(x, dict):
            if x.get("origin") in USER_ORIGINS and "name" in x and x.get("value") is not None:
                found.append(str(x["name"]))
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)

    walk(spec_or_changes)
    return found


class DesignService:
    """Stores designs and runs their computations. ``tools`` is set once the tool service
    exists (the service and the tools refer to each other)."""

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
        if self.tools is None:
            return set()
        wanted = (d_eval.EVALUATE, d_eval.SIMULATE, "engineering.analyze")
        return {
            h["tool_id"] for h in self.tools.health() if h["operational"] and h["tool_id"] in wanted
        }

    # ---- storage ----------------------------------------------------------------------------

    def get(self, design_id: str) -> DesignProjectRow | None:
        with self.store.read() as uow:
            return uow.design.get_project(design_id)

    def require(self, design_id: str) -> DesignProjectRow:
        row = self.get(design_id)
        if row is None:
            raise ToolError("not_found", "design not found", status=404)
        return row

    def list(
        self, *, concept_id: str | None = None, limit: int = 50, offset: int = 0
    ) -> builtins.list[DesignProjectRow]:
        with self.store.read() as uow:
            return list(uow.design.projects(concept_id=concept_id, limit=limit, offset=offset))

    def versions(self, design_id: str) -> builtins.list[DesignVersionRow]:
        self.require(design_id)
        with self.store.read() as uow:
            return list(uow.design.versions(design_id))

    def delete(self, design_id: str, *, actor: str) -> None:
        if not _user(actor):
            raise ToolError("forbidden", "only the user can delete a design", status=403)
        with self.store.transaction() as uow:
            if not uow.design.delete_project(design_id):
                raise ToolError("not_found", "design not found", status=404)

    def _now(self) -> str:
        return self._clock().isoformat()

    def _version_row(self, design_id: str, state: dict[str, Any]) -> DesignVersionRow:
        v = state["versions"][-1]
        return DesignVersionRow(
            id=str(uuid.uuid4()),
            design_id=design_id,
            spec_version=state["version"],
            spec_digest=v["digest"],
            actor=v["actor"],
            reason=v["reason"][:1000],
            spec=state["spec"],
            created_at=self._clock(),
        )

    def _save(
        self, row: DesignProjectRow, state: dict[str, Any], *, new_version: bool = False
    ) -> DesignProjectRow:
        new = row.model_copy(
            update={
                "state": state,
                "status": state["status"],
                "version": row.version + 1,
                "spec_version": state["version"],
                "spec_digest": d_project.digest(state["spec"]),
                "name": state["spec"]["title"][:200],
                "updated_at": self._clock(),
            }
        )
        with self.store.transaction() as uow:
            if not uow.design.update_project(new, expected_version=row.version):
                raise ToolError("conflict", "the design changed meanwhile; retry", status=409)
            if new_version:
                uow.design.insert_version(self._version_row(row.id, state))
        return new

    # ---- create and update ------------------------------------------------------------------

    def create(
        self,
        *,
        concept_id: str | None,
        architecture_id: str | None,
        spec: DesignSpec | None,
        actor: str,
        execution_id: str | None,
        links: dict[str, builtins.list[str]] | None = None,
    ) -> DesignProjectRow:
        notes: builtins.list[str] = []
        concept_version = None
        if spec is not None:
            data = spec.model_dump(mode="json", by_alias=True)
            if not _user(actor) and _claims_user(data):
                raise ToolError(
                    "user_decision_required",
                    "values attributed to the user, a measurement or a manufacturer can only be "
                    "entered by the user: " + ", ".join(_claims_user(data)[:10]),
                    status=403,
                )
            reason = "structured design specification supplied"
            if data.get("concept_id"):
                c = self._concept(data["concept_id"])
                concept_version = c.state["version"]
        else:
            if not concept_id or not architecture_id:
                raise ToolError(
                    "invalid_arguments",
                    "give a concept and an architecture, or a spec",
                    status=422,
                )
            c = self._concept(concept_id)
            if c.state.get("status") == "rejected":
                raise ToolError("invalid_state", "the concept was rejected", status=409)
            if "hazardous_application" in c.state["spec"].get("flags", []):
                raise ToolError(
                    "hazardous_application",
                    "the concept describes a hazardous application; no design is produced",
                    status=422,
                )
            concept_version = c.state["version"]
            try:
                data, notes = d_convert.draft(concept_id, c.state, architecture_id)
            except KeyError as exc:
                raise ToolError(
                    "not_found", f"no architecture {architecture_id} in the concept", status=404
                ) from exc
            reason = (
                f"drafted from concept {concept_id} v{concept_version} architecture "
                f"{architecture_id}"
            )
        links = self._links(links or {})
        try:
            state = d_project.new(
                data,
                actor=actor,
                at=self._now(),
                reason=reason,
                links={
                    "concept_id": data.get("concept_id"),
                    "concept_version": concept_version or data.get("concept_version"),
                    "architecture_id": data.get("architecture_id"),
                    **links,
                },
            )
        except ValueError as exc:
            raise ToolError("invalid_spec", str(exc)[:1000], status=422) from exc
        state["draft_notes"] = notes
        now = self._clock()
        row = DesignProjectRow(
            id=str(uuid.uuid4()),
            name=state["spec"]["title"][:200],
            status=state["status"],
            concept_id=state["links"]["concept_id"],
            architecture_id=state["links"]["architecture_id"],
            spec_version=1,
            spec_digest=d_project.digest(state["spec"]),
            execution_id=execution_id,
            actor=actor,
            state=state,
            created_at=now,
            updated_at=now,
        )
        with self.store.transaction() as uow:
            uow.design.insert_project(row)
            uow.design.insert_version(self._version_row(row.id, state))
        return row

    def _concept(self, concept_id: str) -> Any:
        with self.store.read() as uow:
            c = uow.concepts.get_project(concept_id)
        if c is None:
            raise ToolError("not_found", "concept project not found", status=404)
        return c

    def _links(self, links: dict[str, builtins.list[str]]) -> dict[str, builtins.list[str]]:
        out: dict[str, builtins.list[str]] = {"research": [], "discovery": []}
        with self.store.read() as uow:
            for rid in (links.get("research") or [])[:10]:
                if uow.research.get_research(rid) is None:
                    raise ToolError("not_found", f"research {rid} not found", status=404)
                out["research"].append(rid)
            for did in (links.get("discovery") or [])[:10]:
                if uow.discovery.get_project(did) is None:
                    raise ToolError("not_found", f"discovery project {did} not found", status=404)
                out["discovery"].append(did)
        return out

    def update(
        self, design_id: str, changes: dict[str, Any], *, actor: str, reason: str
    ) -> tuple[DesignProjectRow, dict[str, Any]]:
        """A new specification version (never an overwrite)."""
        row = self.require(design_id)
        state = json.loads(json.dumps(row.state))
        try:
            new_spec = d_project.apply_changes(state["spec"], changes)
        except ValueError as exc:
            raise ToolError("invalid_change", str(exc)[:1000], status=422) from exc
        if not _user(actor):
            # compare the resulting specification, so no form of change (set, add, replace)
            # lets an agent attribute a value to the user, a measurement or a manufacturer
            before = _claimed_values(state["spec"])
            claimed = sorted(n for n, v in _claimed_values(new_spec).items() if before.get(n) != v)
            if claimed:
                raise ToolError(
                    "user_decision_required",
                    "values attributed to the user, a measurement or a manufacturer can only "
                    "be entered by the user: " + ", ".join(claimed[:10]),
                    status=403,
                )
        try:
            diff = d_project.revise(state, new_spec, actor=actor, at=self._now(), reason=reason)
        except ValueError as exc:
            raise ToolError("invalid_change", str(exc)[:1000], status=422) from exc
        if "links" in changes:
            state["links"].update(self._links(changes["links"]))
        return self._save(row, state, new_version=True), diff

    # ---- configurations and computations ----------------------------------------------------

    def generate(self, design_id: str, *, actor: str, limit: int) -> DesignProjectRow:
        row = self.require(design_id)
        state = row.state
        if not state["structure"]["valid"]:
            raise ToolError(
                "invalid_design",
                "the design is structurally invalid: "
                + "; ".join(state["structure"]["problems"])[:800],
                status=422,
            )
        gen = d_configs.generate(state["spec"], state["checks"], limit=limit)
        state["generation"] = {k: v for k, v in gen.items() if k != "configurations"}
        state["configurations"] = gen["configurations"]
        for k in (
            "calculations",
            "simulations",
            "sensitivity",
            "comparison",
            "refinements",
            "verification",
        ):
            state.pop(k, None)
        if state["status"] not in ("draft", "specified"):
            state["status"] = "specified"
        d_project.advance(
            state,
            "configured",
            actor=actor,
            at=self._now(),
            reason=f"{len(gen['configurations'])} configuration(s) generated",
        )
        return self._save(row, state)

    async def _call(
        self,
        tool: str,
        args: dict[str, Any],
        *,
        actor: str,
        execution_id: str | None,
        origin: dict[str, Any],
        budget: builtins.list[int],
        cancel: asyncio.Event | None,
    ) -> dict[str, Any]:
        if cancel is not None and cancel.is_set():
            raise ToolError("cancelled", "the design computation was cancelled", status=409)
        if budget[0] <= 0:
            raise ToolError(
                "limit_exceeded", f"at most {MAX_CALLS} nested calls per design call", status=429
            )
        budget[0] -= 1
        rec = await self.tools.submit(tool, args, actor=actor, origin=origin, within=execution_id)
        out = (rec.result or {}).get("output") or {}
        return {
            "tool": tool,
            "execution_id": rec.id,
            "status": rec.status,
            "output": out,
            "error": rec.error or ({"code": rec.status} if rec.status != "completed" else None),
            "verification_status": (out.get("verification") or {}).get("status"),
        }

    def _need_tools(self) -> None:
        if self.tools is None:
            raise ToolError("unavailable", "the tool service is not configured", status=503)

    async def _calculate(
        self,
        state: dict[str, Any],
        configs: builtins.list[dict[str, Any]],
        *,
        design_id: str,
        actor: str,
        execution_id: str | None,
        budget: builtins.list[int],
        cancel: asyncio.Event | None,
    ) -> tuple[builtins.list[dict[str, Any]], builtins.list[dict[str, Any]]]:
        batches, missing = d_eval.calculation_requests(state["spec"], state["checks"], configs)
        if batches and d_eval.EVALUATE not in self.available():
            raise ToolError("unavailable", f"{d_eval.EVALUATE} is not available here", status=503)
        records = []
        for b in batches:
            rec = await self._call(
                d_eval.EVALUATE,
                b,
                actor=actor,
                execution_id=execution_id,
                origin={"design": design_id, "step": "calculation"},
                budget=budget,
                cancel=cancel,
            )
            rec["case_ids"] = [c["id"] for c in b["cases"]]
            records.append(rec)
        evaluated = d_eval.apply(state["spec"], state["checks"], configs, records, missing)
        slim = [
            {
                "execution_id": r["execution_id"],
                "tool": r["tool"],
                "status": r["status"],
                "error": r["error"],
                "verification_status": r["verification_status"],
                "case_ids": r["case_ids"],
                "spec_version": state["version"],
                "method": "calculation",
            }
            for r in records
        ]
        return evaluated, slim

    async def evaluate(
        self,
        design_id: str,
        *,
        actor: str,
        execution_id: str | None,
        simulate: builtins.list[str] | None,
        engineering_problem: dict[str, Any] | None = None,
        cancel: asyncio.Event | None = None,
    ) -> DesignProjectRow:
        self._need_tools()
        async with self._lock:
            row = self.require(design_id)
            state = json.loads(json.dumps(row.state))
            if not state.get("configurations"):
                raise ToolError("invalid_state", "generate configurations first", status=409)
            budget = [MAX_CALLS]
            configs, calcs = await self._calculate(
                state,
                state["configurations"],
                design_id=row.id,
                actor=actor,
                execution_id=execution_id,
                budget=budget,
                cancel=cancel,
            )
            state["configurations"] = configs
            state["calculations"] = calcs
            sims = await self._simulate(
                state,
                simulate,
                design_id=row.id,
                actor=actor,
                execution_id=execution_id,
                budget=budget,
                cancel=cancel,
            )
            state["simulations"] = sims
            if engineering_problem is not None:
                rec = await self._call(
                    "engineering.analyze",
                    {"problem": engineering_problem},
                    actor=actor,
                    execution_id=execution_id,
                    origin={"design": row.id, "step": "engineering"},
                    budget=budget,
                    cancel=cancel,
                )
                out = rec["output"]
                state["engineering"] = {
                    "execution_id": rec["execution_id"],
                    "status": rec["status"],
                    "analysis_id": out.get("analysis_id"),
                    "overall": out.get("overall"),
                    "verification_status": out.get("verification_status"),
                    "error": rec["error"],
                    "method": "engineering_analysis",
                }
            n = sum(1 for c in configs if c.get("status") == "evaluated")
            if n:
                d_project.advance(
                    state,
                    "evaluated",
                    actor=actor,
                    at=self._now(),
                    reason=f"{n} configuration(s) evaluated",
                )
            return self._save(row, state)

    async def _simulate(
        self,
        state: dict[str, Any],
        which: builtins.list[str] | None,
        *,
        design_id: str,
        actor: str,
        execution_id: str | None,
        budget: builtins.list[int],
        cancel: asyncio.Event | None,
    ) -> builtins.list[dict[str, Any]]:
        spec = state["spec"]
        if not spec.get("dynamics") or which == []:
            return []
        configs = {c["id"]: c for c in state["configurations"]}
        if which is None:  # default: eligible configurations first, then the others evaluated
            ranked = sorted(
                (c for c in state["configurations"] if c.get("status") == "evaluated"),
                key=lambda c: (c.get("eligibility") != "eligible", c["id"]),
            )
            chosen = [c["id"] for c in ranked[: d_eval.MAX_SIMULATIONS]]
        else:
            unknown = [x for x in which if x not in configs]
            if unknown:
                raise ToolError("not_found", f"no configuration {', '.join(unknown)}", status=404)
            chosen = which[: d_eval.MAX_SIMULATIONS]
        out = []
        avail = d_eval.SIMULATE in self.available()
        for cid in chosen:
            args, missing = d_eval.simulation_request(spec, configs[cid])
            if missing:
                out.append(
                    {
                        "configuration": cid,
                        "outcome": "not_executable",
                        "method": "simulation",
                        "basis": "unknown input(s): " + ", ".join(missing),
                    }
                )
                continue
            if not avail:
                out.append(
                    {
                        "configuration": cid,
                        "outcome": "unavailable",
                        "method": "simulation",
                        "basis": f"{d_eval.SIMULATE} is not available here (it needs the "
                        "scientific extra)",
                    }
                )
                continue
            rec = await self._call(
                d_eval.SIMULATE,
                args or {},
                actor=actor,
                execution_id=execution_id,
                origin={"design": design_id, "step": f"simulation:{cid}"},
                budget=budget,
                cancel=cancel,
            )
            r = d_eval.read_simulation(cid, rec, spec)
            r["spec_version"] = state["version"]
            out.append(r)
        return out

    async def sensitivity(
        self,
        design_id: str,
        *,
        actor: str,
        execution_id: str | None,
        configurations: builtins.list[str] | None,
        outputs: builtins.list[str] | None,
        cancel: asyncio.Event | None = None,
    ) -> DesignProjectRow:
        self._need_tools()
        async with self._lock:
            row = self.require(design_id)
            state = json.loads(json.dumps(row.state))
            configs = {c["id"]: c for c in state.get("configurations") or []}
            if not configs:
                raise ToolError(
                    "invalid_state", "generate and evaluate configurations first", status=409
                )
            if configurations:
                unknown = [x for x in configurations if x not in configs]
                if unknown:
                    raise ToolError(
                        "not_found", f"no configuration {', '.join(unknown)}", status=404
                    )
                chosen = configurations[: d_sens.MAX_CONFIGS]
            else:
                pareto = (state.get("comparison") or {}).get("pareto") or []
                # default: the Pareto set, else eligible configurations first
                evaluated = [
                    c["id"]
                    for c in sorted(
                        configs.values(),
                        key=lambda c: (c.get("eligibility") != "eligible", c["id"]),
                    )
                    if c.get("status") == "evaluated"
                ]
                chosen = (pareto or evaluated or list(configs))[: d_sens.MAX_CONFIGS]
            outs = outputs or [
                o["quantity"]
                for o in state["spec"].get("objectives", [])
                if any(e["name"] == o["quantity"] for e in state["spec"]["equations"])
            ]
            outs = outs or [e["name"] for e in state["spec"].get("equations", [])][:3]
            budget = [MAX_CALLS]
            results = []
            for cid in chosen:
                plan = d_sens.plan(state["spec"], state["checks"], configs[cid], outs)
                if plan["status"] != "planned":
                    results.append(plan)
                    continue
                computed: dict[str, dict[str, Any]] = {}
                ids = []
                for b in plan["batches"]:
                    rec = await self._call(
                        d_eval.EVALUATE,
                        b,
                        actor=actor,
                        execution_id=execution_id,
                        origin={"design": row.id, "step": f"sensitivity:{cid}"},
                        budget=budget,
                        cancel=cancel,
                    )
                    ids.append(rec["execution_id"])
                    computed.update(
                        {k: v["values"] for k, v in d_eval.read_calculation(rec).items()}
                    )
                res = d_sens.analyse(plan, computed)
                res.pop("batches", None)
                res["execution_ids"] = ids
                res["spec_version"] = state["version"]
                results.append(res)
            state["sensitivity"] = results
            return self._save(row, state)

    async def optimize(
        self,
        design_id: str,
        *,
        actor: str,
        execution_id: str | None,
        rounds: int,
        cancel: asyncio.Event | None = None,
    ) -> DesignProjectRow:
        async with self._lock:
            row = self.require(design_id)
            state = json.loads(json.dumps(row.state))
            if not any(c.get("status") == "evaluated" for c in state.get("configurations") or []):
                raise ToolError("invalid_state", "evaluate configurations first", status=409)
            comp = d_opt.compare(state["spec"], state["configurations"])
            refinements = []
            budget = [MAX_CALLS]
            for k in range(min(rounds, d_opt.MAX_ROUNDS)):
                gen = d_opt.refine(
                    state["spec"], state["checks"], state["configurations"], comp["pareto"]
                )
                if gen is None:
                    refinements.append(
                        {
                            "round": k + 1,
                            "status": "nothing_to_refine",
                            "reason": "no new levels near the Pareto set, or the "
                            "configuration budget is spent",
                        }
                    )
                    break
                self._need_tools()
                new, calcs = await self._calculate(
                    state,
                    gen["configurations"],
                    design_id=row.id,
                    actor=actor,
                    execution_id=execution_id,
                    budget=budget,
                    cancel=cancel,
                )
                state["configurations"] += new
                state.setdefault("calculations", []).extend(calcs)
                refinements.append(
                    {
                        "round": k + 1,
                        "status": "completed",
                        "added": [c["id"] for c in new],
                        "strategy": gen["strategy"],
                    }
                )
                comp = d_opt.compare(state["spec"], state["configurations"])
            state["comparison"] = comp
            state["refinements"] = refinements
            d_project.advance(
                state,
                "compared",
                actor=actor,
                at=self._now(),
                reason=f"compared; selection {comp['selection']['status']}",
            )
            return self._save(row, state)

    def verify(self, design_id: str, *, actor: str) -> DesignProjectRow:
        row = self.require(design_id)
        state = json.loads(json.dumps(row.state))
        state["verification"] = d_verify.record(state)
        d_project.advance(
            state,
            "verification_recorded",
            actor=actor,
            at=self._now(),
            reason="verification record written",
        )
        return self._save(row, state)

    def report(self, design_id: str) -> dict[str, Any]:
        row = self.require(design_id)
        return {
            "design_id": row.id,
            "sections": d_report.sections(row.state),
            "markdown": d_report.markdown(row.state),
        }

    def remember(self, design_id: str, *, project_id: str, actor: str) -> dict[str, Any]:
        """Reference a design from a project's memory (user only): a system record with the
        design id, specification version and digest in provenance; its verification levels
        as candidates only the user can confirm."""
        if not _user(actor):
            raise ToolError("forbidden", "only the user can add design memories", status=403)
        if self.memory is None:
            raise ToolError("unavailable", "the memory engine is not configured", status=503)
        row = self.require(design_id)
        with self.store.read() as uow:
            project = uow.projects.get(project_id)
        if project is None:
            raise ToolError("not_found", "project not found", status=404)
        st = row.state
        levels = (st.get("verification") or {}).get("levels") or {}
        sel = (st.get("comparison") or {}).get("selection") or {}
        summary = (
            f"design v{st['version']} status {row.status}; selection "
            f"{sel.get('status', 'not compared')}; verification "
            + (", ".join(f"{k} {v}" for k, v in levels.items()) or "not recorded")
        )
        rep = self.memory.observe_engineering(
            SourceRef(
                source_kind="engineering",
                project_id=project_id,
                privacy=strictest("personal", str(project.metadata.get("privacy", "personal"))),
            ),
            name=f"design: {row.name}"[:200],
            refs={
                "design_project": row.id,
                "design_version": str(st["version"]),
                "spec_digest": row.spec_digest,
                **({"concept_project": row.concept_id} if row.concept_id else {}),
            },
            summary=summary[:1000],
            conclusions=[f"in the model, {(st.get('comparison') or {}).get('statement', '')}"[:500]]
            if st.get("comparison")
            else [],
        )
        return {"design_id": row.id, "project_id": project_id, **rep.as_dict()}


def overview(row: DesignProjectRow) -> dict[str, Any]:
    st = row.state
    configs = st.get("configurations") or []
    return {
        "design_id": row.id,
        "title": st["spec"]["title"],
        "status": row.status,
        "spec_version": st["version"],
        "concept_id": row.concept_id,
        "concept_version": st["links"].get("concept_version"),
        "architecture_id": row.architecture_id,
        "structurally_valid": st["structure"]["valid"],
        "dimensional_coverage": st["checks"]["coverage"],
        "parameters": len(st["spec"]["parameters"]),
        "unknown_parameters": sum(1 for p in st["spec"]["parameters"] if p["origin"] == "unknown"),
        "configurations": len(configs),
        "evaluated": sum(1 for c in configs if c.get("status") == "evaluated"),
        "eligible": sum(1 for c in configs if c.get("eligibility") == "eligible"),
        "pareto": (st.get("comparison") or {}).get("pareto"),
        "selection": ((st.get("comparison") or {}).get("selection") or {}).get("status"),
        "verification": (st.get("verification") or {}).get("levels"),
    }


def _text(row: DesignProjectRow, head: str) -> str:
    o = overview(row)
    return (
        f"{head}: design {row.id} v{o['spec_version']} ({o['status']}); "
        f"{o['configurations']} configuration(s), {o['evaluated']} evaluated, {o['eligible']} "
        f"satisfying every hard constraint in the model; {o['unknown_parameters']} unknown "
        f"parameter(s). {NOT_MANUFACTURING}"
    )[:3000]


# ---- tool argument and output models ---------------------------------------------------------

_ID = Field(max_length=64)


class Links(Args):
    research: list[str] = Field(default_factory=list, max_length=10)
    discovery: list[str] = Field(default_factory=list, max_length=10)


class CreateArgs(Args):
    concept_id: str | None = Field(default=None, max_length=64)
    architecture_id: str | None = Field(default=None, max_length=16)
    spec: DesignSpec | None = None
    links: Links | None = None

    @model_validator(mode="after")
    def _one(self) -> CreateArgs:
        if (self.spec is None) == (self.concept_id is None or self.architecture_id is None):
            raise ValueError("give concept_id and architecture_id, or a spec")
        return self


class DesignOut(Out):
    design_id: str
    status: str
    spec_version: int
    overview: dict[str, Any]
    data: Any = None
    text: str = ""


class UpdateArgs(Args):
    design_id: str = _ID
    changes: dict[str, Any] = Field(max_length=10)
    reason: str = Field(min_length=1, max_length=500)


class GenerateArgs(Args):
    design_id: str = _ID
    limit: int = Field(default=d_configs.MAX_CONFIGS, ge=1, le=d_configs.MAX_CONFIGS)


class EvaluateArgs(Args):
    design_id: str = _ID
    simulate: list[str] | None = Field(default=None, max_length=d_eval.MAX_SIMULATIONS)
    engineering_problem: dict[str, Any] | None = None


class SensitivityArgs(Args):
    design_id: str = _ID
    configurations: list[str] | None = Field(default=None, max_length=d_sens.MAX_CONFIGS)
    outputs: list[str] | None = Field(default=None, max_length=6)


class OptimizeArgs(Args):
    design_id: str = _ID
    rounds: int = Field(default=1, ge=0, le=d_opt.MAX_ROUNDS)


class IdArgs(Args):
    design_id: str = _ID


class InspectArgs(Args):
    design_id: str = _ID
    section: Literal[
        "overview",
        "spec",
        "checks",
        "structure",
        "configurations",
        "calculations",
        "simulations",
        "sensitivity",
        "comparison",
        "verification",
        "versions",
        "lifecycle",
        "links",
        "engineering",
    ] = "overview"


class ReportArgs(Args):
    design_id: str = _ID
    format: Literal["markdown", "json"] = "markdown"


def _svc(ctx: ToolContext) -> DesignService:
    svc: DesignService | None = ctx.design
    if svc is None:
        raise ToolError("unavailable", "the design engine is not configured", status=503)
    return svc


def _health(ctx: ToolContext) -> tuple[str, list[str]]:
    if ctx.design is None:
        return "unavailable", ["the design engine is not configured"]
    return "available", []


def _scopes(tool_id: str) -> Callable[[Any, ToolContext], list[tuple[str, str | None]]]:
    return lambda args, ctx: [(CAPABILITY, tool_id)]


def _sources(args: Any, out: Any) -> tuple[str, str, str | None, list[str]]:
    return ("tool", f"design:{out.design_id}", None, [getattr(out, "text", "")])


def _out(row: DesignProjectRow, head: str, data: Any = None) -> DesignOut:
    return DesignOut(
        design_id=row.id,
        status=row.status,
        spec_version=row.state["version"],
        overview=overview(row),
        data=_bounded(data),
        text=_text(row, head),
    )


async def _create(a: CreateArgs, ctx: ToolContext) -> DesignOut:
    row = _svc(ctx).create(
        concept_id=a.concept_id,
        architecture_id=a.architecture_id,
        spec=a.spec,
        actor=ctx.actor,
        execution_id=ctx.execution_id or None,
        links=a.links.model_dump() if a.links else None,
    )
    st = row.state
    return _out(
        row,
        "Design created",
        {
            "spec": st["spec"],
            "structure": st["structure"],
            "checks": st["checks"],
            "notes": st.get("draft_notes"),
        },
    )


async def _update(a: UpdateArgs, ctx: ToolContext) -> DesignOut:
    row, diff = _svc(ctx).update(a.design_id, a.changes, actor=ctx.actor, reason=a.reason)
    st = row.state
    return _out(
        row,
        f"Design version {st['version']} created",
        {"diff": diff, "structure": st["structure"], "checks": st["checks"]},
    )


async def _generate(a: GenerateArgs, ctx: ToolContext) -> DesignOut:
    row = _svc(ctx).generate(a.design_id, actor=ctx.actor, limit=a.limit)
    return _out(
        row,
        "Configurations generated",
        {"generation": row.state["generation"], "configurations": row.state["configurations"]},
    )


async def _evaluate(a: EvaluateArgs, ctx: ToolContext) -> DesignOut:
    row = await _svc(ctx).evaluate(
        a.design_id,
        actor=ctx.actor,
        execution_id=ctx.execution_id or None,
        simulate=a.simulate,
        engineering_problem=a.engineering_problem,
        cancel=ctx.cancel,
    )
    st = row.state
    return _out(
        row,
        "Configurations evaluated",
        {
            "configurations": st["configurations"],
            "calculations": st["calculations"],
            "simulations": st.get("simulations"),
            "engineering": st.get("engineering"),
        },
    )


async def _sensitivity(a: SensitivityArgs, ctx: ToolContext) -> DesignOut:
    row = await _svc(ctx).sensitivity(
        a.design_id,
        actor=ctx.actor,
        execution_id=ctx.execution_id or None,
        configurations=a.configurations,
        outputs=a.outputs,
        cancel=ctx.cancel,
    )
    return _out(row, "Sensitivity analysed", {"sensitivity": row.state["sensitivity"]})


async def _optimize(a: OptimizeArgs, ctx: ToolContext) -> DesignOut:
    row = await _svc(ctx).optimize(
        a.design_id,
        actor=ctx.actor,
        execution_id=ctx.execution_id or None,
        rounds=a.rounds,
        cancel=ctx.cancel,
    )
    return _out(
        row,
        "Configurations compared",
        {"comparison": row.state["comparison"], "refinements": row.state["refinements"]},
    )


async def _verify(a: IdArgs, ctx: ToolContext) -> DesignOut:
    row = _svc(ctx).verify(a.design_id, actor=ctx.actor)
    return _out(row, "Verification recorded", {"verification": row.state["verification"]})


async def _inspect(a: InspectArgs, ctx: ToolContext) -> DesignOut:
    svc = _svc(ctx)
    row = svc.require(a.design_id)
    st = row.state
    data: Any
    if a.section == "overview":
        data = overview(row)
    elif a.section == "versions":
        data = [
            {
                "spec_version": v.spec_version,
                "digest": v.spec_digest,
                "actor": v.actor,
                "reason": v.reason,
                "at": v.created_at.isoformat(),
            }
            for v in svc.versions(row.id)
        ]
    else:
        data = st.get(a.section)
    return _out(row, f"Section {a.section}", data)


async def _report(a: ReportArgs, ctx: ToolContext) -> DesignOut:
    svc = _svc(ctx)
    rep = svc.report(a.design_id)
    row = svc.require(a.design_id)
    data = {"markdown": rep["markdown"][:350_000]} if a.format == "markdown" else rep
    return _out(row, f"Design report ({len(rep['sections'])} sections)", _bounded(data, 350_000))


_DOC = (
    " Every calculation and simulation is a separate Guardian-checked tool call; values that "
    "are unknown are never assumed; results describe the model, not a device, and are never "
    "a statement of manufacturing readiness."
)


def design_tools() -> list[Tool]:
    defs: list[tuple[str, str, str, type[Args], Handler, str, float]] = [
        (
            CREATE,
            "Design Create",
            "Create a parametric design from a concept architecture "
            "(subsystems, components, interfaces and properties drafted; unknowns stay unknown) "
            "or from a design.spec.v0 specification.",
            CreateArgs,
            _create,
            "compute",
            30.0,
        ),
        (
            UPDATE,
            "Design Update",
            "Change the design (parameters with provenance, variables, "
            "equations, constraints, objectives, dynamics) as a new version; earlier versions are "
            "kept. Values attributed to the user, a measurement or a manufacturer are user-only.",
            UpdateArgs,
            _update,
            "compute",
            30.0,
        ),
        (
            GENERATE,
            "Design Generate",
            "Generate bounded candidate configurations from the "
            "design variables (levels, discrete values, component or architecture alternatives); "
            "configurations violating a hard constraint on a fixed quantity are rejected.",
            GenerateArgs,
            _generate,
            "compute",
            30.0,
        ),
        (
            EVALUATE,
            "Design Evaluate",
            "Evaluate every configuration's equations "
            "(science.evaluate_model) and simulate the dynamics of selected configurations "
            "(science.simulate_ode); optionally analyse a supplied engineering problem "
            "(engineering.analyze); check constraints.",
            EvaluateArgs,
            _evaluate,
            "compute",
            290.0,
        ),
        (
            SENSITIVITY,
            "Design Sensitivity",
            "Local (±5 %) and one-at-a-time interval "
            "sensitivity of chosen outputs for up to three configurations; reports high-impact "
            "unknowns and assumptions, or that the analysis cannot be performed responsibly.",
            SensitivityArgs,
            _sensitivity,
            "compute",
            290.0,
        ),
        (
            OPTIMIZE,
            "Design Optimize",
            "Compare configurations on the objectives (Pareto set, "
            "trade-offs, selection only when weights justify it) with optional bounded "
            "refinement rounds around the Pareto set.",
            OptimizeArgs,
            _optimize,
            "compute",
            290.0,
        ),
        (
            VERIFY,
            "Design Verify",
            "Write the verification record: structural validity, "
            "mathematical evaluation, numerical verification, constraint satisfaction in the model "
            "and experimental demonstration, kept separate.",
            IdArgs,
            _verify,
            "compute",
            30.0,
        ),
        (
            INSPECT,
            "Design Inspect",
            "Read one section of a design.",
            InspectArgs,
            _inspect,
            "none",
            20.0,
        ),
        (
            REPORT,
            "Design Report",
            "The traceable design report (18 sections).",
            ReportArgs,
            _report,
            "none",
            30.0,
        ),
    ]
    tools: list[Tool] = []
    for tid, name, desc, a_model, handler, side, timeout in defs:
        d = define(
            id=tid,
            name=name,
            description=desc,
            category="design",
            input_model=a_model,
            output_model=DesignOut,
            capabilities=(CAPABILITY,),
            risk=0,
            side_effect=side,
            status="partial" if tid in (CREATE, EVALUATE, SENSITIVITY, OPTIMIZE) else "implemented",
            note={
                CREATE: "Drafts from a concept architecture carry no values the concept did "
                "not supply.",
                EVALUATE: "Simulation needs the scientific extra; computations describe the model.",
                SENSITIVITY: "Local, one-at-a-time; not uncertainty propagation or reliability.",
                OPTIMIZE: "Bounded grid refinement; not a global optimiser.",
            }.get(tid, ""),
            timeout_s=timeout,
            limits=Limits(max_input_bytes=400_000, max_output_bytes=400_000),
            idempotent=side == "none",
            documentation=desc + _DOC,
        )
        tools.append(Tool(d, a_model, DesignOut, handler, _scopes(tid), _sources, _health))
    return tools

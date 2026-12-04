"""Engineering tools: ``engineering.analyze``, ``engineering.compare``, ``engineering.inspect``,
``engineering.verify`` (Day 15).

``engineering.analyze`` runs the Engineering Engine on a validated ``engineering.problem.v0``
specification. Every calculation and simulation the analysis needs is a separate tool call
(``science.evaluate_model``, ``science.simulate_ode``) made through the tool service as the
same actor, so Guardian decides each one and each is persisted as a computation record; the
analysis stores their ids. The other three tools only read a stored analysis.

All four require the single R0 capability ``engineering.analysis``; none accepts a path, URL,
command or code. The analysis record is persisted in ``engineering_analysis``.
"""

from __future__ import annotations

import asyncio
import builtins
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import Field

from vector.engineering import ANALYZE, COMPARE, FEASIBILITY, INSPECT, VERIFY
from vector.engineering import report as eng_report
from vector.engineering.analysis import EngineeringEngine
from vector.engineering.compare import compare
from vector.engineering.spec import EngineeringProblem
from vector.engineering.verify import Claim, verify
from vector.memory.models import SourceRef, strictest
from vector.persistence.models import EngineeringAnalysisRow
from vector.persistence.ports import Store
from vector.tools.base import Args, Out, Tool, ToolContext, define
from vector.tools.models import Limits, ToolError

CAPABILITY = "engineering.analysis"
SECTIONS = (
    "overview",
    "stages",
    "requirements",
    "information",
    "conditions",
    "model",
    "candidates",
    "results",
    "evaluation",
    "comparison",
    "verification",
    "assessment",
    "provenance",
    "report",
)


class EngineeringService:
    """Runs analyses (one at a time) and stores them. ``tools`` is set once the tool service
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
        self.engine = EngineeringEngine(self._clock)
        self._lock = asyncio.Lock()

    async def analyze(
        self,
        problem: EngineeringProblem,
        *,
        actor: str,
        execution_id: str | None = None,
        research_id: str | None = None,
    ) -> EngineeringAnalysisRow:
        if self.tools is None:
            raise ToolError("unavailable", "the tool service is not configured", status=503)
        if research_id is not None:
            with self.store.read() as uow:
                if uow.research.get_research(research_id) is None:
                    raise ToolError("not_found", "research not found", status=404)
        aid = str(uuid.uuid4())

        async def submit(tool_id: str, arguments: dict[str, Any]) -> dict[str, Any]:
            rec = await self.tools.submit(
                tool_id,
                arguments,
                actor=actor,
                origin={"engineering_analysis": aid, "research_id": research_id},
                within=execution_id,
            )
            return {
                "execution_id": rec.id,
                "status": rec.status,
                "approval_id": rec.approval_id,
                "output": (rec.result or {}).get("output"),
                "error": rec.error or None,
            }

        async with self._lock:  # one analysis at a time: each makes up to 13 worker calls
            record = await self.engine.analyze(problem, analysis_id=aid, submit=submit)
        record["origin"] = {
            "actor": actor,
            "tool_execution": execution_id,
            "research_id": research_id,
        }
        row = EngineeringAnalysisRow(
            id=aid,
            name=problem.name,
            domain=problem.domain,
            status=record["status"],
            verification_status=record["verification"]["status"],
            problem_digest=record["problem_digest"],
            execution_id=execution_id,
            actor=actor,
            research_id=research_id,
            record=record,
            created_at=self._clock(),
        )
        with self.store.transaction() as uow:
            uow.engineering.insert_analysis(row)
            if research_id is not None:
                # the analysis's calculations and simulations are linked to the research as
                # computations (with their own verification status), never as evidence
                for c in record["computations"]:
                    if c.get("computation_id"):
                        uow.scientific.update_computation_context(
                            str(c["computation_id"]),
                            research_id=research_id,
                            context={
                                "purpose": f"engineering analysis {aid} ({c['kind']} for "
                                f"{', '.join(c['candidates'])})",
                                "inputs": "user_provided",
                                "execution_id": c.get("execution_id"),
                                "engineering_analysis": aid,
                                "linked_by": actor,
                                "linked_at": self._clock().isoformat(),
                            },
                        )
        return row

    def get(self, analysis_id: str) -> EngineeringAnalysisRow | None:
        with self.store.read() as uow:
            return uow.engineering.get_analysis(analysis_id)

    def require(self, analysis_id: str) -> EngineeringAnalysisRow:
        row = self.get(analysis_id)
        if row is None:
            raise ToolError("not_found", "no such engineering analysis", status=404)
        return row

    def list(
        self,
        *,
        research_id: str | None = None,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> builtins.list[EngineeringAnalysisRow]:
        with self.store.read() as uow:
            return list(
                uow.engineering.analyses(
                    research_id=research_id, status=status, limit=limit, offset=offset
                )
            )

    def compare(
        self,
        analysis_id: str,
        *,
        weights: dict[str, float] | None = None,
        exclude: builtins.list[str] | None = None,
    ) -> dict[str, Any]:
        """Re-compare the stored candidates with other weights (no new computation)."""
        rec = self.require(analysis_id).record
        objectives = [dict(o) for o in rec["problem"]["objectives"]]
        unknown = sorted(set(weights or {}) - {o["id"] for o in objectives})
        if unknown:
            raise ToolError("invalid_arguments", f"no objectives {unknown}", status=422)
        for o in objectives:
            if weights and o["id"] in weights:
                o["weight"] = weights[o["id"]]
        cands = [c["id"] for c in rec["candidates"] if c["id"] not in set(exclude or [])]
        flat = {c: {k: v.get("value") for k, v in rec["results"][c].items()} for c in cands}
        out = compare(
            objectives,
            cands,
            flat,
            {c: rec["comparison"]["eligibility"][c] for c in cands},
            units={k: q.get("unit") for k, q in rec["model"]["quantities"].items()},
            currencies={c["id"]: c["cost"]["currency"] for c in rec["candidates"] if c.get("cost")},
        )
        out["weights"] = {o["id"]: o.get("weight") for o in objectives}
        out["excluded_by_request"] = sorted(set(exclude or []))
        return out

    # ---- memory ----------------------------------------------------------------------------

    def _memory(self) -> Any:
        if self.memory is None:
            raise ToolError("unavailable", "the memory engine is not configured", status=503)
        return self.memory

    def remember(self, analysis_id: str, *, project_id: str, actor: str) -> dict[str, Any]:
        """Reference a stored analysis from a project's memory (user action only). The
        reference is a system record carrying the analysis id, tool execution, problem digest
        and research id in provenance; its conclusions are stored as candidates, which only
        the user can confirm or reject (memory API). Nothing is copied but the summary: the
        analysis itself stays in ``engineering_analysis``."""
        if not actor.startswith("user:"):
            raise ToolError("forbidden", "only the user can add engineering memories", status=403)
        row = self.require(analysis_id)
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
        rec = row.record
        sel = rec["comparison"]["selection"]
        summary = (
            f"status {row.status}; {rec['assessment']['overall'].replace('_', ' ')}; "
            f"verification {row.verification_status.replace('_', ' ')}; selection "
            f"{sel['status']}" + (f" {sel['candidate']}" if sel.get("candidate") else "")
        )
        refs = {
            "engineering_analysis": row.id,
            "problem_digest": row.problem_digest,
            **({"execution_id": row.execution_id} if row.execution_id else {}),
            **({"research_id": row.research_id} if row.research_id else {}),
        }
        report = self._memory().observe_engineering(
            SourceRef(
                source_kind="engineering",
                project_id=project_id,
                privacy=strictest(*levels),
            ),
            name=row.name,
            refs=refs,
            summary=summary,
            conclusions=[c["statement"] for c in rec["assessment"]["conclusions"]],
        )
        return {"analysis_id": row.id, "project_id": project_id, **report.as_dict()}

    def memory_references(
        self, analysis_id: str, *, project_id: str | None = None
    ) -> builtins.list[dict[str, Any]]:
        self.require(analysis_id)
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
                "engineering_analysis", analysis_id, project_id=project_id
            )
        ]

    def verify(self, analysis_id: str, claims: builtins.list[Claim]) -> dict[str, Any]:
        return verify(self.require(analysis_id).record, claims)


# ---- tools --------------------------------------------------------------------------------------


class AnalyzeArgs(Args):
    problem: EngineeringProblem
    research_id: str | None = Field(default=None, max_length=64)


class AnalysisOut(Out):
    analysis_id: str
    status: str
    overall: str
    verification_status: str
    candidates: dict[str, str]
    selection: dict[str, Any]
    pareto: list[str]
    missing: list[str]
    computations: list[dict[str, Any]]
    conclusions: list[str]
    feasibility: str
    problem_digest: str
    text: str


class CompareArgs(Args):
    analysis_id: str = Field(max_length=64)
    weights: dict[str, float] = Field(default_factory=dict, max_length=10)
    exclude: list[str] = Field(default_factory=list, max_length=12)


class CompareOut(Out):
    analysis_id: str
    comparison: dict[str, Any]
    text: str


class InspectArgs(Args):
    analysis_id: str = Field(max_length=64)
    section: Literal[
        "overview",
        "stages",
        "requirements",
        "information",
        "conditions",
        "model",
        "candidates",
        "results",
        "evaluation",
        "comparison",
        "verification",
        "assessment",
        "provenance",
        "report",
    ] = "overview"
    candidate: str | None = Field(default=None, max_length=40)


class InspectOut(Out):
    analysis_id: str
    section: str
    data: Any = None
    text: str


class VerifyArgs(Args):
    analysis_id: str = Field(max_length=64)
    claims: list[Claim] = Field(default_factory=list, max_length=20)


class VerifyOut(Out):
    analysis_id: str
    status: str
    checks: list[dict[str, Any]]
    claims: list[dict[str, Any]]
    feasibility: str
    text: str


def _svc(ctx: ToolContext) -> EngineeringService:
    svc: EngineeringService | None = ctx.engineering
    if svc is None:
        raise ToolError("unavailable", "the engineering engine is not configured", status=503)
    return svc


def _health(ctx: ToolContext) -> tuple[str, list[str]]:
    if ctx.engineering is None:
        return "unavailable", ["the engineering engine is not configured"]
    return "available", []


def _sources_for(prefix: str) -> Callable[[Any, Any], tuple[str, str, str | None, list[str]]]:
    def sources(args: Any, out: Any) -> tuple[str, str, str | None, list[str]]:
        return (
            "tool",
            f"engineering:{out.analysis_id}{prefix}",
            getattr(out, "problem_digest", None),
            [],
        )

    return sources


def _scopes(tool_id: str) -> Callable[[Any, ToolContext], list[tuple[str, str | None]]]:
    return lambda args, ctx: [(CAPABILITY, tool_id)]


def _out(row: EngineeringAnalysisRow) -> AnalysisOut:
    o = eng_report.overview(row.record)
    return AnalysisOut(
        analysis_id=row.id,
        status=o["status"],
        overall=o["overall"],
        verification_status=o["verification_status"],
        candidates=o["candidates"],
        selection=o["selection"],
        pareto=o["pareto"],
        missing=o["missing"],
        computations=o["computations"],
        conclusions=o["conclusions"],
        feasibility=FEASIBILITY,
        problem_digest=row.problem_digest,
        text=eng_report.text(row.record),
    )


async def _analyze(args: AnalyzeArgs, ctx: ToolContext) -> AnalysisOut:
    row = await _svc(ctx).analyze(
        args.problem,
        actor=ctx.actor,
        execution_id=ctx.execution_id or None,
        research_id=args.research_id,
    )
    return _out(row)


async def _compare(args: CompareArgs, ctx: ToolContext) -> CompareOut:
    out = _svc(ctx).compare(args.analysis_id, weights=args.weights, exclude=args.exclude)
    sel = out["selection"]
    return CompareOut(
        analysis_id=args.analysis_id,
        comparison=out,
        text=(
            f"Comparison of analysis {args.analysis_id}: selection {sel['status']} - "
            f"{sel['reason']}; "
            f"Pareto set {out['pareto'] or 'empty'}. {FEASIBILITY}"
        )[:3000],
    )


def section(rec: dict[str, Any], name: str, candidate: str | None = None) -> Any:
    if name == "overview":
        return eng_report.overview(rec)
    if name == "report":
        return eng_report.markdown(rec)
    if name == "provenance":
        return {
            "computations": rec["computations"],
            "origin": rec.get("origin"),
            "problem_digest": rec["problem_digest"],
        }
    if name == "conditions":
        return rec["conditions"]
    if name in ("results", "evaluation") and candidate is not None:
        if candidate not in rec[name]:
            raise ToolError("not_found", f"no candidate {candidate}", status=404)
        return {candidate: rec[name][candidate]}
    return rec[name]


async def _inspect(args: InspectArgs, ctx: ToolContext) -> InspectOut:
    row = _svc(ctx).require(args.analysis_id)
    data = section(row.record, args.section, args.candidate)
    text = data if isinstance(data, str) else eng_report.text(row.record)
    return InspectOut(analysis_id=row.id, section=args.section, data=data, text=text[:3000])


async def _verify(args: VerifyArgs, ctx: ToolContext) -> VerifyOut:
    out = _svc(ctx).verify(args.analysis_id, list(args.claims))
    lines = [f"Verification of analysis {args.analysis_id}: {out['status']}"]
    lines += [f"{c['check']}: {c['outcome']}" for c in out["checks"]]
    lines += [
        f"claim {c['claim']['kind']} {c['claim'].get('candidate') or ''}: {c['verdict']}"
        for c in out["claims"]
    ]
    lines.append(FEASIBILITY)
    return VerifyOut(
        analysis_id=args.analysis_id,
        status=out["status"],
        checks=out["checks"],
        claims=out["claims"],
        feasibility=out["feasibility"],
        text="\n".join(lines)[:3000],
    )


_DOC = (
    " Requires only the capability engineering.analysis (R0). No code, paths, URLs or commands "
    "are accepted. Engineering feasibility is never established by these tools."
)


def engineering_tools() -> list[Tool]:
    analyze = define(
        id=ANALYZE,
        name="Engineering Analysis",
        description="Analyse a structured engineering problem: requirements, missing information, "
        "constraints, model, candidates, calculations and simulations (each a separate "
        "Guardian-checked tool call), comparison, verification and a traceable report.",
        category="engineering",
        input_model=AnalyzeArgs,
        output_model=AnalysisOut,
        capabilities=(CAPABILITY,),
        risk=0,
        side_effect="compute",
        status="partial",
        note="Four built-in templates (mass-spring-damper, lumped thermal, axial member, energy "
        "use) plus user-defined algebraic and ODE models; rule-based requirement extraction.",
        timeout_s=290.0,
        limits=Limits(max_input_bytes=64_000, max_output_bytes=200_000),
        idempotent=False,
        documentation="Input: an engineering.problem.v0 specification (objectives, requirements, "
        "constraints, design variables, parameters, assumptions, required outputs, acceptance "
        "criteria, verification methods, model, candidates). Output: the analysis id, status, "
        "per-candidate assessment, justified selection or none, Pareto set, missing "
        "information, the calculations and simulations with their computation ids and "
        "verification statuses, conclusions and the feasibility statement. Calculations use "
        "science.evaluate_model and simulations science.simulate_ode through Guardian." + _DOC,
    )
    cmp_ = define(
        id=COMPARE,
        name="Engineering Compare",
        description="Re-compare the candidates of a stored engineering analysis with other "
        "objective weights or exclusions (no new computation).",
        category="engineering",
        input_model=CompareArgs,
        output_model=CompareOut,
        capabilities=(CAPABILITY,),
        risk=0,
        side_effect="none",
        status="implemented",
        documentation="Input: analysis_id, weights by objective id, candidates to exclude. "
        "Output: criteria values, eligible candidates, Pareto set, trade-offs, weighted scores "
        "and a selection only when the criteria and weights justify one." + _DOC,
    )
    insp = define(
        id=INSPECT,
        name="Engineering Inspect",
        description="Read a section of a stored engineering analysis (bounded).",
        category="engineering",
        input_model=InspectArgs,
        output_model=InspectOut,
        capabilities=(CAPABILITY,),
        risk=0,
        side_effect="none",
        status="implemented",
        limits=Limits(max_output_bytes=400_000),
        documentation=f"Input: analysis_id, section ({', '.join(SECTIONS)}), optional candidate. "
        "Output: that section of the record, or the Markdown report." + _DOC,
    )
    ver = define(
        id=VERIFY,
        name="Engineering Verify",
        description="Run the engineering verification checks on a stored analysis and check "
        "claims about it (meets requirement, satisfies condition, best candidate, verified, "
        "feasible, safe).",
        category="engineering",
        input_model=VerifyArgs,
        output_model=VerifyOut,
        capabilities=(CAPABILITY,),
        risk=0,
        side_effect="none",
        status="implemented",
        documentation="Input: analysis_id and up to 20 claims. Output: requirement coverage, "
        "constraint satisfaction, missing parameters, assumption validity, mathematical "
        "consistency, calculation and simulation verification, unsupported conclusions, "
        "uncertainty disclosure, and a verdict per claim. Claims of feasibility or safety are "
        "never supported." + _DOC,
    )
    return [
        Tool(
            analyze, AnalyzeArgs, AnalysisOut, _analyze, _scopes(ANALYZE), _sources_for(""), _health
        ),
        Tool(
            cmp_,
            CompareArgs,
            CompareOut,
            _compare,
            _scopes(COMPARE),
            _sources_for("#compare"),
            _health,
        ),
        Tool(
            insp,
            InspectArgs,
            InspectOut,
            _inspect,
            _scopes(INSPECT),
            _sources_for("#inspect"),
            _health,
        ),
        Tool(
            ver, VerifyArgs, VerifyOut, _verify, _scopes(VERIFY), _sources_for("#verify"), _health
        ),
    ]

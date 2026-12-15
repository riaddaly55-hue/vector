"""Scientific computing tools: ``math.*`` and ``science.*`` (Day 13).

Each operation of ``vector.scientific.catalog`` is registered as its own tool with a strict
input schema (the operation's spec), a strict output schema, a timeout above the worker's
wall-clock limit, risk R0 and the single capability ``compute.structured`` scoped to the
operation name. Guardian decides every call like any other tool; being able to compute grants
nothing else: no file, network or process capability is attached to these tools.

The ``ComputeService`` runs computations through ``vector.scientific.ComputeEngine`` and
persists a computation record for every outcome (completed, failed, timed out, cancelled).
"""

from __future__ import annotations

import asyncio
import builtins
import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, cast

from pydantic import Field

from vector.memory.models import SourceRef, strictest
from vector.persistence.models import ComputationRow
from vector.persistence.ports import Store
from vector.scientific import OPERATIONS, ComputationRecord, ComputeEngine, ComputeError
from vector.scientific.catalog import Operation
from vector.scientific.verify import Verification
from vector.simulation import DOMAIN_OPERATIONS, STRUCTURAL, THERMAL, domain_summary
from vector.simulation import OPERATION as SIMULATE
from vector.simulation import summary as simulation_summary
from vector.tools.base import Args, Out, Tool, ToolContext, define
from vector.tools.models import Limits, ToolError

EXTRA = {
    "sympy": "symbolic",
    "mpmath": "symbolic",
    "numpy": "numerical",
    "scipy": "numerical",
    "pint": "units",
}
ERROR_STATUS = {
    "invalid_expression": 422,
    "invalid_request": 422,
    "invalid_unit": 422,
    "dimension_mismatch": 422,
    "unsupported_operation": 404,
    "limit_exceeded": 413,
    "output_too_large": 413,
    "dependency_unavailable": 503,
    "timeout": 504,
    "cpu_limit": 504,
    "memory_limit": 507,
}


class ComputationOut(Out):
    computation_id: str
    operation: str
    status: str
    result: Any = None
    units: str | None = None
    verification: dict[str, Any]
    method: str = ""
    precision: str = ""
    convergence: str = ""
    assumptions: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    normalized: dict[str, Any] = Field(default_factory=dict)
    reproducibility: dict[str, Any] = Field(default_factory=dict)
    text: str  # bounded human-readable summary (what an agent reads)


def _compact(value: Any, limit: int = 1500) -> str:
    s = json.dumps(value, ensure_ascii=False, separators=(", ", ": "), default=str)
    return s if len(s) <= limit else s[: limit - 1] + "…"


def summary_text(rec: ComputationRecord) -> str:
    if rec.operation == SIMULATE:  # a bounded overview, not the trajectory arrays
        return simulation_summary.text(rec.model_dump(mode="json"))
    if rec.operation in DOMAIN_OPERATIONS:  # structural / thermal: bounded, no fields
        return domain_summary.text(rec.model_dump(mode="json"))
    v = rec.verification
    parts = [
        f"{rec.operation} ({rec.status}); computation {rec.id}",
        f"result: {_compact(rec.output)}" + (f" [{rec.output_units}]" if rec.output_units else ""),
        f"verification: {v.status.replace('_', ' ')} - {v.summary}",
        f"method: {rec.method}; precision: {rec.precision}; convergence: {rec.convergence}",
    ]
    if rec.assumptions:
        parts.append("assumptions: " + "; ".join(rec.assumptions))
    if rec.warnings:
        parts.append("warnings: " + "; ".join(rec.warnings))
    if rec.limitations:
        parts.append("limitations: " + "; ".join(rec.limitations))
    parts.append("a computation does not establish the truth of its input assumptions")
    return "\n".join(parts)[:3000]


class ComputeService:
    """Runs computations and persists their records."""

    def __init__(
        self,
        store: Store,
        engine: ComputeEngine | None = None,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.store = store
        self.engine = engine or ComputeEngine()
        self._clock = clock or (lambda: datetime.now(UTC))

    def _persist(self, rec: ComputationRecord, *, actor: str, execution_id: str | None) -> None:
        with self.store.transaction() as uow:
            uow.scientific.insert_computation(
                ComputationRow(
                    id=rec.id,
                    operation=rec.operation,
                    status=rec.status,
                    verification_status=rec.verification.status,
                    request_digest=rec.reproducibility.request_digest,
                    execution_id=execution_id,
                    actor=actor,
                    record=rec.model_dump(mode="json"),
                    created_at=rec.created_at,
                )
            )

    async def compute(
        self,
        operation: str,
        params: dict[str, Any],
        *,
        actor: str,
        execution_id: str | None = None,
        cancel: asyncio.Event | None = None,
    ) -> ComputationRecord:
        origin = {"actor": actor, **({"tool_execution": execution_id} if execution_id else {})}
        try:
            rec = await self.engine.compute(operation, params, origin=origin, cancel=cancel)
        except asyncio.CancelledError:
            # the tool service cancelled the handler: record it, then let the cancel propagate
            err = ComputeError("cancelled", "cancelled; the worker was stopped")
            self._persist(
                self.engine.failed_record(operation, params, origin, err),
                actor=actor,
                execution_id=execution_id,
            )
            raise
        self._persist(rec, actor=actor, execution_id=execution_id)
        return rec

    def get(self, computation_id: str) -> ComputationRow | None:
        with self.store.read() as uow:
            return uow.scientific.get_computation(computation_id)

    def list(
        self,
        *,
        execution_id: str | None = None,
        research_id: str | None = None,
        operation: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[ComputationRow]:
        with self.store.read() as uow:
            return list(
                uow.scientific.computations(
                    execution_id=execution_id,
                    research_id=research_id,
                    operation=operation,
                    limit=limit,
                    offset=offset,
                )
            )

    def remember(
        self, computation_id: str, *, project_id: str, actor: str, memory: Any
    ) -> dict[str, Any]:
        """Reference a stored computation or simulation from a project's memory (the user's
        action only). One system record carries the computation id, the tool execution and
        the request digest in provenance; the record itself stays in ``computation``."""
        if not actor.startswith("user:"):
            raise ToolError("forbidden", "only the user can add computation memories", status=403)
        if memory is None:
            raise ToolError("unavailable", "the memory engine is not configured", status=503)
        row = self.get(computation_id)
        if row is None:
            raise ToolError("not_found", "no such computation", status=404)
        if row.status != "completed":
            raise ToolError(
                "invalid_state", f"the computation {row.status}; nothing to remember", status=409
            )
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
        verification = (rec.get("verification") or {}).get("status", row.verification_status)
        if row.operation == SIMULATE:
            o = simulation_summary.overview(rec)
            kind, name = "simulation", str(o.get("name") or "simulation")
            summary = (
                f"{len(o.get('states') or [])} state(s) over {o.get('t_span')}; final "
                f"{_compact(o.get('final'), 200)}; verification {verification.replace('_', ' ')}"
            )
        else:
            kind, name = "computation", row.operation
            units = rec.get("output_units")
            summary = (
                f"{row.operation} result {_compact(rec.get('output'), 200)}"
                + (f" [{units}]" if units else "")
                + f"; verification {verification.replace('_', ' ')}"
            )
        refs = {
            "computation": row.id,
            "request_digest": row.request_digest,
            **({"execution_id": row.execution_id} if row.execution_id else {}),
            **({"research_id": row.research_id} if row.research_id else {}),
        }
        report = memory.observe_computation(
            SourceRef(source_kind="computation", project_id=project_id, privacy=strictest(*levels)),
            kind=kind,
            name=name,
            refs=refs,
            summary=summary,
        )
        return {"computation_id": row.id, "project_id": project_id, **report.as_dict()}

    def memory_references(
        self, computation_id: str, *, project_id: str | None, memory: Any
    ) -> builtins.list[dict[str, Any]]:
        if memory is None:
            return []
        return [
            {
                "memory_id": m.id,
                "kind": m.kind,
                "status": m.status,
                "epistemic": m.epistemic,
                "privacy": m.privacy,
                "project_id": m.project_id,
                "content": m.content,
                "created_at": m.created_at.isoformat(),
            }
            for m in memory.referencing("computation", computation_id, project_id=project_id)
        ]

    def attach(self, computation_id: str, *, research_id: str, context: dict[str, Any]) -> None:
        with self.store.transaction() as uow:
            uow.scientific.update_computation_context(
                computation_id, research_id=research_id, context=context
            )


def _args_model(op: Operation) -> type[Args]:
    name = op.spec.__name__.removesuffix("Spec") + "Args"
    return cast(type[Args], type(name, (op.spec, Args), {"__module__": __name__}))


NOTES = {
    "math.solve": "Closed-form solving; for non-polynomial equations the solution set may be "
    "incomplete and is reported as such.",
    "math.integrate": "Falls back to a labelled numerical value when no closed form exists.",
    "science.statistics": "Descriptive statistics need no optional package; inference "
    "(intervals, p-values, tests) needs SciPy and is reported separately.",
    "science.numerical": "Floating-point methods with error estimates; never presented as exact.",
    SIMULATE: "Declarative ODE initial-value simulation (solve_ivp, allowlisted solvers); checked "
    "by a refinement run at tighter tolerances, invariants and optional analytical solutions. "
    "A simulation cannot establish that its assumptions represent reality.",
    STRUCTURAL: "Linear-elastic 2D frame/truss (direct stiffness method, pure Python, SI units); "
    "checked by the solve residual, global equilibrium and, for textbook cases, closed-form "
    "deflections and moments. A simulation cannot establish that its model represents reality.",
    THERMAL: "1D/2D steady or transient heat conduction (finite volume, pure Python, SI units); "
    "checked by the residual, the energy balance, closed-form solutions where the case is "
    "classical and a grid or time-step refinement. A simulation cannot establish that its "
    "model represents reality.",
}


def _tool(op: Operation) -> Tool:
    model = _args_model(op)
    category = op.name.split(".")[0]
    requires = ", ".join(op.requires) or "no optional package"
    definition = define(
        id=op.name,
        name=op.name.split(".")[1].replace("_", " ").title(),
        description=f"{op.summary[0].upper()}{op.summary[1:]} (structured; runs in a "
        "resource-limited worker).",
        category=category,
        input_model=model,
        output_model=ComputationOut,
        capabilities=("compute.structured",),
        risk=0,
        side_effect="compute",
        status="implemented",
        note=NOTES.get(op.name, ""),
        timeout_s=60.0,
        limits=Limits(max_input_bytes=64_000, max_output_bytes=400_000),
        documentation=(
            f"{op.summary}. Input is a structured specification; expressions use the safe "
            "expression language (no code is executed). Output: result, verification status "
            "and checks, method, precision, convergence, assumptions, warnings, limitations and "
            f"a reproducibility digest. Requires: {requires}. The computation runs in a "
            "separate worker with memory, CPU, time and output limits, no network namespace "
            "where the OS allows it, and no file writes."
        ),
    )

    async def handler(args: Any, ctx: ToolContext) -> ComputationOut:
        svc: ComputeService | None = ctx.compute
        if svc is None:
            raise ToolError("unavailable", "the compute engine is not configured", status=503)
        params = args.model_dump(mode="json")
        rec = await svc.compute(
            op.name,
            params,
            actor=ctx.actor,
            execution_id=ctx.execution_id or None,
            cancel=ctx.cancel,
        )
        if rec.status != "completed":
            err = rec.errors[0] if rec.errors else {"code": "internal_error", "message": "?"}
            code = str(err.get("code", "internal_error"))
            raise ToolError(
                code,
                str(err.get("message", code)),
                status=ERROR_STATUS.get(code, 500),
                computation_id=rec.id,
                **{k: v for k, v in err.items() if k not in ("code", "message")},
            )
        return ComputationOut(
            computation_id=rec.id,
            operation=rec.operation,
            status=rec.status,
            result=rec.output,
            units=rec.output_units,
            verification=rec.verification.model_dump(mode="json"),
            method=rec.method,
            precision=rec.precision,
            convergence=rec.convergence,
            assumptions=rec.assumptions,
            warnings=rec.warnings,
            limitations=rec.limitations,
            normalized=rec.normalized,
            reproducibility={
                **rec.reproducibility.model_dump(mode="json"),
                "libraries": rec.libraries,
            },
            text=summary_text(rec),
        )

    def scopes(args: Any, ctx: ToolContext) -> list[tuple[str, str | None]]:
        return [("compute.structured", op.name)]

    def sources(args: Any, out: Any) -> tuple[str, str, str | None, list[str]]:
        return (
            "tool",
            f"computation:{out.computation_id}",
            out.reproducibility.get("request_digest"),
            [],
        )

    def health(ctx: ToolContext) -> tuple[str, list[str]]:
        svc: ComputeService | None = ctx.compute
        if svc is None:
            return "unavailable", ["the compute engine is not configured"]
        absent = svc.engine.missing_packages(op.name)
        if absent:
            extras = sorted({EXTRA.get(p, "scientific") for p in absent})
            return "unavailable", [
                f"optional package(s) {', '.join(absent)} not installed "
                f"(install with: uv sync --extra {' --extra '.join(extras)})"
            ]
        return "available", []

    return Tool(definition, model, ComputationOut, handler, scopes, sources, health)


def science_tools() -> list[Tool]:
    return [_tool(op) for op in OPERATIONS.values()]


__all__ = ["ComputationOut", "ComputeService", "Verification", "science_tools", "summary_text"]

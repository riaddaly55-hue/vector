"""Bounded, human-readable views of stored simulation results (no raw arrays)."""

from __future__ import annotations

from typing import Any

from vector.simulation import OPERATION

REALITY = (
    "A simulation cannot independently establish that its assumptions (equations, parameters, "
    "initial conditions) represent reality."
)


def is_simulation(record: dict[str, Any]) -> bool:
    return record.get("operation") == OPERATION


def overview(record: dict[str, Any]) -> dict[str, Any]:
    """Identity, specification, solver, verification and key numbers of a simulation."""
    spec = record.get("parameters") or {}
    out = record.get("output") or {}
    v = record.get("verification") or {}
    solver = out.get("solver") or {}
    return {
        "simulation_id": record.get("id"),
        "name": spec.get("name"),
        "status": record.get("status"),
        "verification_status": v.get("status", "not_verified"),
        "verification_summary": v.get("summary", ""),
        "schema_version": spec.get("schema_version"),
        "independent_variable": spec.get("independent_variable"),
        "states": [s.get("name") for s in spec.get("states", [])],
        "equations": spec.get("equations", {}),
        "parameters": {p.get("name"): p.get("value") for p in spec.get("parameters", [])},
        "initial": {s.get("name"): s.get("initial") for s in spec.get("states", [])},
        "t_span": spec.get("t_span"),
        "solver": spec.get("solver"),
        "tolerances": {"rtol": spec.get("rtol"), "atol": spec.get("atol")},
        "points": out.get("points"),
        "final": out.get("final"),
        "range": out.get("range"),
        "solver_report": {
            k: solver.get(k) for k in ("success", "message", "nfev", "njev", "rhs_evaluations")
        }
        if solver
        else None,
        "estimated_global_error": (out.get("diagnostics") or {}).get("estimated_global_error"),
        "warnings": record.get("warnings", []),
        "errors": record.get("errors", []),
        "request_digest": (record.get("reproducibility") or {}).get("request_digest"),
        "origin": record.get("origin", {}),
        "created_at": record.get("created_at"),
    }


def text(record: dict[str, Any], limit: int = 3000) -> str:
    o = overview(record)
    eqs = "; ".join(f"d{k}/d{o['independent_variable']} = {e}" for k, e in o["equations"].items())
    lines = [
        f"simulation {o['simulation_id']} ({o['name']}): {o['status']}",
        f"model: {eqs}",
        f"parameters: {o['parameters']}; initial: {o['initial']}; span: {o['t_span']}",
        f"solver: {o['solver']} rtol={o['tolerances']['rtol']} atol={o['tolerances']['atol']}",
        f"verification: {str(o['verification_status']).replace('_', ' ')} - "
        f"{o['verification_summary']}",
    ]
    if o["final"] is not None:
        lines.append(f"final values: {o['final']}; ranges: {o['range']}")
        lines.append(f"estimated global error: {o['estimated_global_error']}")
    if o["warnings"]:
        lines.append("warnings: " + "; ".join(map(str, o["warnings"])))
    if o["errors"]:
        lines.append("errors: " + "; ".join(str(e.get("message")) for e in o["errors"]))
    lines.append(REALITY)
    return "\n".join(lines)[:limit]


def data(
    record: dict[str, Any], *, offset: int = 0, limit: int = 200, states: list[str] | None = None
) -> dict[str, Any]:
    """A bounded window of the stored trajectory."""
    out = record.get("output") or {}
    ts = out.get("t") or []
    names = list((out.get("states") or {}).keys())
    chosen = [s for s in (states or names) if s in names]
    unknown = [s for s in (states or []) if s not in names]
    end = min(len(ts), offset + limit)
    return {
        "simulation_id": record.get("id"),
        "independent_variable": out.get("independent_variable"),
        "total_points": len(ts),
        "offset": offset,
        "count": max(0, end - offset),
        "t": ts[offset:end],
        "states": {s: out["states"][s][offset:end] for s in chosen},
        "unknown_states": unknown,
    }

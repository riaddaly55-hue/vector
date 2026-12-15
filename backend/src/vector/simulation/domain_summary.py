"""Bounded, human-readable views of structural and thermal simulation records (no fields or
per-node tables: those stay in the stored record and are served in windows by the API)."""

from __future__ import annotations

import json
from typing import Any

from vector.simulation import DOMAIN_OPERATIONS, STRUCTURAL, THERMAL

REALITY = (
    "A simulation cannot independently establish that its model (geometry, material values, "
    "loads or boundary conditions) represents the real object."
)


def is_domain(record: dict[str, Any]) -> bool:
    return record.get("operation") in DOMAIN_OPERATIONS


def domain(record: dict[str, Any]) -> str:
    return {STRUCTURAL: "structural", THERMAL: "thermal"}.get(str(record.get("operation")), "?")


def overview(record: dict[str, Any]) -> dict[str, Any]:
    spec = record.get("parameters") or {}
    out = record.get("output") or {}
    v = record.get("verification") or {}
    base: dict[str, Any] = {
        "simulation_id": record.get("id"),
        "domain": domain(record),
        "operation": record.get("operation"),
        "name": spec.get("name"),
        "status": record.get("status"),
        "verification_status": v.get("status", "not_verified"),
        "verification_summary": v.get("summary", ""),
        "schema_version": spec.get("schema_version"),
        "method": record.get("method"),
        "precision": record.get("precision"),
        "units": out.get("units"),
        "analytic": out.get("analytic"),
        "warnings": record.get("warnings", []),
        "errors": record.get("errors", []),
        "request_digest": (record.get("reproducibility") or {}).get("request_digest"),
        "origin": record.get("origin", {}),
        "created_at": record.get("created_at"),
    }
    if record.get("operation") == STRUCTURAL:
        base |= {
            "model": {
                "nodes": len(spec.get("nodes") or []),
                "elements": len(spec.get("elements") or []),
                "supports": len(spec.get("supports") or []),
                "point_loads": len(spec.get("point_loads") or []),
                "distributed_loads": len(spec.get("distributed_loads") or []),
            },
            "max": out.get("max"),
            "reactions": out.get("reactions"),
            "equilibrium": out.get("equilibrium"),
        }
    else:
        base |= {
            "model": {
                "dimension": spec.get("dimension"),
                "analysis": spec.get("analysis"),
                "nx": spec.get("nx"),
                "ny": spec.get("ny"),
                "scheme": spec.get("scheme") if spec.get("analysis") == "transient" else None,
                "time": out.get("time"),
            },
            "summary": out.get("summary"),
            "heat_flows": out.get("heat_flows"),
            "energy_balance": out.get("energy_balance"),
            "refinement": out.get("refinement"),
            "probes": out.get("probes"),
        }
    return base


def _c(value: Any, limit: int = 600) -> str:
    s = json.dumps(value, ensure_ascii=False, separators=(", ", ": "), default=str)
    return s if len(s) <= limit else s[: limit - 1] + "…"


def text(record: dict[str, Any], limit: int = 3000) -> str:
    o = overview(record)
    lines = [
        f"{o['domain']} simulation {o['simulation_id']} ({o['name']}): {o['status']}",
        f"model: {_c(o['model'], 300)}; method: {o['method']}",
        f"verification: {str(o['verification_status']).replace('_', ' ')} - "
        f"{o['verification_summary']}",
    ]
    if o["status"] == "completed":
        if o["domain"] == "structural":
            lines.append(f"maxima: {_c(o['max'])}")
            lines.append(f"reactions: {_c(o['reactions'])}")
        else:
            lines.append(f"temperature: {_c(o['summary'])}")
            lines.append(f"heat flows: {_c(o['heat_flows'])}")
            if o.get("probes"):
                lines.append(f"probes: {_c(o['probes'])}")
        if o["analytic"]:
            lines.append(f"analytic comparison: {_c(o['analytic'])}")
        lines.append(f"units: {_c(o['units'], 300)}")
    if o["warnings"]:
        lines.append("warnings: " + "; ".join(map(str, o["warnings"])))
    if o["errors"]:
        lines.append("errors: " + "; ".join(str(e.get("message")) for e in o["errors"]))
    lines.append(REALITY)
    return "\n".join(lines)[:limit]

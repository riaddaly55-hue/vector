"""Concept lifecycle: states, allowed transitions and their preconditions.

Every transition is recorded with actor, reason and evidence by the service. Nothing promotes
a concept to ``demonstrated_in_scope`` automatically: only the user can, and only with
measurement evidence that has a stated scope. ``rejected`` is also user-only. A major change
to the specification returns the concept to ``structured`` (its earlier results are kept in
the version history but no longer describe the current specification).
"""

from __future__ import annotations

from typing import Any

STATES = (
    "submitted",
    "structured",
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
)
LABELS = {
    "submitted": "Submitted",
    "structured": "Structured",
    "under_investigation": "Under investigation",
    "scientific_assessment_complete": "Scientific assessment complete",
    "architectures_proposed": "Architectures proposed",
    "computationally_evaluated": "Computationally evaluated",
    "engineering_assessment_complete": "Engineering assessment complete",
    "prototype_plan_proposed": "Prototype plan proposed",
    "experimental_validation_pending": "Experimental validation pending",
    "demonstrated_in_scope": "Demonstrated within a defined scope",
    "rejected": "Rejected",
    "inconclusive": "Inconclusive",
}
_ORDER = {s: i for i, s in enumerate(STATES[:10])}
USER_ONLY = {"demonstrated_in_scope", "rejected"}
TERMINAL_EXITS = {"rejected": {"structured"}, "inconclusive": {"structured", "under_investigation"}}


def allowed(current: str, target: str) -> bool:
    if current == target:
        return False
    if current in TERMINAL_EXITS:
        return target in TERMINAL_EXITS[current] or target == "rejected"
    if current == "demonstrated_in_scope":
        return target in ("structured", "rejected")
    if target in ("rejected", "inconclusive", "structured"):
        return True
    if target == "demonstrated_in_scope":
        return current == "experimental_validation_pending"
    # forward moves; skipping optional stages (e.g. no engineering problem) is allowed
    return _ORDER.get(target, -1) > _ORDER.get(current, 99)


def check(
    current: str,
    target: str,
    *,
    by_user: bool,
    spec: dict[str, Any],
    evidence: list[str] | None = None,
    scope: str = "",
) -> str | None:
    """None when the transition may happen, else the reason it may not."""
    if target not in STATES:
        return f"unknown state {target}"
    if not allowed(current, target):
        return f"{current} -> {target} is not an allowed transition"
    if target in USER_ONLY and not by_user:
        return f"only the user can move a concept to {target}"
    if target == "demonstrated_in_scope":
        ev = {e["id"]: e for e in spec.get("evidence", [])}
        meas = [ev[i] for i in (evidence or []) if i in ev and ev[i]["kind"] == "measurement"]
        if not meas:
            return (
                "demonstration needs measurement evidence (ids of 'measurement' "
                "evidence); computation and simulation do not demonstrate a device"
            )
        if not scope.strip():
            return "demonstration needs the scope within which it holds"
        if not all(m.get("scope") for m in meas):
            return "each measurement cited for a demonstration needs a stated scope"
    return None

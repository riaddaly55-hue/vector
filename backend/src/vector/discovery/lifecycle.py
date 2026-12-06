"""The hypothesis lifecycle: states, allowed transitions and the evidence each one needs.

A move to a stronger status is refused unless the recorded evidence and its verification
satisfy the stated checks; every attempt that succeeds is appended to the history with the
checks, the evidence ids, the actor and the reason. ``confirmed_in_scope`` can only be set by
the user, only from ``supported``, only with a scope and limitations, and only with
non-computational evidence (a source or a measurement): computational agreement alone does not
establish real-world truth.
"""

from __future__ import annotations

from typing import Any

from vector.discovery.evidence import VERIFIED

STATES = (
    "proposed",
    "under_investigation",
    "supported",
    "contradicted",
    "inconclusive",
    "rejected",
    "confirmed_in_scope",
    "superseded",  # Day 18: replaced by a refined version; kept with its evidence and history
)
ALLOWED: dict[str, tuple[str, ...]] = {
    "proposed": ("under_investigation", "inconclusive", "rejected", "superseded"),
    "under_investigation": ("supported", "contradicted", "inconclusive", "rejected", "superseded"),
    "supported": (
        "confirmed_in_scope",
        "contradicted",
        "inconclusive",
        "under_investigation",
        "rejected",
        "superseded",
    ),
    "contradicted": ("under_investigation", "supported", "inconclusive", "rejected", "superseded"),
    "inconclusive": ("under_investigation", "supported", "contradicted", "rejected", "superseded"),
    "rejected": ("under_investigation", "superseded"),
    "confirmed_in_scope": ("under_investigation", "contradicted", "superseded"),
    "superseded": (),  # terminal: the refined version carries the work forward
}
USER_ONLY = {"rejected", "confirmed_in_scope"}


class TransitionRefused(Exception):
    def __init__(self, code: str, message: str, checks: list[dict[str, Any]]) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.checks = checks


def _good(e: dict[str, Any], outcome: str) -> bool:
    """Evidence that counts: a completed, independently verified computation, or a recorded
    source/measurement (non-computational) entry."""
    if e["outcome"] != outcome:
        return False
    if e.get("computational"):
        return e.get("tool_status") == "completed" and e.get("verification_status") in VERIFIED
    return e.get("source") in ("source", "measurement")


def transition(
    hypothesis: dict[str, Any],
    target: str,
    *,
    actor: str,
    evidence: list[dict[str, Any]],
    has_plan: bool,
    reason: str = "",
    scope: str = "",
    limitations: list[str] | None = None,
    at: str,
) -> dict[str, Any]:
    current = hypothesis["status"]
    limitations = [x for x in (limitations or []) if x.strip()]
    checks: list[dict[str, Any]] = []

    def check(name: str, passed: bool, detail: str) -> None:
        checks.append({"check": name, "passed": passed, "detail": detail})

    if target not in STATES:
        raise TransitionRefused("invalid_status", f"unknown status {target!r}", checks)
    check("allowed_transition", target in ALLOWED[current], f"{current} → {target}")
    is_user = actor.startswith("user:")
    if target in USER_ONLY or current in ("rejected", "confirmed_in_scope"):
        check(
            "user_decision",
            is_user,
            "only the user may make this change" if not is_user else f"by {actor}",
        )
    sup = [e for e in evidence if _good(e, "supports")]
    con = [e for e in evidence if _good(e, "contradicts")]
    used: list[str] = []
    if target == "under_investigation" and current == "proposed":
        check(
            "plan_exists",
            has_plan,
            "an investigation plan is recorded" if has_plan else "plan the investigation first",
        )
    if target == "supported":
        check(
            "supporting_evidence",
            bool(sup),
            f"{len(sup)} verified supporting record(s)"
            if sup
            else "no verified computation or recorded source/measurement supports it",
        )
        check(
            "no_contradicting_evidence",
            not con,
            "nothing verified contradicts it"
            if not con
            else f"{len(con)} verified record(s) contradict it: use 'inconclusive'",
        )
        used = [e["id"] for e in sup]
    if target == "contradicted":
        check(
            "contradicting_evidence",
            bool(con),
            f"{len(con)} verified contradicting record(s)"
            if con
            else "no verified record contradicts it",
        )
        used = [e["id"] for e in con]
    if target == "inconclusive":
        considered = [e for e in evidence if e["outcome"] != "failed"]
        check(
            "evidence_considered",
            bool(considered),
            f"{len(considered)} evidence record(s) considered"
            if considered
            else "inconclusive needs at least one investigated result",
        )
        used = [e["id"] for e in considered]
    if target == "superseded":
        check(
            "reason_given",
            bool(reason.strip()),
            "the refinement reason is recorded" if reason.strip() else "superseding needs a reason",
        )
    if target == "rejected":
        check(
            "reason_given",
            bool(reason.strip()),
            "a reason is recorded" if reason.strip() else "rejecting needs a reason",
        )
    if target == "confirmed_in_scope":
        check("from_supported", current == "supported", f"current status {current}")
        check(
            "scope_stated",
            bool(scope.strip()),
            "scope recorded" if scope.strip() else "confirmation needs a scope",
        )
        check(
            "limitations_stated",
            bool(limitations),
            f"{len(limitations)} limitation(s)"
            if limitations
            else "confirmation needs at least one stated limitation",
        )
        real = [e for e in sup if not e.get("computational")]
        check(
            "non_computational_evidence",
            bool(real),
            f"{len(real)} source/measurement record(s)"
            if real
            else "computational agreement alone does not establish real-world truth: record a "
            "source or measurement first",
        )
        check(
            "no_contradicting_evidence",
            not con,
            "nothing verified contradicts it"
            if not con
            else f"{len(con)} verified record(s) contradict it",
        )
        used = [e["id"] for e in sup]
    failed = [c for c in checks if not c["passed"]]
    if failed:
        code = {
            "allowed_transition": "transition_not_allowed",
            "user_decision": "user_decision_required",
            "non_computational_evidence": "computational_only",
        }.get(failed[0]["check"], "verification_failed")
        raise TransitionRefused(code, failed[0]["detail"], checks)
    return {
        "hypothesis": hypothesis["id"],
        "from": current,
        "to": target,
        "actor": actor,
        "at": at,
        "reason": reason[:2000],
        "evidence": used[:50],
        "checks": checks,
        **(
            {"scope": scope[:2000], "limitations": limitations[:20]}
            if target == "confirmed_in_scope"
            else {}
        ),
    }

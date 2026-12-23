"""Guardian: the single policy enforcement point for every side-effecting operation.

Usage by tools/agents (later phases)::

    result = guardian.execute(actor, request, lambda: do_the_thing(), approval_id=maybe)

``execute`` runs the callable only after an ALLOW decision or a matching, approved,
unexpired, unused approval. Every decision is audited and published as an event.
"""

from __future__ import annotations

import re
import threading
import time
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any, TypeVar

from vector.guardian.approvals import ApprovalStore
from vector.guardian.audit import AuditLog
from vector.guardian.errors import ApprovalRequired, AutonomyChangeDenied, PermissionDenied
from vector.guardian.models import (
    ActionRequest,
    Actor,
    ActorKind,
    Autonomy,
    Decision,
    Risk,
    Verdict,
)
from vector.guardian.policy import DEFAULT_AUTONOMY, PolicyResult, evaluate
from vector.kernel.events import EventBus

_TOOL_ID = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)+$")
# the tool service's request id: tool:<id>@<version>
_REQUEST_TOOL = re.compile(r"tool:([a-z][a-z0-9_]*(?:\.[a-z0-9_]+)+)@[^@\s]+")

T = TypeVar("T")


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    DENIED = "denied"
    EXPIRED = "expired"
    USED = "used"


@dataclass
class Approval:
    id: str
    actor: Actor
    request: ActionRequest
    fingerprint: str
    reason: str
    created_at: float
    expires_at: float
    status: ApprovalStatus = ApprovalStatus.PENDING
    decided_by: str | None = None
    decided_at: float | None = None  # when the owner approved or denied (None otherwise)
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "actor": str(self.actor),
            "tool": self.request.tool,
            "summary": self.request.summary,
            "capabilities": [c.model_dump() for c in self.request.capabilities],
            "risk": self.request.risk.name,
            "tainted": self.request.tainted,
            "reason": self.reason,
            "status": self.status.value,
            "created_at": self.created_at,
            "expires_at": self.expires_at,
            "decided_by": self.decided_by,
            "decided_at": self.decided_at,
        }


class Guardian:
    def __init__(
        self,
        audit: AuditLog,
        bus: EventBus,
        workspace_roots: Sequence[Path],
        approval_ttl_seconds: int = 900,
        clock: Callable[[], float] = time.time,
        approvals: ApprovalStore | None = None,
    ) -> None:
        self.audit = audit
        self._bus = bus
        self._roots = tuple(Path(r).resolve() for r in workspace_roots)
        self._ttl = approval_ttl_seconds
        self._clock = clock
        self._lock = threading.RLock()
        self._approvals: dict[str, Approval] = {}
        self._autonomy: dict[str, Autonomy] = {}
        # owner standing grants: (actor, tool) -> highest risk allowed without asking
        self._grants: dict[tuple[str, str], tuple[Risk, tuple[str, ...]]] = {}
        # Durable: approvals survive restarts (same SQLite file as the audit log by default).
        # Reloading restores exactly the stored state: a pending approval stays pending until
        # the owner decides it or it passes its original deadline; nothing is approved here.
        self._store = approvals or ApprovalStore(audit.path)
        reloaded: list[Approval] = []
        for row in self._store.load((ApprovalStatus.PENDING.value, ApprovalStatus.APPROVED.value)):
            approval = _from_row(row)
            if approval.status is ApprovalStatus.EXPIRED:
                # Its stored request no longer matches its fingerprint: retire it for good.
                self._mark_expired(approval, "fingerprint_mismatch", previous=row["status"])
                continue
            self._approvals[approval.id] = approval
            reloaded.append(approval)
        if reloaded:
            self.audit.append(
                "system:guardian",
                "approvals.reload",
                "ok",
                {
                    "pending": [a.id for a in reloaded if a.status is ApprovalStatus.PENDING],
                    "approved": [a.id for a in reloaded if a.status is ApprovalStatus.APPROVED],
                },
            )
        self._expire()

    def _persist(self, approval: Approval) -> None:
        self._store.save(_to_row(approval))

    # ---- autonomy ------------------------------------------------------
    def autonomy_of(self, actor: Actor) -> Autonomy:
        return self._autonomy.get(str(actor), DEFAULT_AUTONOMY[actor.kind])

    def set_autonomy(self, target: Actor, level: Autonomy, *, by: Actor) -> None:
        """Only the user may change autonomy; nobody may change their own (except the user)."""
        if by.kind is not ActorKind.USER:
            self.audit.append(str(by), "autonomy.change", "denied", {"target": str(target)})
            raise AutonomyChangeDenied("only the user can change autonomy levels")
        if target.kind is ActorKind.EVOLUTION and level > Autonomy.L0:
            raise AutonomyChangeDenied("the evolution engine is fixed at L0")
        with self._lock:
            self._autonomy[str(target)] = level
        self.audit.append(
            str(by), "autonomy.change", "ok", {"target": str(target), "level": level.name}
        )
        self._bus.emit(
            "guardian.autonomy", {"target": str(target), "level": level.name}, "guardian"
        )

    # ---- standing grants ------------------------------------------------
    def grant_tool(
        self,
        target: Actor,
        tool: str,
        max_risk: Risk,
        *,
        by: Actor,
        reason: str,
        scopes: tuple[str, ...] = (),
    ) -> None:
        """An owner decision that ``target`` may run ``tool`` without asking each time, up to
        ``max_risk`` (at most R2). It replaces only the autonomy ceiling: tainted inputs, code
        execution, user-only capabilities and R4 still follow their own rules, and every use
        is audited under rule ``standing_grant``.

        ``tool`` is the bare tool id; it matches the tool service's request id
        ``tool:<id>@<version>`` exactly (never a prefix of another id). With ``scopes``, every
        scoped capability of the request must be one of them (e.g. the one host allowed)."""
        if by.kind is not ActorKind.USER:
            self.audit.append(
                str(by), "grant.tool", "denied", {"target": str(target), "tool": tool}
            )
            raise AutonomyChangeDenied("only the user can grant standing tool permissions")
        if target.kind is not ActorKind.AGENT or max_risk > Risk.R2 or not _TOOL_ID.match(tool):
            self.audit.append(
                str(by),
                "grant.tool",
                "denied",
                {"target": str(target), "tool": tool, "max_risk": max_risk.name},
            )
            raise AutonomyChangeDenied("standing grants are for agents, one tool id, at most R2")
        with self._lock:
            self._grants[(str(target), tool)] = (max_risk, tuple(scopes))
        self.audit.append(
            str(by),
            "grant.tool",
            "ok",
            {
                "target": str(target),
                "tool": tool,
                "max_risk": max_risk.name,
                "scopes": list(scopes),
                "reason": reason,
            },
        )

    def standing_grants(self) -> list[dict[str, Any]]:
        with self._lock:
            items = sorted(self._grants.items())
        return [
            {"actor": a, "tool": t, "max_risk": r.name, "scopes": list(sc)}
            for (a, t), (r, sc) in items
        ]

    def _granted(self, actor: Actor, request: ActionRequest) -> Risk | None:
        m = _REQUEST_TOOL.fullmatch(request.tool)
        tool = m.group(1) if m else request.tool
        with self._lock:
            grant = self._grants.get((str(actor), tool))
        if grant is None:
            return None
        risk, scopes = grant
        if scopes and any(c.scope not in scopes for c in request.capabilities if c.scope):
            return None
        return risk

    # ---- decisions -----------------------------------------------------
    def authorize(self, actor: Actor, request: ActionRequest) -> Decision:
        result = evaluate(request, actor, self.autonomy_of(actor), self._roots)
        granted = self._granted(actor, request)
        if (
            granted is not None
            and result.verdict is Verdict.ASK
            and result.rule == "exceeds_autonomy"
            and result.effective_risk <= granted
        ):
            result = PolicyResult(
                Verdict.ALLOW,
                f"{result.effective_risk.name} under the owner's standing grant for {request.tool}",
                "standing_grant",
                result.effective_risk,
            )
        approval_id = None
        if result.verdict is Verdict.ASK:
            approval_id = self._create_approval(actor, request, result.reason).id
        decision = Decision(
            verdict=result.verdict,
            reason=result.reason,
            rule=result.rule,
            effective_risk=result.effective_risk,
            approval_id=approval_id,
        )
        self.audit.append(
            str(actor),
            f"authorize:{request.tool}",
            decision.verdict.value,
            {
                "rule": decision.rule,
                "reason": decision.reason,
                "risk": decision.effective_risk.name,
                "capabilities": [c.model_dump() for c in request.capabilities],
                "summary": request.summary,
                "tainted": request.tainted,
                "approval_id": approval_id,
            },
        )
        self._bus.emit(
            "guardian.decision",
            {
                "actor": str(actor),
                "tool": request.tool,
                "verdict": decision.verdict.value,
                "risk": decision.effective_risk.name,
                "rule": decision.rule,
                "approval_id": approval_id,
            },
            "guardian",
        )
        return decision

    def execute(
        self,
        actor: Actor,
        request: ActionRequest,
        operation: Callable[[], T],
        *,
        approval_id: str | None = None,
    ) -> T:
        self.permit(actor, request, approval_id=approval_id)
        try:
            result = operation()
        except Exception as exc:
            self.audit.append(str(actor), f"execute:{request.tool}", "error", {"error": repr(exc)})
            raise
        self.audit.append(str(actor), f"execute:{request.tool}", "ok", {})
        return result

    def permit(
        self, actor: Actor, request: ActionRequest, *, approval_id: str | None = None
    ) -> None:
        """Gate for callers that run the operation themselves (e.g. async tools): returns only
        after an ALLOW decision or after consuming a matching, approved, single-use approval.
        Raises ``PermissionDenied`` or ``ApprovalRequired`` otherwise. Every outcome is audited.
        The caller must audit the execution outcome (``execute:<tool>``)."""
        if approval_id is not None:
            self._consume(approval_id, actor, request)
            return
        decision = self.authorize(actor, request)
        if decision.verdict is Verdict.DENY:
            raise PermissionDenied(decision.reason, decision)
        if decision.verdict is Verdict.ASK:
            raise ApprovalRequired(decision.reason, decision)

    # ---- approvals -----------------------------------------------------
    def _create_approval(self, actor: Actor, request: ActionRequest, reason: str) -> Approval:
        now = self._clock()
        approval = Approval(
            id=uuid.uuid4().hex,
            actor=actor,
            request=request,
            fingerprint=request.fingerprint(),
            reason=reason,
            created_at=now,
            expires_at=now + self._ttl,
        )
        with self._lock:
            self._persist(approval)
            self._approvals[approval.id] = approval
        self._bus.emit("guardian.approval.requested", approval.to_dict(), "guardian")
        return approval

    def _mark_expired(self, approval: Approval, why: str, previous: str | None = None) -> None:
        previous = previous or approval.status.value
        approval.status = ApprovalStatus.EXPIRED
        approval.meta = {**approval.meta, "expired_reason": why}
        self._persist(approval)
        self.audit.append(
            "system:guardian",
            "approval.expire",
            "expired",
            {
                "approval_id": approval.id,
                "tool": approval.request.tool,
                "previous": previous,
                "reason": why,
            },
        )

    def _expire(self) -> None:
        now = self._clock()
        with self._lock:
            for a in self._approvals.values():
                if (
                    a.status in (ApprovalStatus.PENDING, ApprovalStatus.APPROVED)
                    and now > a.expires_at
                ):
                    self._mark_expired(a, "deadline_passed")

    def pending(self) -> list[Approval]:
        self._expire()
        with self._lock:
            return [a for a in self._approvals.values() if a.status is ApprovalStatus.PENDING]

    def open_items(self) -> list[Approval]:
        """Pending approvals plus approved ones not yet used (approved, waiting to run)."""
        self._expire()
        with self._lock:
            return [
                a
                for a in self._approvals.values()
                if a.status in (ApprovalStatus.PENDING, ApprovalStatus.APPROVED)
            ]

    def get_approval(self, approval_id: str) -> Approval | None:
        self._expire()
        with self._lock:
            found = self._approvals.get(approval_id)
        if found is None:
            row = self._store.get(approval_id)  # decided, used or expired before a restart
            found = _from_row(row) if row else None
        return found

    def withdraw(self, approval_id: str, why: str) -> None:
        """Take back a pending question that nobody needs answered. It can only end a request."""
        approval = self.get_approval(approval_id)
        if approval is None:
            return
        with self._lock:
            if approval.status is ApprovalStatus.PENDING:
                self._mark_expired(approval, why)

    def resolve(self, approval_id: str, approve: bool, *, by: Actor) -> Approval:
        if by.kind is not ActorKind.USER:
            self.audit.append(str(by), "approval.resolve", "denied", {"approval_id": approval_id})
            raise PermissionDenied("only the user can resolve approvals")
        self._expire()
        with self._lock:
            approval = self._approvals.get(approval_id)
            if approval is None:
                raise KeyError(approval_id)
            if approval.status is not ApprovalStatus.PENDING:
                raise PermissionDenied(f"approval is {approval.status.value}, not pending")
            approval.status = ApprovalStatus.APPROVED if approve else ApprovalStatus.DENIED
            approval.decided_by = str(by)
            approval.decided_at = self._clock()
            self._persist(approval)
        self.audit.append(
            str(by),
            "approval.resolve",
            approval.status.value,
            {"approval_id": approval_id, "tool": approval.request.tool},
        )
        self._bus.emit("guardian.approval.resolved", approval.to_dict(), "guardian")
        return approval

    def _consume(self, approval_id: str, actor: Actor, request: ActionRequest) -> None:
        self._expire()
        with self._lock:
            approval = self._approvals.get(approval_id)
            problem = None
            if approval is None:
                problem = "unknown approval"
            elif approval.status is not ApprovalStatus.APPROVED:
                problem = f"approval is {approval.status.value}"
            elif approval.actor != actor:
                problem = "approval belongs to a different actor"
            elif approval.fingerprint != request.fingerprint():
                problem = "request differs from the approved request"
            if problem is None and approval is not None:
                approval.status = ApprovalStatus.USED  # single use
                self._persist(approval)
        if problem is not None:
            self.audit.append(
                str(actor),
                f"approval.consume:{request.tool}",
                "denied",
                {"approval_id": approval_id, "problem": problem},
            )
            raise PermissionDenied(problem)
        self.audit.append(
            str(actor), f"approval.consume:{request.tool}", "ok", {"approval_id": approval_id}
        )


def _to_row(a: Approval) -> dict[str, Any]:
    return {
        "id": a.id,
        "actor": str(a.actor),
        "request": a.request.model_dump(mode="json"),
        "fingerprint": a.fingerprint,
        "reason": a.reason,
        "created_at": a.created_at,
        "expires_at": a.expires_at,
        "status": a.status.value,
        "decided_by": a.decided_by,
        # Stored in the JSON ``meta`` column so existing approval tables need no schema change.
        "meta": {**a.meta, "decided_at": a.decided_at} if a.decided_at is not None else a.meta,
    }


def _from_row(row: dict[str, Any]) -> Approval:
    kind, _, ident = str(row["actor"]).partition(":")
    request = ActionRequest.model_validate(row["request"])
    meta = dict(row["meta"] or {})
    approval = Approval(
        id=row["id"],
        actor=Actor(ActorKind(kind), ident),
        request=request,
        fingerprint=row["fingerprint"],
        reason=row["reason"],
        created_at=float(row["created_at"]),
        expires_at=float(row["expires_at"]),
        status=ApprovalStatus(row["status"]),
        decided_by=row["decided_by"],
        decided_at=_float_or_none(meta.pop("decided_at", None)),
        meta=meta,
    )
    if approval.fingerprint != request.fingerprint():
        # A stored request that no longer matches its fingerprint cannot authorise anything.
        approval.status = ApprovalStatus.EXPIRED
    return approval


def _float_or_none(value: Any) -> float | None:
    return float(value) if isinstance(value, int | float) else None

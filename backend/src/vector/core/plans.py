"""Plan review service: storage, versioning, user edits, approval, rejection and revision.

Rules enforced here (and tested):

- Every change creates a new immutable version with its own SHA-256 digest of the plan's
  material content. Versions, task rows, dependency edges, validation, approvals and an event
  history are stored; nothing is overwritten.
- An approval names an exact version and digest, is accepted only from a user actor, only for
  the current version and only when the plan is ``reviewable`` (valid, no open information
  request). Any later version invalidates it (``invalidated_by_version``).
- Edits are applied as a batch to the current version; the result is re-derived
  (``finalise``) and validated. A batch that produces an invalid plan is rejected with the
  validation issues and no version is created.
- Approval is a review decision, not an authorisation: nothing here executes a task or
  grants a permission. Guardian still decides every action an executor (later) proposes.
"""

from __future__ import annotations

import builtins
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from vector.persistence.models import (
    PlanApprovalRecord,
    PlanEdgeRow,
    PlanEventRow,
    PlanRecord,
    PlanTaskRow,
    PlanVersionRecord,
)
from vector.persistence.ports import Store, UnitOfWork
from vector.planning import (
    Plan,
    PlanningEngine,
    TaskNode,
    Validation,
    finalise,
    status_of,
    validate,
)
from vector.planning.graph import topological_order
from vector.planning.schemas import (
    AddTask,
    AnswerInformation,
    Edit,
    EditTask,
    Issue,
    RemoveTask,
    Reorder,
    SetDependencies,
    Statement,
)
from vector.reasoning.schemas import ReasoningResult

USER_PREFIX = "user:"


class PlanError(Exception):
    """A refused plan operation. ``code`` is stable; ``issues`` explain validation failures."""

    def __init__(
        self, code: str, message: str, *, status: int = 409, issues: Sequence[Issue] = ()
    ) -> None:
        super().__init__(message)
        self.code = code
        self.status = status
        self.issues = list(issues)

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": str(self),
            "issues": [i.model_dump(mode="json") for i in self.issues],
        }


@dataclass
class PlanView:
    record: PlanRecord
    version: PlanVersionRecord
    tasks: list[PlanTaskRow]
    edges: list[PlanEdgeRow]
    approvals: list[PlanApprovalRecord]
    events: list[PlanEventRow] = field(default_factory=list)

    @property
    def plan(self) -> Plan:
        return Plan.model_validate(self.version.content)

    def active_approval(self) -> PlanApprovalRecord | None:
        return next(
            (
                a
                for a in reversed(self.approvals)
                if a.decision == "approved"
                and a.invalidated_at is None
                and a.version == self.record.current_version
            ),
            None,
        )


class PlanService:
    def __init__(
        self,
        store: Store,
        engine: PlanningEngine,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.store = store
        self.engine = engine
        self._clock = clock or (lambda: datetime.now(UTC))

    # ---- reads ---------------------------------------------------------------------------

    def get(self, plan_id: str, *, version: int | None = None) -> PlanView | None:
        with self.store.read() as uow:
            record = uow.plans.get(plan_id)
            if record is None:
                return None
            v = uow.plans.version(plan_id, version or record.current_version)
            if v is None:
                return None
            return PlanView(
                record=record,
                version=v,
                tasks=list(uow.plans.tasks(plan_id, v.version)),
                edges=list(uow.plans.edges(plan_id, v.version)),
                approvals=list(uow.plans.approvals(plan_id)),
                events=list(uow.plans.events(plan_id)),
            )

    def list(
        self,
        *,
        conversation_id: str | None = None,
        project_id: str | None = None,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[PlanRecord]:
        with self.store.read() as uow:
            return list(
                uow.plans.list(
                    conversation_id=conversation_id,
                    project_id=project_id,
                    status=status,
                    limit=limit,
                    offset=offset,
                )
            )

    def versions(self, plan_id: str) -> builtins.list[PlanVersionRecord]:
        with self.store.read() as uow:
            return list(uow.plans.versions(plan_id))

    def by_task(self, task_id: str) -> PlanRecord | None:
        with self.store.read() as uow:
            return uow.plans.by_task(task_id)

    # ---- create --------------------------------------------------------------------------

    def create(
        self,
        plan: Plan,
        validation: Validation,
        *,
        actor: str,
        origin: str,
        conversation_id: str | None = None,
        project_id: str | None = None,
        task_id: str | None = None,
        reasoning_id: str | None = None,
    ) -> PlanView:
        now = self._clock()
        plan_id = str(uuid.uuid4())
        status = status_of(plan, validation)
        record = PlanRecord(
            id=plan_id,
            project_id=project_id,
            conversation_id=conversation_id,
            task_id=task_id,
            reasoning_id=reasoning_id,
            status=status,
            current_version=1,
            objective=plan.original_objective,
            strategy=str(plan.strategy.get("id", "")),
            created_at=now,
            updated_at=now,
        )
        with self.store.transaction() as uow:
            uow.plans.insert(record)
            self._write_version(uow, record, plan, validation, status, origin, actor, [], now)
            self._event(uow, plan_id, "created", 1, actor, {"status": status, "origin": origin})
        view = self.get(plan_id)
        assert view is not None
        return view

    # ---- edits ---------------------------------------------------------------------------

    def edit(
        self,
        plan_id: str,
        edits: Sequence[Edit],
        *,
        base_version: int,
        actor: str,
        summary: str = "",
    ) -> PlanView:
        if not edits:
            raise PlanError("no_edits", "no edits were given", status=422)
        view = self._current(plan_id, base_version)
        plan = view.plan
        for e in edits:
            plan = apply(plan, e)
        return self._new_version(
            view,
            plan,
            actor=actor,
            origin="user_edit",
            summary=summary or ", ".join(e.op for e in edits),
            edits=[e.model_dump(mode="json") for e in edits],
        )

    def revise(
        self,
        plan_id: str,
        *,
        base_version: int,
        actor: str,
        reasoning: ReasoningResult | None,
        strategy: str | None = None,
        note: str = "",
    ) -> PlanView:
        """A revised plan from the rules template (optionally with another strategy), keeping
        the user's answers to information requests. No model is called here."""
        view = self._current(plan_id, base_version)
        if reasoning is None:
            raise PlanError(
                "reasoning_missing",
                "the reasoning result for this plan is not available; a revision cannot be "
                "drafted without it",
            )
        old = view.plan
        try:
            drafted = self.engine.draft(
                reasoning,
                roles=self.engine.roles(_privacy(old)),
                reasoning_id=view.record.reasoning_id,
                strategy=strategy,
            )
        except ValueError as exc:
            raise PlanError("invalid_strategy", str(exc), status=422) from exc
        answers = {q.question: q.answer for q in old.information_requests if q.answer}
        plan = drafted.plan.model_copy(
            update={
                "information_requests": [
                    q.model_copy(update={"answer": answers.get(q.question)})
                    for q in drafted.plan.information_requests
                ],
                "known": [*drafted.plan.known, *[k for k in old.known if k.basis == "user_answer"]],
                "generated_by": {**drafted.plan.generated_by, "privacy": _privacy(old)},
            }
        )
        return self._new_version(
            view,
            plan,
            actor=actor,
            origin="revision",
            summary=note or f"revised with strategy {drafted.strategy.id}",
            edits=[{"op": "revise", "strategy": drafted.strategy.id, "note": note}],
        )

    # ---- review decisions ----------------------------------------------------------------

    def approve(
        self, plan_id: str, *, version: int, digest: str, actor: str, note: str = ""
    ) -> PlanView:
        _user_only(actor)
        view = self._current(plan_id, version)
        if digest != view.version.digest:
            raise PlanError(
                "digest_mismatch",
                "the digest does not match this version; reload the plan and review it again",
            )
        status = view.record.status
        if status == "approved":
            raise PlanError("already_approved", f"version {version} is already approved")
        if status == "invalid":
            raise PlanError(
                "plan_invalid",
                "an invalid plan cannot be approved",
                issues=[
                    Issue.model_validate(i)
                    for i in view.version.validation.get("issues", [])
                    if i.get("severity") == "error"
                ],
            )
        if status == "needs_information":
            open_q = [q.id for q in view.plan.information_requests if q.answer is None]
            raise PlanError(
                "information_required",
                f"answer the open information requests first: {', '.join(open_q)}",
            )
        if status not in ("reviewable",):
            raise PlanError(
                "not_reviewable", f"a {status} plan cannot be approved; edit or revise it first"
            )
        return self._decide(view, "approved", "approved", actor, note)

    def reject(self, plan_id: str, *, version: int, actor: str, note: str = "") -> PlanView:
        _user_only(actor)
        view = self._current(plan_id, version)
        if view.record.status == "rejected":
            raise PlanError("already_rejected", f"version {version} is already rejected")
        return self._decide(view, "rejected", "rejected", actor, note)

    def request_revision(
        self, plan_id: str, *, version: int, actor: str, note: str = ""
    ) -> PlanView:
        _user_only(actor)
        view = self._current(plan_id, version)
        return self._decide(view, "revision_requested", "revision_requested", actor, note)

    # ---- internals -----------------------------------------------------------------------

    def _current(self, plan_id: str, base_version: int) -> PlanView:
        view = self.get(plan_id)
        if view is None:
            raise PlanError("plan_not_found", f"plan {plan_id} does not exist", status=404)
        if base_version != view.record.current_version:
            raise PlanError(
                "stale_version",
                f"version {base_version} is not current (current: "
                f"{view.record.current_version}); reload the plan",
            )
        return view

    def _decide(
        self, view: PlanView, decision: str, status: str, actor: str, note: str
    ) -> PlanView:
        now = self._clock()
        rec = view.record
        with self.store.transaction() as uow:
            # an approved version that is then rejected or sent back loses its approval
            for a in uow.plans.approvals(rec.id):
                if a.decision == "approved" and a.invalidated_at is None and decision != "approved":
                    uow.plans.update_approval(
                        a.model_copy(
                            update={"invalidated_at": now, "invalidated_by_version": a.version}
                        )
                    )
            uow.plans.add_approval(
                PlanApprovalRecord(
                    id=str(uuid.uuid4()),
                    plan_id=rec.id,
                    version=view.version.version,
                    digest=view.version.digest,
                    decision=decision,
                    actor=actor,
                    note=note[:2000],
                    created_at=now,
                )
            )
            updated = rec.model_copy(
                update={"status": status, "revision": rec.revision + 1, "updated_at": now}
            )
            if not uow.plans.update(updated, expected_revision=rec.revision):
                raise PlanError("concurrent_change", "the plan changed meanwhile; reload it")
            self._event(
                uow,
                rec.id,
                decision,
                view.version.version,
                actor,
                {"digest": view.version.digest, "note": note[:2000]},
            )
        out = self.get(rec.id)
        assert out is not None
        return out

    def _new_version(
        self,
        view: PlanView,
        plan: Plan,
        *,
        actor: str,
        origin: str,
        summary: str,
        edits: builtins.list[dict[str, Any]],
    ) -> PlanView:
        roles = self.engine.roles(_privacy(view.plan))
        plan = finalise(Plan.model_validate(plan.model_dump()), self.engine.tools, roles)
        validation = validate(plan, self.engine.tools)
        if not validation.valid:
            raise PlanError(
                "invalid_plan",
                "the change would make the plan invalid; no version was created",
                status=422,
                issues=[i for i in validation.issues if i.severity == "error"],
            )
        if plan.digest() == view.version.digest:
            raise PlanError("no_change", "the edits do not change the plan", status=422)
        now = self._clock()
        rec = view.record
        new_version = rec.current_version + 1
        status = status_of(plan, validation)
        with self.store.transaction() as uow:
            invalidated = []
            for a in uow.plans.approvals(rec.id):
                if a.decision == "approved" and a.invalidated_at is None:
                    uow.plans.update_approval(
                        a.model_copy(
                            update={"invalidated_at": now, "invalidated_by_version": new_version}
                        )
                    )
                    invalidated.append(a.id)
            updated = rec.model_copy(
                update={
                    "status": status,
                    "current_version": new_version,
                    "strategy": str(plan.strategy.get("id", rec.strategy)),
                    "revision": rec.revision + 1,
                    "updated_at": now,
                }
            )
            if not uow.plans.update(updated, expected_revision=rec.revision):
                raise PlanError("concurrent_change", "the plan changed meanwhile; reload it")
            self._write_version(
                uow, updated, plan, validation, status, origin, actor, edits, now, summary
            )
            self._event(
                uow,
                rec.id,
                "edited" if origin == "user_edit" else "revised",
                new_version,
                actor,
                {
                    "from_version": rec.current_version,
                    "summary": summary,
                    "status": status,
                    "invalidated_approvals": invalidated,
                },
            )
            if invalidated:
                self._event(
                    uow,
                    rec.id,
                    "approval_invalidated",
                    new_version,
                    actor,
                    {"approvals": invalidated, "approved_version": rec.current_version},
                )
        out = self.get(rec.id)
        assert out is not None
        return out

    def _write_version(
        self,
        uow: UnitOfWork,
        record: PlanRecord,
        plan: Plan,
        validation: Validation,
        status: str,
        origin: str,
        actor: str,
        edits: builtins.list[dict[str, Any]],
        now: datetime,
        summary: str = "",
    ) -> None:
        v = record.current_version
        uow.plans.add_version(
            PlanVersionRecord(
                plan_id=record.id,
                version=v,
                digest=plan.digest(),
                schema_version=plan.schema_version,
                status=status,
                origin=origin,
                summary=summary[:500],
                actor=actor,
                content=plan.model_dump(mode="json"),
                validation=validation.model_dump(mode="json"),
                edits=edits,
                created_at=now,
            )
        )
        for i, t in enumerate(plan.tasks):
            uow.plans.add_task(
                PlanTaskRow(
                    plan_id=record.id,
                    version=v,
                    task_id=t.id,
                    idx=i,
                    title=t.title,
                    status=t.status,
                    permission_level=t.permission_level,
                    risk=t.risk,
                    content=t.model_dump(mode="json"),
                )
            )
            for d in dict.fromkeys(t.depends_on):
                uow.plans.add_edge(
                    PlanEdgeRow(plan_id=record.id, version=v, from_task=d, to_task=t.id)
                )

    def _event(
        self,
        uow: UnitOfWork,
        plan_id: str,
        kind: str,
        version: int,
        actor: str,
        detail: dict[str, Any],
    ) -> None:
        uow.plans.add_event(
            PlanEventRow(
                plan_id=plan_id,
                seq=uow.plans.next_event_seq(plan_id),
                kind=kind,
                version=version,
                actor=actor,
                detail=detail,
                created_at=self._clock(),
            )
        )


def _user_only(actor: str) -> None:
    if not actor.startswith(USER_PREFIX):
        raise PlanError(
            "user_decision_required",
            "only the user can approve, reject or send back a plan",
            status=403,
        )


def _privacy(plan: Plan) -> Any:
    return plan.generated_by.get("privacy", "personal")


# ---- edit operations (pure) -----------------------------------------------------------------


def _task(plan: Plan, task_id: str) -> TaskNode:
    for t in plan.tasks:
        if t.id == task_id:
            return t
    raise PlanError("unknown_task", f"task {task_id} does not exist", status=422)


def _replace(plan: Plan, task: TaskNode) -> Plan:
    return plan.model_copy(update={"tasks": [task if t.id == task.id else t for t in plan.tasks]})


def apply(plan: Plan, e: Edit) -> Plan:
    """Apply one edit. Permission levels, statuses and approvals are not editable: they are
    recomputed from Guardian's catalogue after the batch."""
    if isinstance(e, EditTask):
        t = _task(plan, e.task)
        changes = {k: v for k, v in e.model_dump(exclude={"op", "task"}).items() if v is not None}
        return _replace(plan, t.model_copy(update={**changes, "origin": "user"}))
    if isinstance(e, AddTask):
        nums = [int(t.id[1:]) for t in plan.tasks]
        new_id = f"T{max(nums, default=0) + 1}"
        for r in e.required_by:
            _task(plan, r)
        task = TaskNode(
            id=new_id,
            title=e.title,
            objective=e.objective,
            description=e.description,
            rationale=e.rationale,
            contributes_to=e.contributes_to,
            inputs=e.inputs,
            outputs=e.outputs,
            depends_on=e.depends_on,
            required_tools=e.required_tools,
            required_model_capabilities=e.required_model_capabilities,
            acceptance_criteria=e.acceptance_criteria,
            verification=e.verification,
            failure_conditions=e.failure_conditions,
            priority=len(plan.tasks) + 1,
            origin="user",
        )
        tasks = [
            t.model_copy(update={"depends_on": [*t.depends_on, new_id]})
            if t.id in e.required_by
            else t
            for t in plan.tasks
        ]
        return plan.model_copy(update={"tasks": [*tasks, task]})
    if isinstance(e, RemoveTask):
        _task(plan, e.task)
        users = [t.id for t in plan.tasks if e.task in t.depends_on]
        if users:
            raise PlanError(
                "task_has_dependants",
                f"{e.task} cannot be removed: {', '.join(users)} depend on it; change their "
                "dependencies first",
                status=422,
            )
        return plan.model_copy(
            update={
                "tasks": [t for t in plan.tasks if t.id != e.task],
                "information_requests": [
                    q.model_copy(update={"blocks": [b for b in q.blocks if b != e.task]})
                    for q in plan.information_requests
                ],
                "risks": [
                    r.model_copy(update={"tasks": [x for x in r.tasks if x != e.task]})
                    for r in plan.risks
                    if r.tasks != [e.task]
                ],
            }
        )
    if isinstance(e, Reorder):
        ids = [t.id for t in plan.tasks]
        if sorted(e.order) != sorted(ids) or len(set(e.order)) != len(e.order):
            raise PlanError(
                "invalid_order", "the order must list every task exactly once", status=422
            )
        pos = {tid: i for i, tid in enumerate(e.order)}
        for t in plan.tasks:
            for d in t.depends_on:
                if d in pos and pos[d] > pos[t.id]:
                    raise PlanError(
                        "order_violates_dependency",
                        f"{t.id} depends on {d}, so {d} must come first",
                        status=422,
                    )
        by_id = {t.id: t for t in plan.tasks}
        reordered = [by_id[i].model_copy(update={"priority": n}) for n, i in enumerate(e.order, 1)]
        if topological_order(reordered) is None:
            raise PlanError("invalid_order", "the plan has a dependency cycle", status=422)
        return plan.model_copy(update={"tasks": reordered})
    if isinstance(e, SetDependencies):
        t = _task(plan, e.task)
        return _replace(plan, t.model_copy(update={"depends_on": list(e.depends_on)}))
    if isinstance(e, AnswerInformation):
        found = False
        questions = []
        for q in plan.information_requests:
            if q.id == e.request:
                found = True
                questions.append(q.model_copy(update={"answer": e.answer}))
            else:
                questions.append(q)
        if not found:
            raise PlanError(
                "unknown_request", f"information request {e.request} does not exist", status=422
            )
        return plan.model_copy(
            update={
                "information_requests": questions,
                "known": [
                    *plan.known,
                    Statement(text=f"{e.request}: {e.answer}", basis="user_answer"),
                ],
            }
        )
    raise PlanError("unknown_edit", "unsupported edit", status=422)  # pragma: no cover

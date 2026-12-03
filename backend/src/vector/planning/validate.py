"""Derived plan fields and plan validation.

``finalise`` recomputes everything a plan must not choose for itself: permission levels
(the highest Guardian risk among a task's tools), capability availability, blocked status,
approval requirements and the graph analysis. It runs after drafting, after a model
refinement and after every user edit, so neither a model nor an edit can lower a permission
or mark an unavailable capability available.

``validate`` returns structured issues; any ``error`` makes the plan invalid (not
approvable). Guardian is not consulted here and is not replaced: a permission level in a plan
is documentation of what Guardian will be asked, not a grant.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

from vector.planning.graph import (
    analyse,
    ancestors,
    check_structure,
    propagate_blocked,
    redundant_edges,
)
from vector.planning.schemas import (
    ApprovalRequirement,
    CapabilityNeed,
    Issue,
    Permission,
    Plan,
    PlanStatus,
    Resource,
    RiskItem,
    TaskNode,
    Validation,
)
from vector.providers.capabilities import Role

MAX_TASKS = 60
AUTO_RISK = "auto-"
_LEVEL = {"low": 0, "medium": 1, "high": 2}


@dataclass(frozen=True)
class ToolInfo:
    """One Guardian capability, as plain data (the planner cannot import Guardian)."""

    name: str
    risk: int  # 0..5 (R0..R5)
    user_only: bool
    description: str
    implemented: bool = False  # an executor provides it (none does in this milestone)


@dataclass(frozen=True)
class ModelRoleInfo:
    available: bool
    detail: str


Tools = Mapping[str, ToolInfo]
Roles = Mapping[str, ModelRoleInfo]
MODEL_ROLES = frozenset(r.value for r in Role)


def permission(task: TaskNode, tools: Tools) -> Permission:
    """Highest Guardian risk of the task's tools. A task that needs a model also needs
    ``model.invoke``. Unknown tools are a validation error and do not lower the level."""
    names = list(task.required_tools)
    if task.required_model_capabilities:
        names.append("model.invoke")
    level = max((tools[n].risk for n in names if n in tools), default=0)
    return f"R{level}"  # type: ignore[return-value]


def _guardian_rule(level: int, user_only: bool) -> str:
    if user_only:
        return "only the user can authorise this capability; Guardian will ask"
    if level >= 4:
        return "Guardian always asks for approval at R4 and above"
    if level == 3:
        return "Guardian asks for approval unless it runs sandboxed at autonomy L3 and untainted"
    return "Guardian decides at the time of the action according to the autonomy level"


def finalise(plan: Plan, tools: Tools, roles: Roles) -> Plan:
    """Recompute permission levels, capabilities, resources, blocking, approvals, graph."""
    lang_ar = bool(re.search(r"[؀-ۿ]", plan.interpreted_objective + plan.original_objective))
    tasks: list[TaskNode] = []
    reasons: dict[str, list[str]] = {}
    needs: dict[tuple[str, str], CapabilityNeed] = {}
    for t in plan.tasks:
        level = permission(t, tools)
        risk = t.risk
        if int(level[1]) >= 4:
            risk = "high"
        elif int(level[1]) == 3 and risk == "low":
            risk = "medium"
        tasks.append(t.model_copy(update={"permission_level": level, "risk": risk}))
        why: list[str] = []
        for name in t.required_tools:
            info = tools.get(name)
            if info is None:
                continue  # reported by validation
            needs.setdefault(
                ("tool", name),
                CapabilityNeed(
                    kind="tool",
                    name=name,
                    available=info.implemented,
                    permission=f"R{info.risk}",
                    detail=info.description
                    + ("" if info.implemented else " (no executor implements this tool yet)"),
                ),
            )
            if not info.implemented:
                why.append(f"tool {name} is not available")
        for role in t.required_model_capabilities:
            r = roles.get(role)
            if role not in MODEL_ROLES:
                continue  # reported by validation
            avail = r.available if r else False
            needs.setdefault(
                ("model_role", role),
                CapabilityNeed(
                    kind="model_role",
                    name=role,
                    available=avail,
                    detail=r.detail if r else "availability not checked",
                ),
            )
            if not avail:
                why.append(f"no eligible model for {role}")
        for q in plan.information_requests:
            if q.answer is None and t.id in q.blocks:
                why.append(f"waiting for an answer to {q.id}")
        if why:
            reasons[t.id] = why
    tasks = propagate_blocked(tasks, reasons)

    # resources: tools and model roles are derived; others (data, people, information) kept
    kept = [r for r in plan.required_resources if r.kind not in ("tool", "model")]
    derived = [
        Resource(
            name=n.name,
            kind="tool" if n.kind == "tool" else "model",
            available="yes" if n.available else "no",
            note=n.detail,
        )
        for n in needs.values()
    ]
    produced = {o for t in tasks for o in t.outputs}
    have = {r.name for r in kept}
    for t in tasks:
        for i in t.inputs:
            if i not in produced and i not in have:
                kept.append(
                    Resource(
                        name=i,
                        kind="information",
                        available="unknown",
                        note=f"external input of {t.id}",
                    )
                )
                have.add(i)

    # permission-derived risks are recomputed; others are kept as written
    risks = [r for r in plan.risks if not r.id.startswith(AUTO_RISK)]
    approvals: list[ApprovalRequirement] = [
        ApprovalRequirement(
            scope="plan",
            level=None,
            reason=(
                "الموافقة على هذه النسخة بالتحديد مطلوبة قبل أي تنفيذ؛ "
                "الموافقة على الخطة لا تمنح أي صلاحية."
                if lang_ar
                else "The user must approve this exact plan version before any execution. "
                "Approving a plan grants no permission."
            ),
        )
    ]
    for t in tasks:
        lvl = int(t.permission_level[1])
        user_only = any(tools[n].user_only for n in t.required_tools if n in tools)
        if lvl >= 3 or user_only:
            approvals.append(
                ApprovalRequirement(
                    scope=t.id,
                    level=t.permission_level,
                    reason=f"{', '.join(t.required_tools)}: {_guardian_rule(lvl, user_only)}",
                )
            )
        if lvl >= 3:
            risks.append(
                RiskItem(
                    id=f"{AUTO_RISK}{t.id}",
                    description=f"{t.id} needs {', '.join(t.required_tools) or 'model.invoke'} "
                    f"({t.permission_level}); an error could have effects outside the plan",
                    severity="high" if lvl >= 4 else "medium",
                    tasks=[t.id],
                    mitigation="Guardian authorisation per action; review the task's outputs "
                    "before dependants use them",
                )
            )
    updated = plan.model_copy(
        update={
            "tasks": tasks,
            "required_capabilities": sorted(needs.values(), key=lambda n: (n.kind, n.name)),
            "required_resources": [*kept, *derived],
            "risks": risks,
            "approval_requirements": approvals,
            "authorizes_execution": False,
        }
    )
    return updated.model_copy(update={"graph": analyse(tasks)})


_MEASURABLE = re.compile(
    r"\d|%|≥|≤|\b(all|every|each|no|none|zero|at least|at most|pass(es)?|fails?|exists?|"
    r"listed|recorded|marked|confirms?|matches|equals?|contains?|cites?|names?|has|have|"
    r"appears?|references?|traced?|maps?|labelled|defined|reported|resolves?|counted)\b|"
    r"كل|جميع|لا |صفر|على الأقل|مسجل|مذكور|مذكورة|يؤكد|مُعلَّم|تنجح|يقابله|محدد|مرتبط|لكل",
    re.IGNORECASE,
)


def validate(plan: Plan, tools: Tools) -> Validation:
    issues: list[Issue] = []

    def err(code: str, msg: str, task: str | None = None) -> None:
        issues.append(Issue(code=code, severity="error", message=msg, task=task))

    def warn(code: str, msg: str, task: str | None = None) -> None:
        issues.append(Issue(code=code, severity="warning", message=msg, task=task))

    tasks = plan.tasks
    ids = {t.id for t in tasks}
    if not plan.original_objective.strip():
        err("missing_objective", "the plan has no original objective")
    if not tasks:
        err("empty_plan", "the plan has no tasks")
    if len(tasks) > MAX_TASKS:
        err("too_many_tasks", f"{len(tasks)} tasks; at most {MAX_TASKS} are allowed")
    structure = check_structure(tasks)
    issues += structure.issues

    produced_by: dict[str, list[str]] = {}
    for t in tasks:
        for o in t.outputs:
            produced_by.setdefault(o, []).append(t.id)
    for o, who in produced_by.items():
        if len(who) > 1:
            warn("duplicate_output", f"'{o}' is produced by {', '.join(who)}", who[0])
    anc = ancestors(tasks) if structure.ok else {t.id: set() for t in tasks}
    users = {t.id: [u.id for u in tasks if t.id in u.depends_on] for t in tasks}
    outcome = [t.id for t in tasks if t.contributes_to == "outcome"]
    if tasks and not outcome:
        err("no_outcome_task", "no task delivers the expected outcome (contributes_to: outcome)")
    resource_names = {r.name for r in plan.required_resources}
    risk_tasks = {x for r in plan.risks for x in r.tasks}
    approval_scopes = {a.scope for a in plan.approval_requirements}
    if "plan" not in approval_scopes:
        err("missing_plan_approval", "the plan-level approval requirement is missing")
    declared = {(c.kind, c.name): c for c in plan.required_capabilities}

    for t in tasks:
        if not t.objective.strip() or not t.title.strip():
            err("missing_purpose", f"{t.id} has no title or objective", t.id)
        if not t.rationale.strip():
            warn("missing_rationale", f"{t.id} does not say why it exists", t.id)
        if not t.outputs:
            err("missing_outputs", f"{t.id} defines no outputs", t.id)
        if not t.acceptance_criteria:
            err("missing_acceptance_criteria", f"{t.id} has no acceptance criteria", t.id)
        for c in t.acceptance_criteria:
            if not _MEASURABLE.search(c):
                warn("unmeasurable_criterion", f"{t.id}: '{c}' is not clearly checkable", t.id)
        if not t.verification:
            warn("missing_verification", f"{t.id} has no verification requirement", t.id)
        if not t.failure_conditions:
            warn("missing_failure_conditions", f"{t.id} has no failure conditions", t.id)
        if structure.ok and not users[t.id] and t.contributes_to != "outcome":
            err(
                "not_contributing",
                f"{t.id} leads to no task that delivers the outcome; nothing uses its outputs",
                t.id,
            )
        for i in t.inputs:
            makers = [m for m in produced_by.get(i, []) if m != t.id]
            if makers and structure.ok and not any(m in anc[t.id] for m in makers):
                err(
                    "input_without_dependency",
                    f"{t.id} uses '{i}' from {', '.join(makers)} without depending on it",
                    t.id,
                )
            if not makers and i not in resource_names:
                warn(
                    "unlisted_external_input", f"{t.id} input '{i}' is not a listed resource", t.id
                )
        for name in t.required_tools:
            if name not in tools:
                err(
                    "unknown_tool",
                    f"{t.id} requires '{name}', which Guardian does not know "
                    "(unknown capabilities are always denied)",
                    t.id,
                )
            elif ("tool", name) not in declared:
                err(
                    "capability_undeclared",
                    f"{t.id} tool {name} is not in required_capabilities",
                    t.id,
                )
            if name in tools and name not in resource_names:
                err("resource_unidentified", f"{t.id} tool {name} is not a listed resource", t.id)
        for role in t.required_model_capabilities:
            if role not in MODEL_ROLES:
                err(
                    "unknown_model_capability",
                    f"{t.id} requires model role '{role}', which "
                    f"does not exist ({', '.join(sorted(MODEL_ROLES))})",
                    t.id,
                )
            elif ("model_role", role) not in declared:
                err("capability_undeclared", f"{t.id} model role {role} is not declared", t.id)
        expected = permission(t, tools)
        if t.permission_level != expected:
            err(
                "permission_mismatch",
                f"{t.id} declares {t.permission_level} but its tools "
                f"require {expected}; levels come from Guardian's catalogue only",
                t.id,
            )
        lvl = int(expected[1])
        user_only = any(tools[n].user_only for n in t.required_tools if n in tools)
        if (lvl >= 3 or user_only) and t.id not in approval_scopes:
            err(
                "missing_approval_requirement",
                f"{t.id} is {expected} but has no approval requirement",
                t.id,
            )
        if _LEVEL[t.risk] >= 1 and t.id not in risk_tasks:
            err("undocumented_risk", f"{t.id} is {t.risk} risk but no risk item covers it", t.id)
        unavailable = [
            c
            for c in (
                *(declared.get(("tool", n)) for n in t.required_tools),
                *(declared.get(("model_role", r)) for r in t.required_model_capabilities),
            )
            if c is not None and not c.available
        ]
        if unavailable and t.status != "blocked":
            err(
                "unavailable_not_blocked",
                f"{t.id} needs {unavailable[0].name}, which is "
                "unavailable, but is not marked blocked",
                t.id,
            )
    for a, b in redundant_edges(tasks) if structure.ok else []:
        warn("redundant_dependency", f"{a} -> {b} is already implied by another dependency", a)
    for q in plan.information_requests:
        for x in q.blocks:
            if x not in ids:
                err("unknown_task_reference", f"information request {q.id} blocks unknown {x}")
    for r in plan.risks:
        for x in r.tasks:
            if x not in ids:
                err("unknown_task_reference", f"risk {r.id} refers to unknown task {x}")
    for req in plan.approval_requirements:
        if req.scope != "plan" and req.scope not in ids:
            err(
                "unknown_task_reference", f"approval requirement refers to unknown task {req.scope}"
            )
    if not plan.risks:
        warn("no_risks", "no risks are documented")
    if not plan.validation_criteria:
        warn("no_validation_criteria", "the plan has no overall validation criteria")
    if plan.estimates.duration != "unknown" or plan.estimates.cost != "unknown":
        err("unsupported_estimate", "estimates must stay unknown without supporting data")
    blocked = [t.id for t in tasks if t.status == "blocked"]
    if blocked:
        warn("blocked_tasks", f"{len(blocked)} task(s) cannot proceed yet: {', '.join(blocked)}")
    return Validation(valid=not any(i.severity == "error" for i in issues), issues=issues)


def status_of(plan: Plan, validation: Validation) -> PlanStatus:
    if not validation.valid:
        return "invalid"
    if any(q.answer is None for q in plan.information_requests):
        return "needs_information"
    return "reviewable"

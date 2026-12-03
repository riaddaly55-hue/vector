"""Planning Engine v0: Core -> Reasoning -> PlanningEngine -> ModelRouter -> ModelClient.

The engine turns the objective and a ``ReasoningResult`` into a ``plan.v0`` task graph:

1. ``draft``: a deterministic template from the selected strategy, filled from the reasoning
   result (constraints, unknowns, contradictions, uncertainties, selected approach).
2. ``refine`` (optional, only when the Router has an eligible model): the model returns a
   revised plan as strict JSON. Permission or approval fields it sends are discarded and
   reported; unknown tools or roles, cycles and every other validation error get one repair
   request, then the output is rejected (``InvalidPlanOutput``) and nothing from it is used.
3. ``finalise`` + ``validate`` (``vector.planning.validate``) on every version.

The engine never executes a task, never imports a provider adapter or Guardian, and never
stores anything; the Core persists plans through ``PlanService``.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from vector.planning.schemas import (
    ConstraintRef,
    InformationRequest,
    Plan,
    RiskItem,
    Statement,
    TaskNode,
    Validation,
)
from vector.planning.strategies import REGISTRY, PlanContext, PlanningStrategy, select
from vector.planning.validate import (
    MODEL_ROLES,
    ModelRoleInfo,
    Roles,
    Tools,
    finalise,
    status_of,
    validate,
)
from vector.providers.types import ChatMessage, GenerationResult, TextDelta
from vector.reasoning.schemas import Item, ReasoningResult
from vector.reasoning.text import template_language
from vector.router import ModelRouter, RouteAttempt, RoutedStreamEnd, RouteRequest
from vector.router.types import TASK_ROLES, Privacy, TaskCategory

# The planner needs a model that declares advanced reasoning: no model declares a planning
# skill, and none is assumed.
PLANNING_TASK = TaskCategory.REASONING
FORBIDDEN_KEYS = frozenset(
    {
        "permission_level",
        "permission",
        "permissions",
        "granted_permissions",
        "grants",
        "grant",
        "approved",
        "approval",
        "authorizes_execution",
        "authorized",
        "autonomy",
        "status",
        "blocked_by",
        "execute",
        "executed",
    }
)


@dataclass
class Drafted:
    plan: Plan
    validation: Validation
    strategy: PlanningStrategy


@dataclass
class PlanDone:
    plan: Plan
    validation: Validation
    generation: GenerationResult
    decision_ids: list[str] = field(default_factory=list)
    ignored: list[str] = field(default_factory=list)


class InvalidPlanOutput(Exception):
    def __init__(self, errors: list[str], attempts: int, decision_ids: list[str]) -> None:
        super().__init__("; ".join(errors[:4]))
        self.errors = errors
        self.attempts = attempts
        self.decision_ids = decision_ids


# ---- model-facing shapes ------------------------------------------------------------------


class _S(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ModelTask(_S):
    id: str = Field(pattern=r"^T[0-9]{1,3}$")
    title: str = Field(min_length=1, max_length=300)
    description: str = Field(default="", max_length=4000)
    objective: str = Field(min_length=1, max_length=1000)
    rationale: str = Field(min_length=1, max_length=1000)
    contributes_to: Literal["objective", "outcome"] = "objective"
    inputs: list[str] = Field(default_factory=list, max_length=30)
    outputs: list[str] = Field(min_length=1, max_length=30)
    depends_on: list[str] = Field(default_factory=list, max_length=30)
    required_tools: list[str] = Field(default_factory=list, max_length=20)
    required_model_capabilities: list[str] = Field(default_factory=list, max_length=10)
    risk: Literal["low", "medium", "high"] = "low"
    acceptance_criteria: list[str] = Field(min_length=1, max_length=20)
    verification: list[str] = Field(default_factory=list, max_length=20)
    failure_conditions: list[str] = Field(default_factory=list, max_length=20)


class ModelRisk(_S):
    id: str = Field(min_length=1, max_length=40)
    description: str = Field(min_length=1, max_length=1000)
    severity: Literal["low", "medium", "high"]
    tasks: list[str] = Field(default_factory=list)
    mitigation: str = ""


class ModelQuestion(_S):
    question: str = Field(min_length=1, max_length=1000)
    reason: str = Field(min_length=1, max_length=1000)
    blocks: list[str] = Field(default_factory=list)


class ModelPlan(_S):
    interpreted_objective: str = Field(min_length=1, max_length=2000)
    expected_outcome: str = Field(min_length=1, max_length=2000)
    scope_in: list[str] = Field(default_factory=list, max_length=20)
    scope_out: list[str] = Field(default_factory=list, max_length=20)
    assumptions: list[str] = Field(default_factory=list, max_length=30)
    tasks: list[ModelTask] = Field(min_length=1, max_length=60)
    risks: list[ModelRisk] = Field(default_factory=list, max_length=40)
    information_requests: list[ModelQuestion] = Field(default_factory=list, max_length=20)
    validation_criteria: list[str] = Field(default_factory=list, max_length=30)


SHAPE = json.dumps(
    {
        "interpreted_objective": "str",
        "expected_outcome": "str",
        "scope_in": ["str"],
        "scope_out": ["str"],
        "assumptions": ["str"],
        "tasks": [
            {
                "id": "T1",
                "title": "str",
                "description": "str",
                "objective": "str",
                "rationale": "why this task is needed for the objective",
                "contributes_to": "objective | outcome (outcome = delivers the final result)",
                "inputs": ["names of inputs; use the exact output name of the task it comes from"],
                "outputs": ["str"],
                "depends_on": ["T-ids"],
                "required_tools": ["tool names from the catalogue only"],
                "required_model_capabilities": ["model roles from the list only"],
                "risk": "low | medium | high",
                "acceptance_criteria": ["measurable criterion"],
                "verification": ["str"],
                "failure_conditions": ["str"],
            }
        ],
        "risks": [
            {
                "id": "K1",
                "description": "str",
                "severity": "low|medium|high",
                "tasks": ["T-ids"],
                "mitigation": "str",
            }
        ],
        "information_requests": [{"question": "str", "reason": "str", "blocks": ["T-ids"]}],
        "validation_criteria": ["str"],
    },
    indent=1,
)

INSTRUCTIONS = """You revise an execution plan. You do not execute anything, and nothing you
write grants a permission: permission levels and approvals are computed by the system from the
tool catalogue and decided by Guardian. Do not include permission, approval or status fields.
Return exactly one JSON object with this shape and nothing else:
{shape}
Rules:
- Keep the user's objective; do not substitute another one. Write in {language}.
- Every task must be needed for the objective; no padding tasks. At least one task has
  contributes_to "outcome", and every other task's outputs are used by a later task.
- depends_on must reference existing task ids and contain no cycle. If a task uses an output
  of another task, it must depend on it.
- Use only tools from the catalogue below and only the model roles listed. Never invent a tool.
- Every medium or high risk task must be covered by a risk item.
- Acceptance criteria must be checkable (counts, pass/fail, presence, thresholds).
- Do not estimate durations or costs.
- If something essential is unknown, add an information request instead of assuming it."""


def _lang(text: str, language: str) -> str:
    return "ar" if template_language(text, language) == "ar" else "en"


def _stmt(item: Item) -> Statement:
    basis = (
        item.basis
        if item.basis in ("user_statement", "supplied_context", "rule_derived")
        else ("model_inference")
    )
    return Statement(text=item.text, basis=basis)


class PlanningEngine:
    def __init__(self, router: ModelRouter, tools: Tools, *, max_repairs: int = 1) -> None:
        self.router = router
        self.tools = tools
        self.max_repairs = max_repairs

    # ---- capabilities -------------------------------------------------------------------

    def roles(self, privacy: Privacy) -> Roles:
        """Whether the Router can currently serve each model role (dry-run evaluation)."""
        by_role = {role.value: task for task, role in TASK_ROLES.items()}
        out: dict[str, ModelRoleInfo] = {}
        for role in sorted(MODEL_ROLES):
            task = by_role.get(role)
            if task is None:
                out[role] = ModelRoleInfo(False, "no task category routes to this role")
                continue
            ev = self.router.evaluate(RouteRequest(task=task, complexity="medium", privacy=privacy))
            if ev.selected is not None:
                out[role] = ModelRoleInfo(
                    True, f"eligible now: {ev.selected.provider}/{ev.selected.model}"
                )
            else:
                out[role] = ModelRoleInfo(False, f"no eligible model: {ev.reason}")
        return out

    # ---- step 1: deterministic draft ----------------------------------------------------

    def context(self, result: ReasoningResult) -> PlanContext:
        rep = result.problem
        lang = _lang(rep.original_request, rep.language)
        selected = next((a for a in result.approaches if a.id == result.selected_approach), None)
        subs = result.subproblems or rep.subproblems
        return PlanContext(
            objective=rep.user_objective or rep.original_request,
            language=lang,
            problem_class=rep.classification.primary,
            subproblems=[(s.id, s.text, list(s.depends_on)) for s in subs],
            options=list(rep.options),
            hard_constraints=[c.text for c in rep.constraints if c.hard and c.kind != "preference"],
            selected_approach=selected.name if selected else None,
            hypotheses=[h.statement for h in result.hypotheses],
            verification=list(result.verification_requirements),
        )

    def draft(
        self,
        result: ReasoningResult | None,
        *,
        roles: Roles,
        reasoning_id: str | None = None,
        strategy: str | None = None,
    ) -> Drafted:
        if result is None:
            raise ValueError(
                "a ReasoningResult is required; the planner does not plan from an unanalysed "
                "request (run reasoning stages 1-5 at least)"
            )
        rep = result.problem
        ctx = self.context(result)
        ar = ctx.language == "ar"
        chosen, scores = select(ctx, strategy)
        tasks = chosen.tasks(ctx)
        complete = result.status == "completed" and result.model is not None
        missing: list[str] = []
        if not complete:
            missing = [
                "hypotheses",
                "candidate approaches",
                "approach selection",
                "conclusion",
                "model-identified uncertainties",
            ]

        questions: list[InformationRequest] = []

        def ask(q_en: str, q_ar: str, why_en: str, why_ar: str) -> None:
            questions.append(
                InformationRequest(
                    id=f"Q{len(questions) + 1}",
                    question=q_ar if ar else q_en,
                    reason=why_ar if ar else why_en,
                )
            )

        for u in rep.unknown_information:
            ask(
                u.text,
                u.text,
                "The reasoning stage found this information missing.",
                "وجدت مرحلة التحليل أن هذه المعلومة ناقصة.",
            )
        for c in rep.contradictions:
            ask(
                f"These constraints conflict ({', '.join(c.constraints)}): {c.explanation}. "
                "Which one should the plan follow?",
                f"هذه القيود متعارضة ({', '.join(c.constraints)}): "
                f"{c.explanation}. أيها تتبع الخطة؟",
                "A plan cannot satisfy contradictory constraints.",
                "لا يمكن لخطة أن تحقق قيودًا متعارضة.",
            )
        if len(result.approaches) >= 2 and result.selected_approach is None:
            names = "; ".join(a.name for a in result.approaches)
            ask(
                f"Which approach should the plan follow: {names}?",
                f"أي نهج يجب أن تتبعه الخطة: {names}؟",
                "The analysis did not select an approach.",
                "لم يختر التحليل نهجًا.",
            )

        risks: list[RiskItem] = []
        for i, unc in enumerate(result.uncertainties, 1):
            risks.append(
                RiskItem(
                    id=f"U{i}",
                    description=unc.text,
                    severity=unc.impact,
                    basis="model_inference" if unc.basis.startswith("model") else "rule_derived",
                    mitigation="resolve or test before dependent tasks rely on it",
                )
            )
        for t in tasks:
            if t.risk != "low":
                risks.append(
                    RiskItem(
                        id=f"K-{t.id}",
                        description=(f"{t.id} قد يفشل: " if ar else f"{t.id} may fail: ")
                        + (t.failure_conditions[0] if t.failure_conditions else t.title),
                        severity=t.risk,
                        tasks=[t.id],
                        mitigation="; ".join(t.verification[:2]),
                    )
                )
        if not complete:
            risks.append(
                RiskItem(
                    id="K-reasoning",
                    description=(
                        "الخطة مبنية على البنية القاعدية فقط؛ لم يُجرِ نموذج تحليلًا للنُهُج والشكوك."
                        if ar
                        else "The plan rests on the rule-based structure only; no model analysed "
                        "approaches or uncertainties."
                    ),
                    severity="medium",
                    mitigation="answer the information requests and review every task",
                )
            )
        criteria = [*result.verification_requirements]
        criteria.append(
            "كل معايير القبول لكل مهمة متحققة" if ar else "Every task's acceptance criteria are met"
        )
        criteria += [
            (f"يلبّي القيد: {c}" if ar else f"Satisfies the constraint: {c}")
            for c in ctx.hard_constraints
        ]
        limitations = [
            "This plan was generated by a rules template; no model refined it."
            if not ar
            else "هذه الخطة مولدة من قالب قواعد؛ لم يحسّنها أي نموذج.",
        ]
        if chosen.status != "implemented":
            limitations.append(f"strategy {chosen.id} is partial: {'; '.join(chosen.missing)}")
        if not complete:
            limitations.append(
                f"The reasoning result is {result.status}: stages 6-11 were not available "
                f"({', '.join(missing)}). The plan does not assume them."
            )
        plan = Plan(
            original_objective=rep.original_request,
            interpreted_objective=result.analysis_summary or rep.user_objective,
            expected_outcome=rep.expected_result,
            scope_in=[rep.problem_statement],
            scope_out=[
                "تنفيذ المهام: هذه الخطة مقترح فقط ولا تُنفَّذ"
                if ar
                else "Executing the tasks: this plan is a proposal and is not executed"
            ],
            assumptions=[_stmt(a) for a in result.assumptions],
            known=[_stmt(f) for f in result.facts],
            constraints=[
                ConstraintRef(id=c.id, text=c.text, kind=c.kind, hard=c.hard)
                for c in rep.constraints
            ],
            contradictions=[c.explanation for c in rep.contradictions],
            information_requests=questions,
            tasks=tasks,
            risks=risks,
            validation_criteria=criteria,
            strategy={
                "id": chosen.id,
                "status": chosen.status,
                "scores": scores,
                "missing": list(chosen.missing),
            },
            reasoning={
                "reasoning_id": reasoning_id,
                "status": result.status,
                "complete": complete,
                "missing": missing,
                "problem_class": rep.classification.primary,
                "reasoning_strategy": result.strategy.get("primary"),
                "selected_approach": ctx.selected_approach,
                "approaches": [a.name for a in result.approaches],
                "hypotheses": ctx.hypotheses,
                "unknowns": len(rep.unknown_information),
                "contradictions": len(rep.contradictions),
                "uncertainties": len(result.uncertainties),
            },
            generated_by={"method": "rules_template"},
            limitations=limitations,
        )
        plan = finalise(plan, self.tools, roles)
        return Drafted(plan, validate(plan, self.tools), chosen)

    # ---- step 2: optional model refinement ----------------------------------------------

    def route_request(
        self, *, complexity: str, privacy: Privacy, input_tokens: int, max_output_tokens: int
    ) -> RouteRequest:
        return RouteRequest(
            task=PLANNING_TASK,
            complexity=complexity,
            privacy=privacy,
            input_tokens=input_tokens,
            max_output_tokens=max_output_tokens,
        )

    def system_prompt(self, base: str, plan: Plan) -> str:
        lang = (
            "Arabic"
            if re.search(r"[؀-ۿ]", plan.original_objective)
            and _lang(plan.original_objective, "mixed") == "ar"
            else "English"
        )
        return f"{base}\n\n{INSTRUCTIONS.format(shape=SHAPE, language=lang)}"

    def request_message(self, plan: Plan, result: ReasoningResult) -> str:
        catalogue = [
            {"name": t.name, "risk": f"R{t.risk}", "description": t.description}
            for t in self.tools.values()
        ]
        draft = {
            "tasks": [
                t.model_dump(
                    mode="json",
                    exclude={"permission_level", "status", "blocked_by", "priority", "origin"},
                )
                for t in plan.tasks
            ],
            "risks": [
                r.model_dump(mode="json") for r in plan.risks if not r.id.startswith("auto-")
            ],
        }
        reasoning = {
            "status": result.status,
            "objective": result.problem.user_objective,
            "facts": [f.text for f in result.facts],
            "assumptions": [a.text for a in result.assumptions],
            "unknowns": [u.text for u in result.problem.unknown_information],
            "constraints": [c.text for c in result.problem.constraints],
            "contradictions": [c.explanation for c in result.problem.contradictions],
            "selected_approach": plan.reasoning.get("selected_approach"),
            "uncertainties": [u.text for u in result.uncertainties],
            "verification_requirements": result.verification_requirements,
        }
        return (
            "<objective>\n" + plan.original_objective + "\n</objective>\n"
            "<reasoning>\n" + json.dumps(reasoning, ensure_ascii=False) + "\n</reasoning>\n"
            "<tool_catalogue>\n"
            + json.dumps(catalogue, ensure_ascii=False)
            + "\n</tool_catalogue>\n"
            "<model_roles>" + ", ".join(sorted(MODEL_ROLES)) + "</model_roles>\n"
            '<draft_plan strategy="'
            + str(plan.strategy.get("id"))
            + '">\n'
            + json.dumps(draft, ensure_ascii=False)
            + "\n</draft_plan>\n"
            "Revise the draft into the best plan for the objective and return the JSON object."
        )

    async def refine(
        self,
        drafted: Drafted,
        result: ReasoningResult,
        route: RouteRequest,
        *,
        roles: Roles,
        system: str,
        actor: str,
        conversation_id: str | None,
        idle_timeout_s: float | None,
    ) -> AsyncIterator[RouteAttempt | PlanDone]:
        base = drafted.plan
        messages = [ChatMessage(role="user", content=self.request_message(base, result))]
        decision_ids: list[str] = []
        all_errors: list[str] = []
        for attempt in range(1 + self.max_repairs):
            parts: list[str] = []
            generation: GenerationResult | None = None
            provider = model = ""
            async for ev in self.router.stream(
                route,
                messages,
                system=system,
                actor=actor,
                conversation_id=conversation_id,
                timeout_s=idle_timeout_s,
            ):
                if isinstance(ev, RouteAttempt):
                    if ev.decision_id not in decision_ids:
                        decision_ids.append(ev.decision_id)
                    provider, model = ev.provider, ev.model
                    yield ev
                elif isinstance(ev, TextDelta):
                    parts.append(ev.text)
                elif isinstance(ev, RoutedStreamEnd):
                    generation = ev.routed.result
                    provider, model = ev.routed.provider, ev.routed.model
                await asyncio.sleep(0)
            raw = "".join(parts)
            mp, errors, ignored = parse(raw)
            plan: Plan | None = None
            validation: Validation | None = None
            if mp is not None:
                plan = self._merge(base, mp, roles)
                validation = validate(plan, self.tools)
                errors = [
                    f"{i.code}{f' ({i.task})' if i.task else ''}: {i.message}"
                    for i in validation.issues
                    if i.severity == "error"
                ]
            if plan is not None and validation is not None and not errors and generation:
                plan = plan.model_copy(
                    update={
                        "generated_by": {
                            "method": "model_refined",
                            "provider": provider,
                            "model": model,
                            "decision_id": decision_ids[-1] if decision_ids else None,
                            "attempts": attempt + 1,
                            "repaired": attempt > 0,
                            "errors": all_errors,
                            "ignored_fields": ignored,
                        },
                        "limitations": [
                            x
                            for x in plan.limitations
                            if "rules template" not in x and "قالب قواعد" not in x
                        ]
                        + [
                            "Task content was revised by a model and checked by rules; it is a "
                            "proposal, not verified expertise."
                        ],
                    }
                )
                yield PlanDone(plan, validation, generation, decision_ids, ignored)
                return
            all_errors += [f"attempt {attempt + 1}: {e}" for e in errors]
            if attempt < self.max_repairs:
                messages = [
                    *messages,
                    ChatMessage(role="assistant", content=(raw or "(empty)")[:12000]),
                    ChatMessage(role="user", content=repair_prompt(errors)),
                ]
        raise InvalidPlanOutput(all_errors, 1 + self.max_repairs, decision_ids)

    def _merge(self, base: Plan, mp: ModelPlan, roles: Roles) -> Plan:
        tasks = [
            TaskNode(
                **t.model_dump(),
                priority=i,
                origin="model",
            )
            for i, t in enumerate(mp.tasks, 1)
        ]
        questions = [q for q in base.information_requests]
        for q in mp.information_requests:
            questions.append(
                InformationRequest(
                    id=f"Q{len(questions) + 1}",
                    question=q.question,
                    reason=q.reason,
                    blocks=q.blocks,
                )
            )
        rule_risks = [r for r in base.risks if r.id.startswith("U") or r.id == "K-reasoning"]
        plan = base.model_copy(
            update={
                "interpreted_objective": mp.interpreted_objective,
                "expected_outcome": mp.expected_outcome,
                "scope_in": mp.scope_in or base.scope_in,
                "scope_out": [
                    *base.scope_out,
                    *[s for s in mp.scope_out if s not in base.scope_out],
                ],
                "assumptions": [
                    *base.assumptions,
                    *[Statement(text=a, basis="model_inference") for a in mp.assumptions],
                ],
                "tasks": tasks,
                "risks": [
                    *rule_risks,
                    *[
                        RiskItem(**r.model_dump(), basis="model_inference")
                        for r in mp.risks
                        if r.id not in {x.id for x in rule_risks}
                    ],
                ],
                "information_requests": questions,
                "validation_criteria": [
                    *base.validation_criteria,
                    *[c for c in mp.validation_criteria if c not in base.validation_criteria],
                ],
            }
        )
        return finalise(Plan.model_validate(plan.model_dump()), self.tools, roles)


def strip_forbidden(data: Any, path: str = "") -> list[str]:
    """Remove permission/approval/status keys a model may try to set; return their paths."""
    found: list[str] = []
    if isinstance(data, dict):
        for k in list(data):
            if k in FORBIDDEN_KEYS:
                found.append(f"{path}{k}")
                del data[k]
            else:
                found += strip_forbidden(data[k], f"{path}{k}.")
    elif isinstance(data, list):
        for i, x in enumerate(data):
            found += strip_forbidden(x, f"{path}{i}.")
    return found


_THINK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_FENCE = re.compile(r"```(?:json)?\s*(\{.*\})\s*```", re.DOTALL)


def parse(raw: str) -> tuple[ModelPlan | None, list[str], list[str]]:
    """(plan, errors, ignored forbidden fields)."""
    text = _THINK.sub("", raw).strip()
    m = _FENCE.search(text)
    if m:
        text = m.group(1)
    else:
        a, b = text.find("{"), text.rfind("}")
        if a < 0 or b <= a:
            return None, ["no JSON object found in the output"], []
        text = text[a : b + 1]
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        return None, [f"invalid JSON: {exc.msg} at line {exc.lineno} column {exc.colno}"], []
    if not isinstance(data, dict):
        return None, ["the output is not a JSON object"], []
    ignored = strip_forbidden(data)
    try:
        return ModelPlan.model_validate(data), [], ignored
    except ValidationError as exc:
        return (
            None,
            [f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()[:12]],
            ignored,
        )


def repair_prompt(errors: Sequence[str]) -> str:
    listed = "\n".join(f"- {e}" for e in errors[:20])
    return (
        "The plan you returned was rejected:\n" + listed + "\nReturn one corrected JSON object "
        "with the same shape. Do not add permission, approval or status fields."
    )


def strategy_info(strategy_id: str) -> dict[str, object] | None:
    s = REGISTRY.get(strategy_id)
    return s.info() if s else None


__all__ = [
    "PLANNING_TASK",
    "Drafted",
    "InvalidPlanOutput",
    "PlanDone",
    "PlanningEngine",
    "parse",
    "status_of",
]

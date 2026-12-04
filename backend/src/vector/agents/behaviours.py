"""Deterministic (rule-based) behaviour of each specialist.

These produce *structure*, not expertise: they extract, organise and label what the
objective, the reasoning stages, retrieved memories and upstream results already contain,
and they say plainly what was not done. Every finding is ``rule_derived`` (or ``user_stated``
/ ``memory`` when quoted), so nothing here can be mistaken for a model's or an expert's
conclusion. The model-backed path is in ``executors.ModelExecutor``.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from vector.agents.protocol import AgentResult, Assignment, Evidence, Finding, Proposal
from vector.planning import PlanningEngine
from vector.reasoning.schemas import ReasoningResult

_SENT = re.compile(r"(?<=[.!?؟؛;])\s+|\n+")
_PATH = re.compile(
    r"(?<![\w/])((?:[\w.-]+/)+[\w.-]+\.\w{1,6}|[\w-]+\.(?:py|ts|tsx|js|sql|rs|go|java))\b"
)
_ERROR = re.compile(
    r"(?i)\b(?:\w+Error|exception|traceback|crash(?:es)?|fails?|bug)\b|خطأ|خطا|عطل|يفشل"
)
_LANGS = re.compile(r"(?i)\b(python|typescript|javascript|rust|go|java|sql|c\+\+|react|fastapi)\b")
_DATA = re.compile(
    r"(?i)\b(dataset|data set|csv|table|spreadsheet|survey|logs?|records?|samples?|"
    r"measurements?)\b|بيانات|جدول|عينة|عينات|سجلات|قياسات"
)
_STATS = re.compile(
    r"(?i)\b(mean|average|median|variance|correlat\w*|regression|trend|distribution|"
    r"significan\w*|outliers?|forecast\w*|cluster\w*)\b|متوسط|ارتباط|انحدار|اتجاه|توزيع|تنبؤ"
)
_CAUSAL = re.compile(
    r"(?i)\b(because|causes?|caused by|affects?|leads? to|depends on|increases?|decreases?)\b"
    r"|بسبب|يسبب|يؤثر|يؤدي|يزيد|ينقص"
)
_QUESTION = re.compile(r"[?؟]\s*$")


@dataclass
class RunContext:
    """Plain data an executor receives besides the assignment."""

    reasoning: ReasoningResult | None = None
    planner: PlanningEngine | None = None
    extras: dict[str, Any] = field(default_factory=dict)


Behaviour = Callable[[Assignment, Mapping[str, AgentResult], RunContext], AgentResult]


class _B:
    """Small builder that numbers findings and keeps output references consistent."""

    def __init__(self, a: Assignment) -> None:
        self.a = a
        self.findings: list[Finding] = []
        self.outputs: dict[str, list[str]] = {}

    def add(self, output: str | None, kind: str, statement: str, **kw: Any) -> str:
        fid = f"F{len(self.findings) + 1}"
        kw.setdefault("epistemic", "rule_derived")
        kw.setdefault("confidence", "unknown")
        self.findings.append(Finding(id=fid, kind=kind, statement=statement[:2000], **kw))
        if output is not None:
            self.outputs.setdefault(output, []).append(fid)
        return fid

    def result(self, status: str = "completed", **kw: Any) -> AgentResult:
        missing = [o for o in self.a.required_outputs if not self.outputs.get(o)]
        if missing and status == "completed":
            status = "partial"
            kw.setdefault("uncertainties", ())
            kw["limitations"] = (
                *kw.get("limitations", ()),
                f"nothing found for required output(s): {', '.join(missing)}",
            )
        return AgentResult(
            agent_id=self.a.agent_id,
            assignment_id=self.a.assignment_id,
            status=status,
            findings=tuple(self.findings),
            outputs={k: tuple(v) for k, v in self.outputs.items()},
            executor="rules",
            **kw,
        )


def _relay_computed(b: _B, up: Mapping[str, AgentResult], output: str | None) -> int:
    """Carry upstream *computed* findings (calculations, simulations, engineering analyses)
    forward verbatim: same epistemic label, the statement with its ids and verification
    status, the original tool evidence and a link to the upstream result. Nothing is
    re-evaluated or upgraded."""
    n = 0
    for rid, r in up.items():
        for f in r.findings:
            if f.epistemic != "computed":
                continue
            b.add(
                output,
                "observation",
                f"From {r.agent_id}: {f.statement}",
                epistemic="computed",
                topic=f.topic,
                value=f.value,
                evidence=(Evidence(source_kind="agent_result", ref=rid, quote=f.id), *f.evidence)[
                    :5
                ],
            )
            n += 1
    return n


def _objective_ev(quote: str = "") -> tuple[Evidence, ...]:
    return (Evidence(source_kind="objective", ref="objective", quote=quote[:1000]),)


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENT.split(text) if s and s.strip()]


def _rep(ctx: RunContext) -> Any:
    return ctx.reasoning.problem if ctx.reasoning is not None else None


def _memories(b: _B, output: str | None = None) -> int:
    for m in b.a.context.memories:
        b.add(
            output,
            "observation",
            f"Stored memory ({m.category}/{m.kind}, {m.epistemic}): {m.content}",
            epistemic="memory",
            evidence=(Evidence(source_kind="memory", ref=m.id, quote=m.content[:1000]),),
        )
    return len(b.a.context.memories)


RULES_LIMIT = "rule-based structural analysis only; no model was used"


def research(a: Assignment, up: Mapping[str, AgentResult], ctx: RunContext) -> AgentResult:
    b = _B(a)
    rep = _rep(ctx)
    questions = [s for s in _sentences(a.objective) if _QUESTION.search(s)]
    if rep is not None:
        questions += [i.text for i in rep.unknown_information]
    if not questions:
        questions = [a.objective[:500]]
    for q in dict.fromkeys(questions):
        b.add("research_questions", "question", q, evidence=_objective_ev(q))
    n = _memories(b, "evidence")
    for rid, r in up.items():
        for f in r.findings:
            if f.evidence:
                b.add(
                    "evidence",
                    "observation",
                    f"From {r.agent_id}: {f.statement}",
                    epistemic="inference" if f.epistemic == "model_claim" else f.epistemic,
                    evidence=(Evidence(source_kind="agent_result", ref=rid, quote=f.id),),
                )
    b.add(
        "source_quality",
        "evaluation",
        f"No external sources were consulted (no search tools in V0). Material used: the "
        f"objective and {n} stored memor{'y' if n == 1 else 'ies'}.",
        topic="sources_consulted",
        value="none_external",
    )
    return b.result(
        limitations=(RULES_LIMIT, "no literature or web search is available"),
        uncertainties=("claims needing sources remain unverified",),
        summary=f"{len(questions)} research question(s); no external sources consulted.",
    )


def scientific(a: Assignment, up: Mapping[str, AgentResult], ctx: RunContext) -> AgentResult:
    b = _B(a)
    rep = _rep(ctx)
    statement = rep.problem_statement if rep is not None else a.objective[:500]
    b.add(
        "problem_analysis",
        "formulation",
        f"Scientific question: {statement}",
        evidence=_objective_ev(statement),
    )
    for q in rep.unknown_information if rep is not None else []:
        b.add("problem_analysis", "question", q.text, evidence=_objective_ev(q.text))
    hyps = [h.statement for h in ctx.reasoning.hypotheses] if ctx.reasoning else []
    hyps += [s for s in _sentences(a.objective) if _CAUSAL.search(s) and not _QUESTION.search(s)]
    for h in dict.fromkeys(hyps):
        b.add("hypotheses", "hypothesis", h, epistemic="hypothesis", evidence=_objective_ev(h))
    support = [
        Evidence(source_kind="agent_result", ref=rid, quote=f.id)
        for rid, r in up.items()
        for f in r.findings
        if f.kind == "question"
    ]
    if not hyps:
        b.add(
            "hypotheses",
            "question",
            "No testable hypothesis is stated; one must be formulated before evaluation.",
            evidence=tuple(support[:5]) or _objective_ev(),
        )
    return b.result(
        limitations=(RULES_LIMIT, "no scientific evaluation was performed"),
        uncertainties=("hypotheses are untested",),
        summary=f"{len(set(hyps))} hypothesis(es) framed; none evaluated.",
    )


def mathematics(a: Assignment, up: Mapping[str, AgentResult], ctx: RunContext) -> AgentResult:
    b = _B(a)
    rep = _rep(ctx)
    exprs = list(rep.expressions) if rep is not None else []
    for e in exprs:
        b.add(
            "formulation",
            "formulation",
            f"Expression to analyse: {e}",
            epistemic="user_stated",
            evidence=_objective_ev(e),
        )
    for c in rep.constraints if rep is not None else []:
        if c.value is not None:
            b.add(
                "formulation",
                "constraint",
                c.text,
                topic=c.subject,
                value=str(c.value),
                epistemic="user_stated",
                evidence=_objective_ev(c.text),
            )
    needs: list[str] = []
    joined = " ".join(exprs) + " " + a.objective
    if re.search(r"∫|\\int|integral|تكامل", joined, re.I):
        needs.append("symbolic or numeric integration")
    if re.search(r"d/d\w|derivative|مشتق|∂", joined, re.I):
        needs.append("differentiation")
    if re.search(r"=", " ".join(exprs)):
        needs.append("equation solving (symbolic first, numeric if no closed form)")
    if re.search(r"prove|proof|برهن|اثبت|أثبت", a.objective, re.I):
        needs.append("a formal proof")
    if not needs:
        needs.append("a precise formulation before any computation")
    for n in needs:
        b.add("computational_requirements", "requirement", f"Requires {n}.")
    if not exprs:
        b.add(
            "formulation",
            "question",
            "No explicit expression was given; the quantity to compute must be stated.",
            evidence=_objective_ev(),
        )
    return b.result(
        limitations=(RULES_LIMIT, "nothing was solved or computed (no sandbox in V0)"),
        summary=f"{len(exprs)} expression(s); {len(needs)} computational requirement(s).",
    )


def engineering(a: Assignment, up: Mapping[str, AgentResult], ctx: RunContext) -> AgentResult:
    b = _B(a)
    rep = _rep(ctx)
    constraints = list(rep.constraints) if rep is not None else []
    for c in constraints:
        b.add(
            "requirements",
            "constraint" if c.value is not None else "requirement",
            c.text,
            topic=c.subject,
            value=None if c.value is None else f"{c.value:g}{c.unit or ''}",
            epistemic="user_stated",
            evidence=_objective_ev(c.text),
        )
    if not constraints:
        b.add(
            "requirements",
            "question",
            "No quantified requirement or constraint was "
            "stated; acceptance criteria must be defined.",
            evidence=_objective_ev(),
        )
    options = list(rep.options) if rep is not None else []
    for o in options:
        b.add(
            "design_evaluation",
            "evaluation",
            f"Option '{o}' must be assessed against {len(constraints)} constraint(s); "
            "not yet assessed.",
            evidence=_objective_ev(o),
        )
    for rid, r in up.items():
        for f in r.findings:
            if f.kind in ("requirement", "formulation", "constraint"):
                b.add(
                    "design_evaluation",
                    "observation",
                    f"Input from {r.agent_id}: {f.statement}",
                    epistemic=f.epistemic,
                    topic=f.topic,
                    value=f.value,
                    evidence=(Evidence(source_kind="agent_result", ref=rid, quote=f.id),),
                )
    _relay_computed(b, up, "design_evaluation")
    if not b.outputs.get("design_evaluation"):
        b.add(
            "design_evaluation",
            "evaluation",
            "Evaluation criteria: each stated constraint; no design option was given.",
        )
    return b.result(
        limitations=(RULES_LIMIT, "designs were not simulated or analysed numerically"),
        summary=f"{len(constraints)} constraint(s), {len(options)} option(s).",
    )


def programming(a: Assignment, up: Mapping[str, AgentResult], ctx: RunContext) -> AgentResult:
    b = _B(a)
    files = list(dict.fromkeys(_PATH.findall(a.objective)))
    langs = sorted({m.lower() for m in _LANGS.findall(a.objective)})
    errors = [s for s in _sentences(a.objective) if _ERROR.search(s)]
    for f in files:
        b.add(
            "code_analysis",
            "observation",
            f"File mentioned: {f}",
            epistemic="user_stated",
            evidence=_objective_ev(f),
        )
    for l_ in langs:
        b.add(
            "code_analysis",
            "observation",
            f"Technology mentioned: {l_}",
            epistemic="user_stated",
            evidence=_objective_ev(l_),
        )
    for e in errors:
        b.add("code_analysis", "issue", e, epistemic="user_stated", evidence=_objective_ev(e))
    if not (files or langs or errors):
        b.add(
            "code_analysis",
            "question",
            "No file, component or error was named; the code location must be identified.",
            evidence=_objective_ev(),
        )
    steps = (["Reproduce the failure with a minimal test"] if errors else []) + [
        "Locate the code responsible" + (f" (start with {files[0]})" if files else ""),
        "Make the smallest change that satisfies the objective",
        "Run the existing test suite and add a regression test",
    ]
    for s in steps:
        b.add("implementation_plan", "recommendation", s)
    relayed = _relay_computed(b, up, "code_analysis")
    b.add(
        "test_proposals",
        "recommendation",
        "Add a test that fails before the change and passes after it.",
    )
    return b.result(
        proposals=(
            Proposal(description="Read the named files", requires_permission="fs.read"),
            Proposal(description="Run the test suite", requires_permission="proc.exec"),
        ),
        limitations=(
            RULES_LIMIT,
            "files are read only through Guardian-checked programming tools; nothing is "
            "executed, reproduced or written (patches are proposals; applying one is the "
            "user's action)",
        ),
        summary=f"{len(files)} file(s), {len(errors)} error statement(s); "
        f"{len(steps)} proposed step(s)"
        + (f"; {relayed} upstream computed finding(s)." if relayed else "."),
    )


def data_analysis(a: Assignment, up: Mapping[str, AgentResult], ctx: RunContext) -> AgentResult:
    b = _B(a)
    data = sorted(
        {m.lower() for m in _DATA.findall(a.objective) if m}
        | ({"بيانات"} if "بيانات" in a.objective else set())
    )
    stats = sorted({m.lower() for m in _STATS.findall(a.objective) if m})
    for d in data:
        b.add(
            "dataset_understanding",
            "observation",
            f"Data mentioned: {d}",
            epistemic="user_stated",
            evidence=_objective_ev(d),
        )
    if not data:
        b.add(
            "dataset_understanding",
            "question",
            "No dataset was identified; the data source, its variables and size must be provided.",
            evidence=_objective_ev(),
        )
    for s in stats:
        b.add(
            "analysis_requirements",
            "requirement",
            f"Analysis requested: {s}",
            epistemic="user_stated",
            evidence=_objective_ev(s),
        )
    if not stats:
        b.add(
            "analysis_requirements",
            "requirement",
            "Descriptive statistics first (counts, central tendency, spread, missing values).",
        )
    return b.result(
        limitations=(RULES_LIMIT, "no data was loaded; no pattern was computed"),
        summary=f"{len(data)} data source mention(s), {len(stats)} requested analysis(es).",
    )


def planning(a: Assignment, up: Mapping[str, AgentResult], ctx: RunContext) -> AgentResult:
    b = _B(a)
    if ctx.planner is None or ctx.reasoning is None:
        b.add("plan", "issue", "The Planning Engine needs a reasoning result; none was given.")
        _relay_computed(b, up, None)
        return b.result("partial", limitations=("planning engine unavailable for this run",))
    drafted = ctx.planner.draft(ctx.reasoning, roles=ctx.planner.roles(a.privacy))
    plan = drafted.plan
    lines = [
        f"{t.id} {t.title}" + (f" (after {', '.join(t.depends_on)})" if t.depends_on else "")
        for t in plan.tasks
    ]
    b.add(
        "plan",
        "plan",
        "Proposed plan: " + "; ".join(lines),
        evidence=(Evidence(source_kind="plan", ref=plan.digest()[:16]),),
    )
    for rid, r in up.items():
        if r.status in ("completed", "partial"):
            b.add(
                None,
                "observation",
                f"Considered results of {r.agent_id}",
                evidence=(Evidence(source_kind="agent_result", ref=rid),),
            )
    _relay_computed(b, up, None)  # computed results keep their ids and verification status
    return b.result(
        artifacts={
            "plan": plan.model_dump(mode="json"),
            "plan_digest": plan.digest(),
            "plan_valid": drafted.validation.valid,
        },
        limitations=(
            "plans are proposals; nothing is executed",
            f"strategy {drafted.strategy.id} ({drafted.strategy.status})",
        ),
        summary=f"Plan proposal with {len(plan.tasks)} task(s).",
    )


BEHAVIOURS: dict[str, Behaviour] = {
    "research": research,
    "scientific": scientific,
    "mathematics": mathematics,
    "engineering": engineering,
    "programming": programming,
    "data_analysis": data_analysis,
    "planning": planning,
}

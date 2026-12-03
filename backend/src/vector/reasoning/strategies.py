"""Reasoning strategies: an extensible interface with an honest implementation status.

* ``implemented``: the strategy has its own deterministic checks that run on every analysis
  and its own instructions to the model, and is covered by tests.
* ``partial``: some deterministic support exists; ``missing`` lists what does not.
* ``planned``: the interface entry exists so the registry is complete; it is never selected
  and nothing claims to perform it.

A strategy never answers the problem itself. It contributes model instructions and checks
the model's structured output (``check``), producing findings.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from vector.reasoning.mathcheck import check_claims
from vector.reasoning.schemas import (
    Constraint,
    Contradiction,
    Finding,
    ProblemRepresentation,
    ReasoningResult,
    StrategyStatus,
)
from vector.reasoning.text import squash

CERTAINTY = (
    "proves",
    "proven",
    "definitely",
    "certainly",
    "undoubtedly",
    "established fact",
    "it is a fact",
    "guaranteed",
    "beyond doubt",
    "يثبت",
    "مثبت",
    "مؤكد",
    "بالتأكيد",
    "قطعا",
    "قطعًا",
    "بلا شك",
    "حقيقة علمية",
)


class ReasoningStrategy(Protocol):
    id: str
    status: StrategyStatus
    description: str
    implemented: tuple[str, ...]
    missing: tuple[str, ...]

    def guidance(self) -> str: ...
    def check(self, rep: ProblemRepresentation, result: ReasoningResult) -> list[Finding]: ...


@dataclass(frozen=True)
class BaseStrategy:
    id: str
    status: StrategyStatus
    description: str
    implemented: tuple[str, ...] = ()
    missing: tuple[str, ...] = ()
    instructions: str = ""

    def guidance(self) -> str:
        return self.instructions

    def check(self, rep: ProblemRepresentation, result: ReasoningResult) -> list[Finding]:
        return []

    def info(self) -> dict[str, object]:
        return {
            "id": self.id,
            "status": self.status,
            "description": self.description,
            "implemented": list(self.implemented),
            "missing": list(self.missing),
        }


def _f(check: str, ok: bool, detail: str, *, fail: bool = False) -> Finding:
    return Finding(
        check=check, status="passed" if ok else "failed" if fail else "warning", detail=detail
    )


@dataclass(frozen=True)
class Analytical(BaseStrategy):
    def check(self, rep: ProblemRepresentation, result: ReasoningResult) -> list[Finding]:
        rule_ids = {s.id for s in rep.subproblems}
        kept = {s.id for s in result.subproblems}
        dropped = sorted(rule_ids - kept, key=lambda i: int(i[1:]) if i[1:].isdigit() else 0)
        return [
            _f(
                "analytical.subproblems_kept",
                not dropped,
                "every rule-derived subproblem was addressed"
                if not dropped
                else f"the model dropped subproblem(s) {', '.join(dropped)}",
            )
        ]


@dataclass(frozen=True)
class Comparative(BaseStrategy):
    def check(self, rep: ProblemRepresentation, result: ReasoningResult) -> list[Finding]:
        out = []
        names = " | ".join(squash(a.name + " " + a.description) for a in result.approaches)
        missing = [o for o in rep.options if squash(o) not in names]
        out.append(
            _f(
                "comparative.options_covered",
                not missing,
                "every option in the request was assessed"
                if not missing
                else "not assessed: " + "; ".join(missing),
            )
        )
        need = 2 if len(rep.options) >= 2 else 1
        out.append(
            _f(
                "comparative.alternatives",
                len(result.approaches) >= need,
                f"{len(result.approaches)} candidate approach(es) (need {need})",
            )
        )
        thin = [a.id for a in result.approaches if not a.pros or not a.cons]
        out.append(
            _f(
                "comparative.pros_and_cons",
                not thin,
                "every approach lists pros and cons"
                if not thin
                else f"missing pros or cons: {', '.join(thin)}",
            )
        )
        return out


@dataclass(frozen=True)
class ConstraintBased(BaseStrategy):
    def check(self, rep: ProblemRepresentation, result: ReasoningResult) -> list[Finding]:
        out = []
        hard = [c.id for c in rep.constraints if c.hard]
        for a in result.approaches:
            unassessed = [c for c in hard if c not in a.satisfies and c not in a.violates]
            if unassessed:
                out.append(
                    _f(
                        "constraints.assessed",
                        False,
                        f"{a.id} does not say whether it meets {', '.join(unassessed)}",
                    )
                )
        sel = next((a for a in result.approaches if a.id == result.selected_approach), None)
        if sel is not None:
            broken = [c for c in sel.violates if c in hard]
            if broken and not rep.contradictions:
                out.append(
                    _f(
                        "constraints.selected_satisfies_hard",
                        False,
                        f"the selected approach {sel.id} violates hard constraint(s) "
                        f"{', '.join(broken)}",
                    )
                )
            elif broken:
                out.append(
                    _f(
                        "constraints.selected_satisfies_hard",
                        False,
                        f"{sel.id} violates {', '.join(broken)}; the constraints contradict each "
                        "other, so no approach can satisfy all of them",
                    )
                )
        if not out and hard:
            out.append(
                _f("constraints.assessed", True, f"all {len(hard)} hard constraint(s) assessed")
            )
        return out


@dataclass(frozen=True)
class Mathematical(BaseStrategy):
    def check(self, rep: ProblemRepresentation, result: ReasoningResult) -> list[Finding]:
        texts = [result.conclusion or "", result.rationale or ""] + [
            i.text for i in result.inferences
        ]
        claims = [c for t in texts for c in check_claims(t)]
        if not claims:
            return [
                Finding(
                    check="math.arithmetic",
                    status="passed",
                    detail="no arithmetic claims of the form 'a op b = c' to check",
                )
            ]
        wrong = [c for c in claims if not c[2]]
        return [
            _f(
                "math.arithmetic",
                not wrong,
                f"{len(claims)} arithmetic claim(s) recomputed exactly; all correct"
                if not wrong
                else "; ".join(f"{e} = {s} is wrong (computed {v})" for e, s, _, v in wrong),
                fail=True,
            )
        ]


@dataclass(frozen=True)
class ScientificHypothesis(BaseStrategy):
    def check(self, rep: ProblemRepresentation, result: ReasoningResult) -> list[Finding]:
        out = [
            _f(
                "science.hypotheses_present",
                bool(result.hypotheses),
                f"{len(result.hypotheses)} hypothesis/hypotheses stated",
            )
        ]
        untestable = [h.id for h in result.hypotheses if not h.prediction or not h.test]
        out.append(
            _f(
                "science.testable",
                not untestable,
                "every hypothesis has a prediction and a test"
                if not untestable
                else f"no prediction or test for {', '.join(untestable)}",
            )
        )
        return out


@dataclass(frozen=True)
class Causal(BaseStrategy):
    def check(self, rep: ProblemRepresentation, result: ReasoningResult) -> list[Finding]:
        untested = [h.id for h in result.hypotheses if not h.test]
        return [
            _f(
                "causal.candidate_causes",
                bool(result.hypotheses),
                f"{len(result.hypotheses)} candidate cause(s), each a hypothesis",
            ),
            _f(
                "causal.tests",
                bool(result.hypotheses) and not untested,
                "every candidate cause has a distinguishing test"
                if result.hypotheses and not untested
                else f"no test for {', '.join(untested) or 'any cause'}",
            ),
        ]


REGISTRY: dict[str, BaseStrategy] = {
    s.id: s
    for s in (
        Analytical(
            "analytical",
            "implemented",
            "Decompose into subproblems, order them by dependency, resolve and synthesise.",
            (
                "rule decomposition (enumerations, questions, options, class templates)",
                "dependency ordering with cycle detection",
                "check that no subproblem was dropped",
            ),
            (),
            "Keep every given subproblem id; you may add subproblems (ids M1, M2, ...) with "
            "depends_on referring to existing ids only.",
        ),
        Comparative(
            "comparative",
            "implemented",
            "Assess every option against the same criteria and constraints, then select.",
            (
                "option extraction (between/or/vs/أم/أو/بين, 'Option X:' lines)",
                "checks: every option assessed, at least two alternatives, pros and cons present",
            ),
            ("criteria weighting is not computed; it is left to the model and the user",),
            "Give one approach per option named in the request, each with pros and cons, and "
            "assess each against every constraint id.",
        ),
        ConstraintBased(
            "constraint_based",
            "implemented",
            "Extract hard and soft constraints, detect contradictions, eliminate violators.",
            (
                "numeric bounds with units (time, data, mass, length, power, %, currencies)",
                "Arabic-Indic digits",
                "must / must-not conflicts",
                "interval contradiction checks",
                "checks: each approach assessed per hard constraint; selection respects them",
            ),
            ("no general constraint solver; non-numeric constraints are compared by wording only",),
            "For every approach list the constraint ids it satisfies and violates. Never select "
            "an approach that violates a hard constraint unless the constraints contradict each "
            "other; then say so.",
        ),
        Mathematical(
            "mathematical",
            "partial",
            "Formalise, solve, check.",
            (
                "expressions preserved verbatim",
                "exact recomputation of arithmetic claims 'a op b = c' (fractions, no eval)",
            ),
            ("no symbolic algebra, calculus or proof checking", "no unit-aware computation"),
            "Show the key steps as short inferences. Write arithmetic results as 'expression = "
            "value' so they can be recomputed. Keep the user's notation and units.",
        ),
        ScientificHypothesis(
            "scientific_hypothesis",
            "partial",
            "Treat claims as hypotheses with predictions, tests and evidence requirements.",
            (
                "every hypothesis is labelled hypothesis (cannot be marked established)",
                "checks: predictions and tests present",
                "certainty-language warning",
            ),
            ("no literature or data retrieval", "no statistical evaluation of evidence"),
            "Every hypothesis needs a falsifiable prediction and a test. Do not call any "
            "hypothesis proven or established; without supplied data, evidence is unknown.",
        ),
        Causal(
            "causal",
            "partial",
            "Candidate causes as hypotheses, each with a distinguishing test.",
            ("checks: candidate causes present, each with a test",),
            ("no causal-graph inference", "no access to logs or measurements"),
            "List candidate causes as hypotheses ordered by plausibility given the observations, "
            "each with a test that separates it from the others.",
        ),
        BaseStrategy(
            "deductive",
            "planned",
            "Formal deduction from stated premises with validity checking.",
            (),
            ("not implemented: no logic representation or validity checker",),
        ),
        BaseStrategy(
            "inductive",
            "planned",
            "Generalisation from examples with evidence strength.",
            (),
            ("not implemented: no data ingestion or statistical support",),
        ),
        BaseStrategy(
            "abductive",
            "planned",
            "Inference to the best explanation with explicit scoring of explanations.",
            (),
            (
                "not implemented: candidate causes are generated by the model but not scored "
                "by a dedicated abductive procedure",
            ),
        ),
    )
}

_BY_CLASS = {
    "decision": "comparative",
    "comparison": "comparative",
    "design_constraint": "constraint_based",
    "mathematical": "mathematical",
    "scientific_hypothesis": "scientific_hypothesis",
    "causal": "causal",
}


def select_strategy(
    cls: str,
    secondary: Sequence[str],
    options: Sequence[str],
    constraints: Sequence[Constraint],
    contradictions: Sequence[Contradiction],
) -> BaseStrategy:
    sid = _BY_CLASS.get(cls, "analytical")
    if sid == "comparative" and len(options) < 2 and constraints:
        sid = "constraint_based"
    return REGISTRY[sid]


def applied_strategies(rep: ProblemRepresentation, primary: str) -> list[BaseStrategy]:
    """The primary strategy, plus analytical always, plus constraint checks when needed."""
    ids = [primary]
    if rep.constraints and "constraint_based" not in ids:
        ids.append("constraint_based")
    if len(rep.options) >= 2 and "comparative" not in ids:
        ids.append("comparative")
    if (rep.classification.primary == "mathematical" or rep.expressions) and (
        "mathematical" not in ids
    ):
        ids.append("mathematical")
    if "analytical" not in ids:
        ids.append("analytical")
    return [REGISTRY[i] for i in ids if REGISTRY[i].status != "planned"]


def catalogue() -> list[dict[str, object]]:
    return [s.info() for s in REGISTRY.values()]

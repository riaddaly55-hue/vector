"""Stages 6-11: the model's structured analysis, validated and checked by rules.

The model is asked for one JSON object. It is accepted only if it parses, matches the schema
and every reference resolves (approach ids, constraint ids, subproblem ids, no dependency
cycle). One repair request is allowed; after that the analysis fails and nothing is invented
in its place.

After validation the rules, not the model, decide what each statement is:
* a "known" item is a fact only if its quote is found in the request or supplied context;
  otherwise it is kept as an unverified model claim;
* hypotheses are always hypotheses;
* contradictions, missing information and failed checks lower the confidence, which is the
  lower of the model's own rating and the rule rating, with the reasons listed.
"""

from __future__ import annotations

import json
import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from vector.reasoning.schemas import (
    Approach,
    Confidence,
    Finding,
    Hypothesis,
    Item,
    Level,
    ModelUse,
    ProblemRepresentation,
    ReasoningResult,
    RecommendedAction,
    StageRecord,
    Subproblem,
    Uncertainty,
)
from vector.reasoning.strategies import CERTAINTY, applied_strategies
from vector.reasoning.structure import order_subproblems
from vector.reasoning.text import contains_quote, squash, template_language

LIMITS = {
    "en": (
        "Facts are what the request stated; they were not checked against the outside world.",
        "The analysis was produced by a language model and checked by rules for structure, "
        "consistency with the stated constraints and labelling; its correctness is not proven.",
    ),
    "ar": (
        "الحقائق هي ما ورد في الطلب؛ ولم يُتحقق منها مقابل العالم الخارجي.",
        "أنتج هذا التحليلَ نموذجٌ لغوي، وفحصته القواعد من حيث البنية والاتساق مع القيود "
        "المذكورة وتصنيف العبارات؛ ولم تثبت صحته.",
    ),
}

_S = Field(min_length=1, max_length=2000)
_L = 30


class _In(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


class MKnown(_In):
    text: str = _S
    quote: str | None = Field(default=None, max_length=2000)


class MInference(_In):
    text: str = _S
    based_on: list[str] = Field(default_factory=list, max_length=_L)


class MAssumption(_In):
    text: str = _S
    why: str | None = Field(default=None, max_length=2000)


class MSub(_In):
    id: str = Field(min_length=1, max_length=16)
    text: str = _S
    depends_on: list[str] = Field(default_factory=list, max_length=_L)


class MHyp(_In):
    id: str = Field(min_length=1, max_length=16)
    statement: str = _S
    prediction: str | None = Field(default=None, max_length=2000)
    test: str | None = Field(default=None, max_length=2000)


class MApproach(_In):
    id: str = Field(min_length=1, max_length=16)
    name: str = Field(min_length=1, max_length=300)
    description: str = Field(default="", max_length=2000)
    pros: list[str] = Field(default_factory=list, max_length=_L)
    cons: list[str] = Field(default_factory=list, max_length=_L)
    satisfies: list[str] = Field(default_factory=list, max_length=_L)
    violates: list[str] = Field(default_factory=list, max_length=_L)
    evidence_needed: list[str] = Field(default_factory=list, max_length=_L)


class MUnc(_In):
    text: str = _S
    impact: Level = "medium"


class MAction(_In):
    action: str = _S
    kind: str = "other"


class ModelAnalysis(_In):
    interpretation: str = _S
    subproblems: list[MSub] = Field(default_factory=list, max_length=_L)
    known: list[MKnown] = Field(default_factory=list, max_length=_L)
    inferences: list[MInference] = Field(default_factory=list, max_length=_L)
    assumptions: list[MAssumption] = Field(default_factory=list, max_length=_L)
    unknowns: list[str] = Field(default_factory=list, max_length=_L)
    hypotheses: list[MHyp] = Field(default_factory=list, max_length=_L)
    approaches: list[MApproach] = Field(default_factory=list, max_length=_L)
    selected_approach: str | None = Field(default=None, max_length=16)
    rationale: str = Field(default="", max_length=4000)
    conclusion: str = Field(min_length=1, max_length=8000)
    uncertainties: list[MUnc] = Field(default_factory=list, max_length=_L)
    verification: list[str] = Field(default_factory=list, max_length=_L)
    confidence: Level
    confidence_reason: str = Field(default="", max_length=2000)
    recommended_actions: list[MAction] = Field(default_factory=list, max_length=_L)


SHAPE = {
    "interpretation": "one sentence: what the user is asking (do not change the question)",
    "subproblems": [{"id": "S1", "text": "...", "depends_on": []}],
    "known": [{"text": "a fact given by the user", "quote": "exact words from the request"}],
    "inferences": [{"text": "what follows", "based_on": ["S1", "C1", "..."]}],
    "assumptions": [{"text": "an assumption you had to make", "why": "..."}],
    "unknowns": ["information that is missing"],
    "hypotheses": [{"id": "H1", "statement": "...", "prediction": "...", "test": "..."}],
    "approaches": [
        {
            "id": "A1",
            "name": "...",
            "description": "...",
            "pros": ["..."],
            "cons": ["..."],
            "satisfies": ["C1"],
            "violates": [],
            "evidence_needed": ["..."],
        }
    ],
    "selected_approach": "A1 or null",
    "rationale": "short decision rationale",
    "conclusion": "the answer, stated with its conditions",
    "uncertainties": [{"text": "...", "impact": "low|medium|high"}],
    "verification": ["how the conclusion should be checked"],
    "confidence": "low|medium|high",
    "confidence_reason": "...",
    "recommended_actions": [
        {"action": "...", "kind": "tool|experiment|information|decision|other"}
    ],
}

INSTRUCTIONS = """\
You are the analysis stage of a reasoning engine. Return ONE JSON object and nothing else.
Rules:
- The user's request is given verbatim. Answer that request; do not substitute another question.
  If it is ambiguous, say so in "unknowns" and "uncertainties" instead of choosing silently.
- Give concise summaries and decision rationales. Do not write out step-by-step private reasoning.
- "known": only facts the user or the supplied context stated, each with an exact "quote".
- Anything you conclude is an inference; anything you suppose is an assumption; any proposed
  explanation or causal claim is a hypothesis. Never present a hypothesis as an established result.
- Do not invent sources, data, measurements, experiments or citations. If evidence is missing,
  say what evidence would be needed.
- Keep the given subproblem ids and constraint ids; refer only to ids that exist.
- Keep mathematical expressions, symbols, units and technical terms exactly as written.
- You cannot run tools or experiments. Put suggestions in "recommended_actions";
  nothing is executed.
- Write the text fields in {language}."""


def build_prompt(rep: ProblemRepresentation, strategy_ids: list[str], guidance: list[str]) -> str:
    given = {
        "classification": rep.classification.primary,
        "strategies": strategy_ids,
        "subproblems": [
            s.model_dump(include={"id", "text", "depends_on"}) for s in rep.subproblems
        ],
        "constraints": [
            c.model_dump(include={"id", "text", "kind", "subject", "value", "unit", "hard"})
            for c in rep.constraints
        ],
        "contradictions": [c.model_dump() for c in rep.contradictions],
        "options": rep.options,
        "unknowns_found_by_rules": [u.text for u in rep.unknown_information],
        "user_assumptions": [a.text for a in rep.assumptions],
        "expected_result": rep.expected_result,
    }
    parts = [
        "ORIGINAL REQUEST (verbatim):",
        "<<<",
        rep.original_request,
        ">>>",
        "",
        "STRUCTURE DERIVED BY RULES (JSON):",
        json.dumps(given, ensure_ascii=False, indent=1),
        "",
    ]
    if guidance:
        parts += ["STRATEGY INSTRUCTIONS:", *[f"- {g}" for g in guidance], ""]
    parts += [
        "Return only a JSON object of this shape:",
        json.dumps(SHAPE, ensure_ascii=False),
    ]
    return "\n".join(parts)


def repair_prompt(errors: list[str]) -> str:
    listed = "\n".join(f"- {e}" for e in errors[:12])
    return (
        "Your previous output could not be accepted:\n"
        f"{listed}\n"
        "Return only the corrected JSON object, with the same shape. No other text."
    )


_THINK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_FENCE = re.compile(r"```(?:json)?\s*(\{.*\})\s*```", re.DOTALL)


def parse(raw: str) -> tuple[ModelAnalysis | None, list[str]]:
    text = _THINK.sub("", raw).strip()
    m = _FENCE.search(text)
    if m:
        text = m.group(1)
    else:
        a, b = text.find("{"), text.rfind("}")
        if a < 0 or b <= a:
            return None, ["no JSON object found in the output"]
        text = text[a : b + 1]
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        return None, [f"invalid JSON: {exc.msg} at line {exc.lineno} column {exc.colno}"]
    if not isinstance(data, dict):
        return None, ["the output is not a JSON object"]
    try:
        return ModelAnalysis.model_validate(data), []
    except ValidationError as exc:
        return None, [
            f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()[:12]
        ]


def references(a: ModelAnalysis, rep: ProblemRepresentation) -> list[str]:
    errors: list[str] = []
    cids = {c.id for c in rep.constraints}
    aids = [x.id for x in a.approaches]
    hids = [h.id for h in a.hypotheses]
    for kind, ids in (("approach", aids), ("hypothesis", hids)):
        dup = sorted({i for i in ids if ids.count(i) > 1})
        if dup:
            errors.append(f"duplicate {kind} id(s): {', '.join(dup)}")
    if a.selected_approach is not None and a.selected_approach not in aids:
        errors.append(f"selected_approach {a.selected_approach!r} is not an approach id")
    for x in a.approaches:
        bad = [c for c in [*x.satisfies, *x.violates] if c not in cids]
        if bad:
            errors.append(f"approach {x.id} refers to unknown constraint id(s) {', '.join(bad)}")
        both = set(x.satisfies) & set(x.violates)
        if both:
            errors.append(f"approach {x.id} both satisfies and violates {', '.join(sorted(both))}")
    subs = merged_subproblems(rep, a)
    _, problems = order_subproblems(subs)
    errors += problems
    return errors


def merged_subproblems(rep: ProblemRepresentation, a: ModelAnalysis) -> list[Subproblem]:
    """Rule subproblems keep their wording; the model may add new ones."""
    out = list(rep.subproblems)
    known = {s.id for s in out}
    for s in a.subproblems:
        if s.id in known:
            continue
        known.add(s.id)
        out.append(
            Subproblem(id=s.id, text=s.text, depends_on=s.depends_on, basis="model_inference")
        )
    return out


_RANK = {"low": 0, "medium": 1, "high": 2}


def _lower(a: Level, b: Level) -> Level:
    return a if _RANK[a] <= _RANK[b] else b


def assemble(
    rep: ProblemRepresentation,
    stages: list[StageRecord],
    strategy: Any,
    a: ModelAnalysis,
    model: ModelUse,
) -> ReasoningResult:
    sources = [rep.original_request]
    sources += [i.quote or "" for i in rep.known_information if i.basis == "supplied_context"]
    facts = [i for i in rep.known_information]
    unverified: list[Item] = []
    for k in a.known:
        if k.quote and contains_quote(rep.original_request, k.quote):
            facts.append(Item(text=k.text, basis="user_statement", quote=k.quote))
        elif k.quote and any(contains_quote(s, k.quote) for s in sources[1:]):
            facts.append(Item(text=k.text, basis="supplied_context", quote=k.quote))
        else:
            unverified.append(Item(text=k.text, basis="model_claim_unverified", quote=k.quote))
    facts = _dedupe(facts)
    assumptions = [*rep.assumptions] + [
        Item(text=x.text + (f" ({x.why})" if x.why else ""), basis="model_inference")
        for x in a.assumptions
    ]
    inferences = [
        Item(
            text=x.text + (f" [based on {', '.join(x.based_on)}]" if x.based_on else ""),
            basis="model_inference",
        )
        for x in a.inferences
    ]
    hypotheses = [
        Hypothesis(id=h.id, statement=h.statement, prediction=h.prediction, test=h.test)
        for h in a.hypotheses
    ]
    approaches = [
        Approach(
            id=x.id,
            name=x.name,
            description=x.description,
            strategy=strategy.id,
            pros=x.pros,
            cons=x.cons,
            satisfies=x.satisfies,
            violates=x.violates,
            evidence_needed=x.evidence_needed,
        )
        for x in a.approaches
    ]
    uncertainties = (
        [
            Uncertainty(text=c.explanation, impact="high", basis="rule_derived")
            for c in rep.contradictions
        ]
        + [
            Uncertainty(text=u.text, impact="medium", basis="rule_derived")
            for u in rep.unknown_information
            if u.quote is None  # questions themselves are not uncertainties
        ]
        + [
            Uncertainty(text=u.text, impact=u.impact, basis="model_inference")
            for u in a.uncertainties
        ]
    )
    uncertainties += [
        Uncertainty(text=u, impact="medium", basis="model_inference")
        for u in a.unknowns
        if squash(u) not in {squash(x.text) for x in uncertainties}
    ]
    verification = list(dict.fromkeys([*rep.verification_requirements, *a.verification]))
    actions = [
        RecommendedAction(
            action=x.action,
            kind=x.kind if x.kind in ("tool", "experiment", "information", "decision") else "other",
        )
        for x in a.recommended_actions
    ]
    result = ReasoningResult(
        status="completed",
        problem=rep,
        strategy={},
        stages=list(stages),
        problem_summary=rep.user_objective,
        analysis_summary=a.interpretation,
        facts=facts,
        assumptions=assumptions,
        inferences=inferences,
        unverified_claims=unverified,
        hypotheses=hypotheses,
        subproblems=merged_subproblems(rep, a),
        approaches=approaches,
        selected_approach=a.selected_approach,
        rationale=a.rationale or None,
        conclusion=a.conclusion,
        uncertainties=uncertainties,
        verification_requirements=verification,
        recommended_actions=actions,
        model=model,
        limitations=list(
            LIMITS["ar" if template_language(rep.original_request, rep.language) == "ar" else "en"]
        ),
    )
    applied = applied_strategies(rep, strategy.id)
    findings: list[Finding] = []
    for s in applied:
        findings += s.check(rep, result)
    findings += _certainty(rep, result)
    result.findings = findings
    result.strategy = {
        "primary": strategy.id,
        "status": strategy.status,
        "applied": [{"id": s.id, "status": s.status} for s in applied],
    }
    result.confidence = _confidence(rep, result, a)
    result.stages += _model_stages(rep, result)
    return result


def _dedupe(items: list[Item]) -> list[Item]:
    seen: set[str] = set()
    out = []
    for i in items:
        k = squash(i.text)
        if k not in seen:
            seen.add(k)
            out.append(i)
    return out


def _certainty(rep: ProblemRepresentation, r: ReasoningResult) -> list[Finding]:
    hyp = bool(r.hypotheses) or rep.classification.primary in ("scientific_hypothesis", "causal")
    if not hyp:
        return []
    text = squash(" ".join([r.conclusion or "", r.rationale or ""]))
    hits = [w for w in CERTAINTY if squash(w) in text]
    return [
        Finding(
            check="hypotheses.not_presented_as_established",
            status="warning" if hits else "passed",
            detail=(
                "the conclusion uses certainty language (" + ", ".join(hits) + ") about "
                "untested hypotheses; treat it as a hypothesis"
            )
            if hits
            else "hypotheses are labelled as hypotheses and the conclusion does not claim proof",
        )
    ]


def _confidence(rep: ProblemRepresentation, r: ReasoningResult, a: ModelAnalysis) -> Confidence:
    rule: Level = "high"
    factors: list[str] = []

    def cap(level: Level, why: str) -> None:
        nonlocal rule
        rule = _lower(rule, level)
        factors.append(f"{why} (≤ {level})")

    if rep.contradictions:
        cap("low", f"{len(rep.contradictions)} contradiction(s) between stated constraints")
    if any(f.status == "failed" for f in r.findings):
        cap("low", "a deterministic check failed")
    if any(
        f.check == "constraints.selected_satisfies_hard" and f.status != "passed"
        for f in r.findings
    ):
        cap("low", "the selected approach violates a hard constraint")
    if r.unverified_claims:
        cap("medium", f"{len(r.unverified_claims)} model claim(s) not found in the request")
    gaps = [u for u in rep.unknown_information if u.quote is None]
    if gaps:
        cap("medium", f"{len(gaps)} piece(s) of information missing")
    if r.hypotheses or rep.classification.primary in ("scientific_hypothesis", "causal"):
        cap("medium", "the conclusion rests on untested hypotheses")
    if any(f.status == "warning" for f in r.findings):
        cap("medium", "rule checks raised warnings")
    if r.approaches and r.selected_approach is None:
        cap("medium", "no approach was selected")
    if not factors:
        factors.append("no rule found a reason to lower confidence")
    level = _lower(rule, a.confidence)
    expl = (
        f"Model rated {a.confidence}"
        + (f" ({a.confidence_reason})" if a.confidence_reason else "")
        + f"; rules allow at most {rule}: "
        + "; ".join(factors)
        + f". Final: {level} (the lower of the two)."
    )
    return Confidence(
        level=level, model_level=a.confidence, rule_level=rule, factors=factors, explanation=expl
    )


def _model_stages(rep: ProblemRepresentation, r: ReasoningResult) -> list[StageRecord]:
    m = "model_checked_by_rules"
    needs_h = rep.classification.primary in ("causal", "scientific_hypothesis")
    by = {f.check.split(".")[0] for f in r.findings}
    return [
        StageRecord(
            index=6,
            name="hypothesis_generation",
            status="completed" if r.hypotheses or needs_h else "skipped",
            method=m,
            summary=f"{len(r.hypotheses)} hypothesis/hypotheses (all labelled hypothesis)"
            if r.hypotheses or needs_h
            else f"not needed for a {rep.classification.primary} problem; none proposed",
            output={"hypotheses": [h.model_dump() for h in r.hypotheses]},
        ),
        StageRecord(
            index=7,
            name="approach_evaluation",
            status="completed",
            method=m,
            summary=f"{len(r.approaches)} candidate approach(es) evaluated"
            + ("; constraint checks applied" if "constraints" in by else ""),
            output={"approaches": [x.model_dump() for x in r.approaches]},
        ),
        StageRecord(
            index=8,
            name="uncertainty_identification",
            status="completed",
            method=m,
            summary=f"{len(r.uncertainties)} uncertainty/uncertainties; "
            f"{len(r.unverified_claims)} unverified claim(s)",
            output={
                "uncertainties": [u.model_dump() for u in r.uncertainties],
                "unverified_claims": [u.model_dump() for u in r.unverified_claims],
            },
        ),
        StageRecord(
            index=9,
            name="approach_selection",
            status="completed",
            method=m,
            summary=f"selected {r.selected_approach}"
            if r.selected_approach
            else "no approach selected",
            output={"selected_approach": r.selected_approach, "rationale": r.rationale},
        ),
        StageRecord(
            index=10,
            name="conclusion",
            status="completed",
            method=m,
            summary=f"confidence {r.confidence.level if r.confidence else '-'}",
            output={
                "conclusion": r.conclusion,
                "confidence": r.confidence.model_dump() if r.confidence else None,
                "findings": [f.model_dump() for f in r.findings],
            },
        ),
        StageRecord(
            index=11,
            name="verification_criteria",
            status="completed",
            method=m,
            summary=f"{len(r.verification_requirements)} verification requirement(s)",
            output={"verification_requirements": r.verification_requirements},
        ),
    ]


MODEL_STAGES = (
    (6, "hypothesis_generation"),
    (7, "approach_evaluation"),
    (8, "uncertainty_identification"),
    (9, "approach_selection"),
    (10, "conclusion"),
    (11, "verification_criteria"),
)


def not_run(why: str, status: str = "not_run") -> list[StageRecord]:
    return [
        StageRecord(index=i, name=n, status=status, method="model", summary=why)
        for i, n in MODEL_STAGES
    ]


def dump(obj: BaseModel) -> dict[str, Any]:
    return obj.model_dump(mode="json")

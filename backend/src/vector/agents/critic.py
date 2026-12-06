"""Scientific Critic Agent behaviour (Day 18, deterministic).

It challenges what the other specialists produced instead of restating it. It reads every
upstream finding and the objective's own assertions and applies the critique rules of
``vector.discovery.critic`` plus checks on how each finding is supported:

* conclusions and evaluations: certainty and novelty wording, causal wording with no attached
  design, model claims without evidence, high confidence resting on one source;
* hypotheses: causal hypotheses need explicit causal assumptions (temporal order, no
  unmeasured confounding, no reverse causation), and a hypothesis supported only by the
  objective that stated it has no evidence yet.

Every criticism is an ``issue`` finding linked to the finding it criticises. The agent judges
how claims are supported, not whether they are true; it never upgrades or removes anything.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

from vector.agents.behaviours import _B, RULES_LIMIT, RunContext, _objective_ev, _sentences
from vector.agents.protocol import AgentResult, Assignment, Evidence, Finding
from vector.discovery.causal import ASSUMPTIONS, CAUSAL_WORDS
from vector.discovery.critic import critique_text

_ASSERTIVE_SKIP = re.compile(
    r"(?i)[?؟]\s*$|\b(whether|if|test|investigate|hypothes\w*|could|might|may|suppose)\b"
    r"|هل|اختبر|افترض|فرضي|ربما|قد "
)
_CLAIM_KINDS = ("conclusion", "evaluation", "observation", "recommendation")
_SEV = {"high": "high", "medium": "medium", "low": "low"}


def _ref(rid: str, f: Finding) -> tuple[Evidence, ...]:
    return (Evidence(source_kind="agent_result", ref=rid, quote=f.id),)


def scientific_critic(a: Assignment, up: Mapping[str, AgentResult], ctx: RunContext) -> AgentResult:
    b = _B(a)
    issues: list[tuple[str, str]] = []  # (category, severity)

    def issue(category: str, severity: str, text: str, ev: tuple[Evidence, ...]) -> None:
        issues.append((category, severity))
        b.add(
            "criticisms",
            "issue",
            f"[{category}, {severity}] {text}",
            topic=f"critique.{category}",
            value=severity,
            confidence=_SEV[severity] if severity != "low" else "low",
            evidence=ev,
        )

    examined = 0
    for rid, r in up.items():
        if r.agent_id in ("verification", a.agent_id):
            continue
        for f in r.findings:
            if f.kind == "issue":
                continue
            examined += 1
            where = f"{r.agent_id} {f.id}"
            ev = _ref(rid, f)
            if f.kind == "hypothesis" or f.epistemic == "hypothesis":
                if CAUSAL_WORDS.search(f.statement):
                    names = "; ".join(f"{i} {t}" for i, _n, t in ASSUMPTIONS[:3])
                    issue(
                        "unsupported_assumption",
                        "medium",
                        f"Causal hypothesis ({where}) rests on unstated assumptions: {names}. "
                        "Reverse causation and third variables are not excluded.",
                        ev,
                    )
                if f.evidence and all(e.source_kind == "objective" for e in f.evidence):
                    issue(
                        "missing_evidence",
                        "low",
                        f"Hypothesis ({where}) has no evidence beyond the objective that "
                        "stated it; it is untested.",
                        ev,
                    )
                continue
            if f.epistemic == "computed":
                continue  # computation status is the Verification Agent's job
            if f.kind not in _CLAIM_KINDS:
                continue
            for c in critique_text(f.statement)["criticisms"]:
                issue(c["category"], c["severity"], f"{c['message']} ({where})", ev)
            if f.epistemic in ("model_claim", "inference") and not f.evidence:
                issue(
                    "unsupported_conclusion",
                    "high" if f.kind == "conclusion" else "medium",
                    f"{f.kind.capitalize()} ({where}) is a {f.epistemic} with no evidence.",
                    ev,
                )
            if f.confidence == "high" and len(f.evidence) < 2 and f.epistemic != "user_stated":
                issue(
                    "overconfidence",
                    "medium",
                    f"High confidence on {len(f.evidence)} piece(s) of evidence ({where}).",
                    ev,
                )
    claims = [s for s in _sentences(a.objective) if not _ASSERTIVE_SKIP.search(s)]
    for s in claims[:20]:
        for c in critique_text(s)["criticisms"]:
            issue(
                c["category"],
                c["severity"],
                f"Stated in the objective: {c['message']} ('{s[:200]}')",
                _objective_ev(s),
            )
    high = sum(1 for _c, sev in issues if sev == "high")
    verdict = "serious_issues" if high else "issues_found" if issues else "no_issues_found"
    b.add(
        "assessment",
        "verdict",
        f"Critique: {verdict} ({len(issues)} criticism(s), {high} high) over {examined} "
        f"upstream finding(s) and {len(claims)} assertion(s) in the objective. "
        + (
            "No rule found a problem; this does not establish the conclusions."
            if not issues
            else "The criticised claims need the evidence or qualification named above."
        ),
        topic="critique.verdict",
        value=verdict,
        evidence=tuple(
            Evidence(source_kind="agent_result", ref=rid, quote=r.agent_id)
            for rid, r in list(up.items())[:5]
        )
        or _objective_ev(),
    )
    return b.result(
        limitations=(
            RULES_LIMIT,
            "the critique checks how claims are supported, not whether they are true",
        ),
        uncertainties=("rules can miss problems a domain expert would see",),
        summary=f"{verdict}: {len(issues)} criticism(s).",
    )

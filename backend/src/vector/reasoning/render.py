"""Deterministic text rendering of a reasoning record for the conversation.

The text is built from the validated record only. Every section is labelled with where its
content came from, and hypotheses are always shown as untested.
"""

from __future__ import annotations

from vector.reasoning.schemas import Item, ReasoningResult
from vector.reasoning.text import template_language

_H = {
    "title": ("Structured analysis", "تحليل منظم"),
    "strategy": ("Strategy", "الاستراتيجية"),
    "request": ("Your request (verbatim)", "طلبك (كما كُتب)"),
    "interp": ("Model's reading of the request", "فهم النموذج للطلب"),
    "facts": (
        "Stated in the request (not independently verified)",
        "مذكور في الطلب (لم يُتحقق منه بشكل مستقل)",
    ),
    "assume": ("Assumptions", "الافتراضات"),
    "constraints": ("Constraints", "القيود"),
    "contra": ("Contradictions found by rules", "تعارضات اكتشفتها القواعد"),
    "sub": ("Subproblems (in dependency order)", "المسائل الفرعية (حسب ترتيب الاعتماد)"),
    "infer": ("Inferences (model)", "استنتاجات (النموذج)"),
    "hyp": ("Hypotheses — untested", "فرضيات — غير مختبرة"),
    "appr": ("Candidate approaches", "الحلول المرشحة"),
    "sel": ("Selected approach", "الحل المختار"),
    "concl": ("Conclusion (model, checked by rules)", "النتيجة (من النموذج، بعد فحص القواعد)"),
    "unc": ("Uncertainties", "مواطن عدم اليقين"),
    "unver": ("Model claims not found in the request", "ادعاءات للنموذج غير موجودة في الطلب"),
    "conf": ("Confidence", "الثقة"),
    "verify": ("How to verify", "كيفية التحقق"),
    "actions": (
        "Recommended actions — not executed; each needs your authorization",
        "إجراءات مقترحة — لم تُنفذ؛ كل منها يحتاج إلى موافقتك",
    ),
    "checks": ("Rule checks", "فحوص القواعد"),
    "limits": ("Limitations", "القيود على هذا التحليل"),
    "none_sel": ("None selected", "لم يُختر أي حل"),
    "pred": ("prediction", "التنبؤ"),
    "test": ("test", "الاختبار"),
    "pros": ("pros", "مزايا"),
    "cons": ("cons", "عيوب"),
    "meets": ("meets", "يحقق"),
    "violates": ("violates", "يخالف"),
}
_BASIS = {
    "user_statement": ("stated by you", "ذكرتَه أنت"),
    "supplied_context": ("from supplied context", "من السياق المرفق"),
    "rule_derived": ("rules", "القواعد"),
    "model_inference": ("model", "النموذج"),
    "model_claim_unverified": ("model, unverified", "النموذج، غير متحقق"),
}


def render(r: ReasoningResult) -> str:
    i = 1 if template_language(r.problem.original_request, r.problem.language) == "ar" else 0

    def h(key: str) -> str:
        return _H[key][i]

    def basis(item: Item) -> str:
        return _BASIS[item.basis][i]

    p = r.problem
    out: list[str] = [
        f"{h('title')} · {h('strategy')}: {r.strategy.get('primary')} ({r.strategy.get('status')}) "
        f"· {p.classification.primary}",
        "",
        f"{h('request')}:",
        p.original_request,
    ]

    def section(key: str, lines: list[str]) -> None:
        if lines:
            out.extend(["", f"{h(key)}:", *lines])

    if r.analysis_summary:
        section("interp", [r.analysis_summary])
    section(
        "facts",
        [f"- {f.text}" for f in r.facts if f.basis in ("user_statement", "supplied_context")],
    )
    section("assume", [f"- [{basis(a)}] {a.text}" for a in r.assumptions])
    section(
        "constraints",
        [f"- {c.id} {c.kind}{'' if c.hard else ' (soft)'}: {c.text}" for c in p.constraints],
    )
    section("contra", [f"- {', '.join(c.constraints)}: {c.explanation}" for c in p.contradictions])
    subs = {s.id: s for s in r.subproblems}
    order = [x for x in p.order if x in subs] + [s for s in subs if s not in p.order]
    section(
        "sub",
        [
            f"- {sid}: {subs[sid].text}"
            + (f" ← {', '.join(subs[sid].depends_on)}" if subs[sid].depends_on else "")
            for sid in order
        ],
    )
    section("infer", [f"- {x.text}" for x in r.inferences])
    hyp: list[str] = []
    for x in r.hypotheses:
        hyp.append(f"- {x.id} (hypothesis): {x.statement}")
        if x.prediction:
            hyp.append(f"  {h('pred')}: {x.prediction}")
        if x.test:
            hyp.append(f"  {h('test')}: {x.test}")
    section("hyp", hyp)
    appr: list[str] = []
    for a in r.approaches:
        appr.append(f"- {a.id} {a.name}" + (f" — {a.description}" if a.description else ""))
        if a.pros:
            appr.append(f"  {h('pros')}: {'; '.join(a.pros)}")
        if a.cons:
            appr.append(f"  {h('cons')}: {'; '.join(a.cons)}")
        if a.satisfies:
            appr.append(f"  {h('meets')}: {', '.join(a.satisfies)}")
        if a.violates:
            appr.append(f"  {h('violates')}: {', '.join(a.violates)}")
    section("appr", appr)
    if r.conclusion is not None:
        sel = r.selected_approach or h("none_sel")
        section("sel", [sel + (f" — {r.rationale}" if r.rationale else "")])
        section("concl", [r.conclusion])
    section("unc", [f"- [{u.impact}] {u.text}" for u in r.uncertainties])
    section("unver", [f"- {u.text}" for u in r.unverified_claims])
    if r.confidence:
        section("conf", [f"{r.confidence.level} — {r.confidence.explanation}"])
    section("verify", [f"- {v}" for v in r.verification_requirements])
    section("actions", [f"- [{a.kind}] {a.action}" for a in r.recommended_actions])
    section(
        "checks",
        [f"- {f.status}: {f.check} — {f.detail}" for f in r.findings if f.status != "passed"],
    )
    section("limits", [f"- {x}" for x in r.limitations])
    return "\n".join(out)

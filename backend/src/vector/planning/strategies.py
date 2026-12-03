"""Planning strategies: an extensible interface plus a registry with honest status.

A strategy turns a ``PlanContext`` (the objective and what the Reasoning Engine found) into a
draft task graph. Templates are deterministic. They are a starting point for review, not a
claim that the work is fully specified: domain strategies whose tools do not exist yet are
``partial`` and say what is missing, and the tasks that need those tools come out blocked.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import ClassVar

from vector.planning.schemas import Level, StrategyStatus, TaskNode

Bi = tuple[str, str]  # (English, Arabic)


@dataclass
class PlanContext:
    objective: str
    language: str  # "en" or "ar" for generated text
    problem_class: str = "general_analysis"
    subproblems: list[tuple[str, str, list[str]]] = field(default_factory=list)  # id, text, deps
    options: list[str] = field(default_factory=list)
    hard_constraints: list[str] = field(default_factory=list)
    selected_approach: str | None = None
    hypotheses: list[str] = field(default_factory=list)
    verification: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Step:
    key: str
    title: Bi
    objective: Bi
    outputs: tuple[Bi, ...]
    deps: tuple[str, ...] = ()
    tools: tuple[str, ...] = ()
    caps: tuple[str, ...] = ()
    acceptance: tuple[Bi, ...] = ()
    verification: tuple[Bi, ...] = ()
    failure: tuple[Bi, ...] = ()
    risk: Level = "low"
    final: bool = False
    inputs: tuple[Bi, ...] = ()  # external inputs (not produced by another task)


def _t(b: Bi, lang: str, objective: str = "") -> str:
    return (b[1] if lang == "ar" else b[0]).replace("{objective}", objective)


def build(steps: list[Step], ctx: PlanContext, origin: str = "rules_template") -> list[TaskNode]:
    """Assign ids T1..Tn in order; inputs are the outputs of the direct dependencies plus any
    external inputs the step declares."""
    lang, obj = ctx.language, ctx.objective
    ids = {s.key: f"T{i}" for i, s in enumerate(steps, 1)}
    outs = {s.key: [_t(o, lang, obj) for o in s.outputs] for s in steps}
    tasks: list[TaskNode] = []
    for i, s in enumerate(steps, 1):
        inputs = [_t(x, lang, obj) for x in s.inputs]
        for d in s.deps:
            inputs += [o for o in outs[d] if o not in inputs]
        acceptance = [_t(a, lang, obj) for a in s.acceptance]
        verification = [_t(v, lang, obj) for v in s.verification]
        if s.final:
            label = "يلبّي القيد: " if lang == "ar" else "Satisfies the constraint: "
            acceptance += [label + c for c in ctx.hard_constraints]
            verification += [v for v in ctx.verification if v not in verification]
        tasks.append(
            TaskNode(
                id=ids[s.key],
                title=_t(s.title, lang, obj)[:300],
                objective=_t(s.objective, lang, obj)[:1000],
                rationale=_rationale(s, steps, lang),
                contributes_to="outcome" if s.final else "objective",
                inputs=inputs,
                outputs=outs[s.key],
                depends_on=[ids[d] for d in s.deps],
                required_tools=list(s.tools),
                required_model_capabilities=list(s.caps),
                risk=s.risk,
                acceptance_criteria=acceptance,
                verification=verification,
                failure_conditions=[_t(f, lang, obj) for f in s.failure],
                priority=i,
                origin=origin,
            )
        )
    return tasks


def _rationale(s: Step, steps: list[Step], lang: str) -> str:
    if s.final:
        return (
            "يسلّم النتيجة المتوقعة للهدف."
            if lang == "ar"
            else ("Delivers the expected outcome of the objective.")
        )
    users = [i for i, x in enumerate(steps, 1) if s.key in x.deps]
    ref = ", ".join(f"T{i}" for i in users)
    return f"مخرجاته مطلوبة لـ {ref}." if lang == "ar" else f"Its outputs are needed by {ref}."


# ---- interface ----------------------------------------------------------------------------


class PlanningStrategy:
    id: ClassVar[str]
    status: ClassVar[StrategyStatus]
    description: ClassVar[str]
    implemented: ClassVar[tuple[str, ...]] = ()
    missing: ClassVar[tuple[str, ...]] = ()

    def score(self, ctx: PlanContext) -> float:
        """How well the strategy fits (0 = not at all). Planned strategies never score."""
        return 0.0

    def tasks(self, ctx: PlanContext) -> list[TaskNode]:
        raise NotImplementedError(f"strategy {self.id} is not implemented")

    def info(self) -> dict[str, object]:
        return {
            "id": self.id,
            "status": self.status,
            "description": self.description,
            "implemented": list(self.implemented),
            "missing": list(self.missing),
        }


def _hits(pattern: str, text: str) -> int:
    return len(re.findall(pattern, text, re.IGNORECASE))


# shared closing step
def _deliver(deps: tuple[str, ...], outputs: tuple[Bi, ...]) -> Step:
    return Step(
        "deliver",
        ("Assemble and check the final outcome", "تجميع النتيجة النهائية والتحقق منها"),
        (
            "Combine the results into the expected outcome of: {objective}",
            "دمج النتائج في النتيجة المتوقعة لـ: {objective}",
        ),
        outputs,
        deps,
        acceptance=(
            (
                "Every task output it depends on is used or explicitly set aside",
                "استُخدم كل مخرج تعتمد عليه أو استُبعد صراحة",
            ),
        ),
        verification=(
            (
                "Check the outcome against each acceptance criterion of the plan",
                "مراجعة النتيجة مقابل كل معيار قبول في الخطة",
            ),
        ),
        failure=(
            (
                "A required input is missing or contradicts another",
                "مدخل مطلوب مفقود أو يتعارض مع غيره",
            ),
        ),
        final=True,
    )


_OUTCOME: Bi = ("final outcome", "النتيجة النهائية")


class Sequential(PlanningStrategy):
    id = "sequential"
    status = "implemented"
    description = "Ordered steps, each depending on the previous one."
    implemented = (
        "one task per reasoning subproblem, chained in the reasoning order",
        "a final task that delivers the outcome and carries the hard constraints",
    )

    def score(self, ctx: PlanContext) -> float:
        return 0.1  # the fallback

    def tasks(self, ctx: PlanContext) -> list[TaskNode]:
        subs = ctx.subproblems
        if len(subs) < 2:
            steps = [
                Step(
                    "do",
                    ("Carry out the objective", "تنفيذ الهدف"),
                    ("{objective}", "{objective}"),
                    (("draft result", "نتيجة أولية"),),
                    caps=("general",),
                    acceptance=(
                        (
                            "The draft addresses every part of the objective",
                            "النتيجة الأولية تعالج كل جزء من الهدف",
                        ),
                    ),
                    verification=(
                        ("Compare the draft with the objective text", "مقارنة النتيجة بنص الهدف"),
                    ),
                    failure=(
                        (
                            "The objective cannot be met with the available information",
                            "لا يمكن تحقيق الهدف بالمعلومات المتاحة",
                        ),
                    ),
                ),
                _deliver(("do",), (_OUTCOME,)),
            ]
            return build(steps, ctx)
        steps = []
        prev: tuple[str, ...] = ()
        for i, (_sid, text, _deps) in enumerate(subs, 1):
            steps.append(_sub_step(f"s{i}", text, prev))
            prev = (f"s{i}",)
        steps.append(_deliver(prev, (_OUTCOME,)))
        return build(steps, ctx)


def _sub_step(key: str, text: str, deps: tuple[str, ...]) -> Step:
    short = text if len(text) <= 120 else text[:117] + "..."
    return Step(
        key,
        (short, short),
        (text, text),
        ((f"result: {short}", f"نتيجة: {short}"),),
        deps,
        caps=("general",),
        acceptance=(
            (
                "The subproblem is answered with its basis stated",
                "أُجيب عن المسألة الفرعية مع ذكر أساس الإجابة",
            ),
        ),
        verification=(
            (
                "Check the answer against the facts and constraints of the request",
                "مراجعة الإجابة مقابل حقائق الطلب وقيوده",
            ),
        ),
        failure=(
            (
                "The subproblem needs information the plan does not have",
                "المسألة الفرعية تحتاج معلومات غير متوفرة في الخطة",
            ),
        ),
    )


class Parallel(PlanningStrategy):
    id = "parallel"
    status = "implemented"
    description = (
        "Independent workstreams that can proceed side by side, joined by an integration task."
    )
    implemented = (
        "one task per option (assess each), joined by a comparison task",
        "reasoning subproblems keep their own dependencies (no artificial chain)",
        "concurrency is still decided by the graph analysis, not by this strategy",
    )

    def score(self, ctx: PlanContext) -> float:
        if len(ctx.options) >= 2:
            return 0.6
        independent = [s for s in ctx.subproblems if not s[2]]
        return 0.4 if len(ctx.subproblems) >= 2 and len(independent) >= 2 else 0.0

    def tasks(self, ctx: PlanContext) -> list[TaskNode]:
        if len(ctx.options) >= 2:
            steps: list[Step] = []
            for i, opt in enumerate(ctx.options[:8], 1):
                steps.append(
                    Step(
                        f"o{i}",
                        (f"Assess option: {opt}", f"تقييم الخيار: {opt}"),
                        (
                            f"Assess '{opt}' against the requirements and constraints",
                            f"تقييم «{opt}» مقابل المتطلبات والقيود",
                        ),
                        ((f"assessment of {opt}", f"تقييم {opt}"),),
                        caps=("reasoning_advanced",),
                        acceptance=(
                            (
                                "Each hard constraint is marked met, violated or unknown",
                                "كل قيد صارم مُعلَّم: متحقق أو منتهك أو غير معروف",
                            ),
                            (
                                "Pros and cons are listed with their basis",
                                "المزايا والعيوب مذكورة مع أساسها",
                            ),
                        ),
                        verification=(
                            (
                                "Every claim cites the request, context or a source",
                                "كل ادعاء يستند إلى الطلب أو السياق أو مصدر",
                            ),
                        ),
                        failure=(
                            (
                                "Key facts about the option are unavailable",
                                "حقائق أساسية عن الخيار غير متاحة",
                            ),
                        ),
                    )
                )
            keys = tuple(s.key for s in steps)
            steps.append(
                Step(
                    "compare",
                    ("Compare the options and recommend one", "مقارنة الخيارات والتوصية بأحدها"),
                    (
                        "Weigh the assessments and recommend an option with its rationale",
                        "موازنة التقييمات والتوصية بخيار مع مبرراته",
                    ),
                    (("comparison and recommendation", "مقارنة وتوصية"),),
                    keys,
                    caps=("reasoning_advanced",),
                    acceptance=(
                        (
                            "The recommendation respects every hard constraint, or says "
                            "which one it cannot meet",
                            "التوصية تحترم كل قيد صارم أو تذكر القيد الذي لا تستطيع تحقيقه",
                        ),
                    ),
                    verification=(
                        (
                            "Each option assessment is referenced in the comparison",
                            "كل تقييم خيار مذكور في المقارنة",
                        ),
                    ),
                    failure=(
                        (
                            "No option satisfies the hard constraints",
                            "لا يوجد خيار يحقق القيود الصارمة",
                        ),
                    ),
                    risk="medium",
                )
            )
            steps.append(_deliver(("compare",), (_OUTCOME,)))
            return build(steps, ctx)
        steps = []
        keymap = {sid: f"s{i}" for i, (sid, _t2, _d) in enumerate(ctx.subproblems, 1)}
        used: set[str] = set()
        for sid, text, deps in ctx.subproblems:
            dk = tuple(keymap[d] for d in deps if d in keymap)
            used |= set(dk)
            steps.append(_sub_step(keymap[sid], text, dk))
        sinks = tuple(s.key for s in steps if s.key not in used)
        steps.append(_deliver(sinks, (_OUTCOME,)))
        return build(steps, ctx)


class SoftwareDevelopment(PlanningStrategy):
    id = "software_development"
    status = "implemented"
    description = "Specify, design, implement and test a software change."
    implemented = (
        "requirements and acceptance tests before design",
        "tests written from the specification, in parallel with design",
        "test run and review gates; file writes and command execution declared as tools",
    )
    missing = ("no code executor exists yet: write and run tasks stay blocked until one does",)
    _RX = (
        r"\b(code|software|app|application|api|endpoint|function|script|program|refactor|"
        r"implement|library|module|backend|frontend|database schema|unit tests?|python|"
        r"typescript|javascript|rust|java)\b|برنامج|تطبيق|برمجة|الكود|كود|دالة|واجهة برمجية"
    )

    def score(self, ctx: PlanContext) -> float:
        return 0.8 if _hits(self._RX, ctx.objective) else 0.0

    def tasks(self, ctx: PlanContext) -> list[TaskNode]:
        approach = ctx.selected_approach
        design_obj: Bi = (
            "Design the solution"
            + (f" using the selected approach: {approach}" if approach else ""),
            "تصميم الحل" + (f" باستخدام النهج المختار: {approach}" if approach else ""),
        )
        steps = [
            Step(
                "spec",
                ("Specify requirements and acceptance tests", "تحديد المتطلبات واختبارات القبول"),
                (
                    "Turn the objective into testable requirements: {objective}",
                    "تحويل الهدف إلى متطلبات قابلة للاختبار: {objective}",
                ),
                (
                    ("requirements specification", "مواصفة المتطلبات"),
                    ("acceptance test list", "قائمة اختبارات القبول"),
                ),
                caps=("reasoning_advanced",),
                acceptance=(
                    (
                        "Every requirement has at least one acceptance test",
                        "لكل متطلب اختبار قبول واحد على الأقل",
                    ),
                ),
                verification=(("The user confirms the requirements", "يؤكد المستخدم المتطلبات"),),
                failure=(
                    ("Requirements conflict or remain ambiguous", "المتطلبات متعارضة أو غامضة"),
                ),
            ),
            Step(
                "design",
                ("Design the solution", "تصميم الحل"),
                design_obj,
                (("design note", "مذكرة التصميم"),),
                ("spec",),
                caps=("reasoning_advanced",),
                acceptance=(
                    (
                        "The design names the components to change and their interfaces",
                        "التصميم يحدد المكوّنات المطلوب تعديلها وواجهاتها",
                    ),
                ),
                verification=(
                    (
                        "Each requirement maps to a design element",
                        "كل متطلب يقابله عنصر في التصميم",
                    ),
                ),
                failure=(
                    (
                        "No design meets all hard constraints",
                        "لا يوجد تصميم يحقق كل القيود الصارمة",
                    ),
                ),
            ),
            Step(
                "tests",
                ("Write automated tests", "كتابة اختبارات آلية"),
                (
                    "Encode the acceptance tests as automated tests",
                    "تحويل اختبارات القبول إلى اختبارات آلية",
                ),
                (("automated test suite", "مجموعة اختبارات آلية"),),
                ("spec",),
                tools=("fs.write",),
                caps=("programming",),
                acceptance=(
                    ("Each acceptance test has an automated test", "لكل اختبار قبول اختبار آلي"),
                    ("The new tests fail before the change", "الاختبارات الجديدة تفشل قبل التعديل"),
                ),
                verification=(
                    (
                        "Review the tests against the acceptance list",
                        "مراجعة الاختبارات مقابل قائمة القبول",
                    ),
                ),
                failure=(
                    ("A requirement cannot be tested automatically", "متطلب لا يمكن اختباره آليًا"),
                ),
                risk="medium",
            ),
            Step(
                "implement",
                ("Implement the change", "تنفيذ التعديل"),
                ("Write the code described by the design", "كتابة الكود الموصوف في التصميم"),
                (("source changes", "تعديلات الكود المصدري"),),
                ("design",),
                tools=("fs.write",),
                caps=("programming",),
                acceptance=(
                    (
                        "The change compiles and passes static checks",
                        "التعديل يُبنى ويجتاز الفحوص الثابتة",
                    ),
                ),
                verification=(("Code review of the diff", "مراجعة الفروقات"),),
                failure=(("The change breaks existing behaviour", "التعديل يكسر سلوكًا قائمًا"),),
                risk="medium",
            ),
            Step(
                "run",
                ("Run the test suite", "تشغيل مجموعة الاختبارات"),
                (
                    "Run new and existing tests against the change",
                    "تشغيل الاختبارات الجديدة والقائمة على التعديل",
                ),
                (("test report", "تقرير الاختبارات"),),
                ("implement", "tests"),
                tools=("proc.exec",),
                acceptance=(("All tests pass (0 failures)", "تنجح كل الاختبارات (0 إخفاقات)"),),
                verification=(
                    (
                        "The report lists every test with its result",
                        "التقرير يذكر كل اختبار ونتيجته",
                    ),
                ),
                failure=(
                    ("Any test fails or the suite cannot run", "فشل أي اختبار أو تعذر التشغيل"),
                ),
                risk="medium",
            ),
            Step(
                "review",
                ("Review and deliver the change", "مراجعة التعديل وتسليمه"),
                (
                    "Confirm the change meets the requirements: {objective}",
                    "تأكيد أن التعديل يحقق المتطلبات: {objective}",
                ),
                (("reviewed change", "تعديل مُراجَع"),),
                ("run",),
                acceptance=(
                    (
                        "Every requirement is traced to a passing test",
                        "كل متطلب مرتبط باختبار ناجح",
                    ),
                ),
                verification=(("The user reviews the change", "يراجع المستخدم التعديل"),),
                failure=(("A requirement has no passing test", "متطلب بلا اختبار ناجح"),),
                final=True,
            ),
        ]
        return build(steps, ctx)


class Troubleshooting(PlanningStrategy):
    id = "troubleshooting"
    status = "implemented"
    description = "Reproduce, gather evidence, test candidate causes, fix and verify."
    implemented = (
        "reproduction before diagnosis; causes are hypotheses until a test supports one",
        "the fix is verified against the original reproduction",
    )
    missing = ("no log reader or command executor exists yet: those tasks stay blocked",)
    _RX = (
        r"\b(error|fails?|failing|failure|broken|crash(es|ing)?|bug|not working|doesn'?t work|"
        r"slow(er)?|timeout|exception|troubleshoot|debug|diagnose)\b|خطأ|عطل|لا يعمل|يتعطل|"
        r"مشكلة|بطء|تشخيص"
    )

    def score(self, ctx: PlanContext) -> float:
        hits = _hits(self._RX, ctx.objective)
        return (
            0.9 if hits and (ctx.problem_class == "causal" or hits >= 2) else (0.7 if hits else 0.0)
        )

    def tasks(self, ctx: PlanContext) -> list[TaskNode]:
        steps = [
            Step(
                "repro",
                ("Reproduce the problem", "إعادة إنتاج المشكلة"),
                (
                    "Establish exact steps and conditions that show the problem: {objective}",
                    "تحديد الخطوات والظروف التي تُظهر المشكلة: {objective}",
                ),
                (
                    ("reproduction steps", "خطوات إعادة الإنتاج"),
                    ("observed symptoms", "الأعراض الملاحظة"),
                ),
                inputs=(("user's description of the problem", "وصف المستخدم للمشكلة"),),
                acceptance=(
                    (
                        "The problem occurs when the steps are followed",
                        "تظهر المشكلة عند اتباع الخطوات",
                    ),
                ),
                verification=(("Follow the steps a second time", "اتباع الخطوات مرة ثانية"),),
                failure=(("The problem cannot be reproduced", "تعذر إعادة إنتاج المشكلة"),),
            ),
            Step(
                "evidence",
                ("Collect evidence", "جمع الأدلة"),
                (
                    "Read logs, configuration and recent changes around the failure",
                    "قراءة السجلات والإعدادات والتغييرات الأخيرة حول العطل",
                ),
                (("evidence log", "سجل الأدلة"),),
                ("repro",),
                tools=("fs.read",),
                acceptance=(("Each item records where it came from", "كل عنصر يذكر مصدره"),),
                verification=(
                    (
                        "Evidence timestamps match the reproduction",
                        "توقيت الأدلة يطابق إعادة الإنتاج",
                    ),
                ),
                failure=(("No relevant logs or records exist", "لا توجد سجلات ذات صلة"),),
            ),
            Step(
                "causes",
                ("List candidate causes", "حصر الأسباب المحتملة"),
                (
                    "Propose causes consistent with the evidence, each with a test",
                    "اقتراح أسباب متسقة مع الأدلة لكل منها اختبار",
                ),
                (("candidate causes (hypotheses)", "أسباب محتملة (فرضيات)"),),
                ("evidence",),
                caps=("reasoning_advanced",),
                acceptance=(
                    (
                        "Each cause is labelled a hypothesis and has a test",
                        "كل سبب مُعلَّم كفرضية وله اختبار",
                    ),
                ),
                verification=(
                    (
                        "Each cause explains every observed symptom or says which not",
                        "كل سبب يفسر كل عرض أو يذكر ما لا يفسره",
                    ),
                ),
                failure=(("No cause explains the symptoms", "لا يوجد سبب يفسر الأعراض"),),
            ),
            Step(
                "test",
                ("Test the candidate causes", "اختبار الأسباب المحتملة"),
                (
                    "Run the test for each cause and record the outcome",
                    "تشغيل اختبار كل سبب وتسجيل النتيجة",
                ),
                (("cause test results", "نتائج اختبار الأسباب"),),
                ("causes",),
                tools=("proc.exec",),
                acceptance=(
                    (
                        "Each cause is marked supported, refuted or inconclusive",
                        "كل سبب مُعلَّم: مدعوم أو مدحوض أو غير حاسم",
                    ),
                ),
                verification=(("Tests are repeatable", "الاختبارات قابلة للتكرار"),),
                failure=(("Every cause is refuted", "دُحضت كل الأسباب"),),
                risk="medium",
            ),
            Step(
                "fix",
                ("Apply a fix", "تطبيق الإصلاح"),
                ("Change what the supported cause points to", "تعديل ما يشير إليه السبب المدعوم"),
                (("fix", "الإصلاح"),),
                ("test",),
                tools=("fs.write",),
                acceptance=(
                    (
                        "The change is limited to the supported cause",
                        "التعديل مقصور على السبب المدعوم",
                    ),
                ),
                verification=(
                    ("Review the change before it is applied", "مراجعة التعديل قبل تطبيقه"),
                ),
                failure=(
                    (
                        "The fix needs a change outside the agreed scope",
                        "الإصلاح يتطلب تعديلًا خارج النطاق المتفق عليه",
                    ),
                ),
                risk="medium",
            ),
            Step(
                "verify",
                ("Verify the fix", "التحقق من الإصلاح"),
                (
                    "Repeat the reproduction and confirm the problem is gone",
                    "تكرار إعادة الإنتاج والتأكد من زوال المشكلة",
                ),
                (("verification report", "تقرير التحقق"),),
                ("fix", "repro"),
                tools=("proc.exec",),
                acceptance=(
                    (
                        "The reproduction steps no longer show the problem",
                        "خطوات إعادة الإنتاج لم تعد تُظهر المشكلة",
                    ),
                ),
                verification=(
                    ("Run the reproduction at least twice", "تشغيل إعادة الإنتاج مرتين على الأقل"),
                ),
                failure=(("The problem still occurs", "المشكلة ما زالت تحدث"),),
                final=True,
            ),
        ]
        return build(steps, ctx)


class ScientificInvestigation(PlanningStrategy):
    id = "scientific_investigation"
    status = "partial"
    description = "Question, hypotheses, literature, experiment design, data, analysis, report."
    implemented = (
        "hypotheses with predictions before any experiment",
        "a pre-declared protocol and success measures before data collection",
        "results reported per hypothesis as supported, refuted or inconclusive",
    )
    missing = (
        "no literature retrieval (net.fetch has no tool implementation)",
        "no data collection or statistics tooling (compute sandbox is a later milestone)",
        "no power or sample-size calculation",
    )
    _RX = (
        r"\b(experiment|hypothes[ie]s|measure|study|scientific|investigate|effect of|"
        r"sample|trial)\b|تجربة|فرضية|فرضيات|دراسة|علمي|قياس|تأثير"
    )

    def score(self, ctx: PlanContext) -> float:
        if ctx.problem_class == "scientific_hypothesis":
            return 0.85
        return 0.5 if _hits(self._RX, ctx.objective) >= 2 else 0.0

    def tasks(self, ctx: PlanContext) -> list[TaskNode]:
        steps = [
            Step(
                "question",
                ("Define the question and hypotheses", "تحديد السؤال والفرضيات"),
                (
                    "State the research question and testable hypotheses for: {objective}",
                    "صياغة سؤال البحث وفرضيات قابلة للاختبار لـ: {objective}",
                ),
                (
                    ("research question", "سؤال البحث"),
                    ("hypotheses with predictions", "فرضيات مع تنبؤاتها"),
                ),
                caps=("reasoning_advanced",),
                acceptance=(
                    (
                        "Each hypothesis has a prediction that could be false",
                        "لكل فرضية تنبؤ يمكن أن يكون خاطئًا",
                    ),
                ),
                verification=(("The user confirms the question", "يؤكد المستخدم السؤال"),),
                failure=(("The question cannot be tested", "السؤال غير قابل للاختبار"),),
            ),
            Step(
                "literature",
                ("Review prior work", "مراجعة الأعمال السابقة"),
                (
                    "Find published results relevant to the hypotheses",
                    "إيجاد نتائج منشورة ذات صلة بالفرضيات",
                ),
                (("source list with findings", "قائمة مصادر مع نتائجها"),),
                ("question",),
                tools=("net.fetch",),
                acceptance=(
                    ("Each source is cited with what it shows", "كل مصدر موثق مع ما يُظهره"),
                ),
                verification=(
                    ("Citations resolve to real documents", "المراجع تشير إلى وثائق حقيقية"),
                ),
                failure=(("No relevant sources can be accessed", "تعذر الوصول إلى مصادر ذات صلة"),),
            ),
            Step(
                "protocol",
                ("Design the experiment", "تصميم التجربة"),
                (
                    "Define variables, controls, measures and the analysis plan in advance",
                    "تحديد المتغيرات والضوابط والقياسات وخطة التحليل مسبقًا",
                ),
                (
                    ("experiment protocol", "بروتوكول التجربة"),
                    ("success measures", "مقاييس النجاح"),
                ),
                ("question",),
                caps=("reasoning_advanced",),
                acceptance=(
                    (
                        "Controls and measures are defined before data collection",
                        "الضوابط والقياسات محددة قبل جمع البيانات",
                    ),
                ),
                verification=(("Each prediction maps to a measure", "كل تنبؤ يقابله قياس"),),
                failure=(
                    ("The experiment is unsafe or infeasible", "التجربة غير آمنة أو غير ممكنة"),
                ),
                risk="medium",
            ),
            Step(
                "collect",
                ("Collect the data", "جمع البيانات"),
                ("Run the protocol and record raw data", "تنفيذ البروتوكول وتسجيل البيانات الخام"),
                (("raw dataset", "بيانات خام"),),
                ("protocol",),
                tools=("compute.sandbox",),
                acceptance=(
                    (
                        "Data follows the protocol; deviations are logged",
                        "البيانات تتبع البروتوكول وتُسجل الانحرافات",
                    ),
                ),
                verification=(
                    (
                        "Spot-check records against the protocol",
                        "فحص عينات من السجلات مقابل البروتوكول",
                    ),
                ),
                failure=(
                    (
                        "Data is incomplete or not collected as specified",
                        "البيانات ناقصة أو لم تُجمع كما حُدد",
                    ),
                ),
                risk="medium",
            ),
            Step(
                "analyse",
                ("Analyse the results", "تحليل النتائج"),
                (
                    "Apply the pre-declared analysis to the data",
                    "تطبيق خطة التحليل المعلنة على البيانات",
                ),
                (("analysis results", "نتائج التحليل"),),
                ("collect",),
                tools=("compute.sandbox",),
                acceptance=(
                    (
                        "Only the pre-declared analysis is used, or changes are reported",
                        "تُستخدم خطة التحليل المعلنة فقط أو تُذكر التغييرات",
                    ),
                ),
                verification=(
                    ("Re-run the analysis from the raw data", "إعادة التحليل من البيانات الخام"),
                ),
                failure=(("The data cannot answer the question", "البيانات لا تجيب عن السؤال"),),
            ),
            Step(
                "report",
                ("Report the findings", "كتابة النتائج"),
                (
                    "Report each hypothesis as supported, refuted or inconclusive",
                    "عرض كل فرضية: مدعومة أو مدحوضة أو غير حاسمة",
                ),
                (("findings report", "تقرير النتائج"),),
                ("analyse", "literature"),
                acceptance=(
                    ("No hypothesis is reported as proven", "لا تُعرض أي فرضية كحقيقة مثبتة"),
                ),
                verification=(
                    (
                        "Each claim points to a result or a source",
                        "كل ادعاء يشير إلى نتيجة أو مصدر",
                    ),
                ),
                failure=(
                    (
                        "Results are inconsistent with the protocol",
                        "النتائج غير متسقة مع البروتوكول",
                    ),
                ),
                final=True,
            ),
        ]
        return build(steps, ctx)


class EngineeringDesign(PlanningStrategy):
    id = "engineering_design"
    status = "partial"
    description = "Requirements, concepts, constraint trade-offs, detailed design, verification."
    implemented = (
        "hard constraints from the reasoning result become requirements and final checks",
        "every concept is evaluated against every hard constraint",
    )
    missing = (
        "no simulation, CAD or calculation tools (verification by analysis stays blocked)",
        "no bill-of-materials or supplier data",
    )
    _RX = (
        r"\b(design|build|circuit|prototype|mechanism|enclosure|system architecture|"
        r"power supply|sensor|robot|bridge|component)\b|تصميم|صمم|دائرة|نموذج أولي|"
        r"مستشعر|روبوت|بناء"
    )

    def score(self, ctx: PlanContext) -> float:
        hits = _hits(self._RX, ctx.objective)
        if ctx.problem_class == "design_constraint" and hits:
            return 0.75
        return 0.45 if hits else 0.0

    def tasks(self, ctx: PlanContext) -> list[TaskNode]:
        steps = [
            Step(
                "reqs",
                ("List requirements and constraints", "حصر المتطلبات والقيود"),
                (
                    "Turn the objective and its constraints into requirements: {objective}",
                    "تحويل الهدف وقيوده إلى متطلبات: {objective}",
                ),
                (("requirements list", "قائمة المتطلبات"),),
                caps=("reasoning_advanced",),
                acceptance=(
                    (
                        "Every stated constraint appears as a requirement",
                        "كل قيد مذكور يظهر كمتطلب",
                    ),
                ),
                verification=(("The user confirms the list", "يؤكد المستخدم القائمة"),),
                failure=(("Constraints contradict each other", "القيود متعارضة"),),
            ),
            Step(
                "concepts",
                ("Generate candidate concepts", "توليد مفاهيم مرشحة"),
                (
                    "Propose at least two concepts that could meet the requirements",
                    "اقتراح مفهومين على الأقل يمكن أن يحققا المتطلبات",
                ),
                (("concept options", "خيارات المفاهيم"),),
                ("reqs",),
                caps=("reasoning_advanced",),
                acceptance=(("At least two distinct concepts", "مفهومان مختلفان على الأقل"),),
                verification=(
                    (
                        "Concepts differ in principle, not only in detail",
                        "المفاهيم تختلف في المبدأ لا في التفاصيل فقط",
                    ),
                ),
                failure=(("No feasible concept is found", "لم يُعثر على مفهوم ممكن"),),
            ),
            Step(
                "tradeoff",
                ("Evaluate concepts against the constraints", "تقييم المفاهيم مقابل القيود"),
                (
                    "Score each concept against each requirement and select one",
                    "تقييم كل مفهوم مقابل كل متطلب واختيار أحدها",
                ),
                (("trade-off matrix", "مصفوفة المفاضلة"), ("selected concept", "المفهوم المختار")),
                ("concepts",),
                caps=("reasoning_advanced",),
                acceptance=(
                    (
                        "Each hard constraint is marked met, violated or unknown per concept",
                        "كل قيد صارم مُعلَّم لكل مفهوم: متحقق أو منتهك أو غير معروف",
                    ),
                ),
                verification=(
                    ("The selection violates no hard constraint", "الاختيار لا ينتهك أي قيد صارم"),
                ),
                failure=(
                    ("Every concept violates a hard constraint", "كل مفهوم ينتهك قيدًا صارمًا"),
                ),
                risk="medium",
            ),
            Step(
                "detail",
                ("Detail the selected design", "تفصيل التصميم المختار"),
                (
                    "Specify components, interfaces and parameters of the selected concept",
                    "تحديد مكوّنات المفهوم المختار وواجهاته ومعاملاته",
                ),
                (("design specification", "مواصفة التصميم"),),
                ("tradeoff",),
                caps=("reasoning_advanced",),
                acceptance=(
                    (
                        "Every parameter has a value and unit or is marked unknown",
                        "لكل معامل قيمة ووحدة أو مُعلَّم كغير معروف",
                    ),
                ),
                verification=(("Peer review of the specification", "مراجعة المواصفة"),),
                failure=(
                    (
                        "A component is unavailable or out of tolerance",
                        "مكوّن غير متاح أو خارج حدود السماحية",
                    ),
                ),
            ),
            Step(
                "check",
                ("Verify the design by analysis", "التحقق من التصميم بالتحليل"),
                (
                    "Calculate or simulate the critical parameters against the requirements",
                    "حساب المعاملات الحرجة أو محاكاتها مقابل المتطلبات",
                ),
                (("verification results", "نتائج التحقق"),),
                ("detail",),
                tools=("compute.sandbox",),
                acceptance=(
                    (
                        "Each requirement has a calculated or simulated margin",
                        "لكل متطلب هامش محسوب أو محاكى",
                    ),
                ),
                verification=(("Calculations are reproducible", "الحسابات قابلة لإعادة الإنتاج"),),
                failure=(("A requirement is not met", "متطلب غير محقق"),),
                risk="medium",
            ),
            Step(
                "review",
                ("Review the design", "مراجعة التصميم"),
                (
                    "Confirm the design meets the objective: {objective}",
                    "تأكيد أن التصميم يحقق الهدف: {objective}",
                ),
                (("reviewed design", "تصميم مُراجَع"),),
                ("check",),
                acceptance=(
                    (
                        "Every requirement is traced to a verification result",
                        "كل متطلب مرتبط بنتيجة تحقق",
                    ),
                ),
                verification=(("The user reviews the design", "يراجع المستخدم التصميم"),),
                failure=(("Open issues remain without an owner", "مسائل مفتوحة بلا مسؤول"),),
                final=True,
            ),
        ]
        return build(steps, ctx)


class DataAnalysis(PlanningStrategy):
    id = "data_analysis"
    status = "partial"
    description = "Questions and metrics, data acquisition, cleaning, analysis, report."
    implemented = (
        "metrics are defined before the data is analysed",
        "data quality is checked and reported before analysis",
    )
    missing = ("no data loading or analysis tooling (compute sandbox is a later milestone)",)
    _RX = (
        r"\b(data(set)?|csv|spreadsheet|statistic(s|al)?|metrics?|dashboard|trend|"
        r"regression|correlation|analy[sz]e the)\b|بيانات|إحصاء|إحصائي|مؤشرات|جدول"
    )

    def score(self, ctx: PlanContext) -> float:
        return 0.7 if _hits(self._RX, ctx.objective) else 0.0

    def tasks(self, ctx: PlanContext) -> list[TaskNode]:
        steps = [
            Step(
                "questions",
                ("Define questions and metrics", "تحديد الأسئلة والمقاييس"),
                (
                    "Define the questions and how each will be measured for: {objective}",
                    "تحديد الأسئلة وطريقة قياس كل منها لـ: {objective}",
                ),
                (
                    ("analysis questions", "أسئلة التحليل"),
                    ("metric definitions", "تعريفات المقاييس"),
                ),
                caps=("reasoning_advanced",),
                acceptance=(("Each metric has a formula and unit", "لكل مقياس معادلة ووحدة"),),
                verification=(("The user confirms the metrics", "يؤكد المستخدم المقاييس"),),
                failure=(
                    (
                        "A question cannot be measured with any data",
                        "سؤال لا يمكن قياسه بأي بيانات",
                    ),
                ),
            ),
            Step(
                "acquire",
                ("Acquire the data", "الحصول على البيانات"),
                (
                    "Load the data the user supplies or points to",
                    "تحميل البيانات التي يقدمها المستخدم أو يشير إليها",
                ),
                (("raw dataset", "بيانات خام"),),
                tools=("fs.read",),
                inputs=(("data location from the user", "موقع البيانات من المستخدم"),),
                acceptance=(("Row and column counts are recorded", "عدد الصفوف والأعمدة مسجل"),),
                verification=(("A checksum of the source is recorded", "تسجيل بصمة المصدر"),),
                failure=(
                    ("The data is unavailable or unreadable", "البيانات غير متاحة أو غير مقروءة"),
                ),
            ),
            Step(
                "clean",
                ("Clean and validate the data", "تنظيف البيانات والتحقق منها"),
                (
                    "Check types, missing values and outliers; document every change",
                    "فحص الأنواع والقيم المفقودة والقيم الشاذة وتوثيق كل تعديل",
                ),
                (("clean dataset", "بيانات منظفة"), ("data quality report", "تقرير جودة البيانات")),
                ("acquire",),
                tools=("compute.sandbox",),
                acceptance=(
                    (
                        "Every dropped or changed row is counted and explained",
                        "كل صف محذوف أو معدل محسوب ومبرر",
                    ),
                ),
                verification=(
                    ("Re-run cleaning from the raw data", "إعادة التنظيف من البيانات الخام"),
                ),
                failure=(
                    (
                        "Too much data is missing to answer the questions",
                        "البيانات المفقودة كثيرة بحيث لا تجيب عن الأسئلة",
                    ),
                ),
            ),
            Step(
                "analyse",
                ("Analyse the data", "تحليل البيانات"),
                ("Compute the defined metrics and tests", "حساب المقاييس والاختبارات المحددة"),
                (("analysis results", "نتائج التحليل"),),
                ("clean", "questions"),
                tools=("compute.sandbox",),
                acceptance=(
                    (
                        "Each question has a result with its uncertainty",
                        "لكل سؤال نتيجة مع درجة عدم اليقين",
                    ),
                ),
                verification=(
                    (
                        "Results are reproducible from the clean data",
                        "النتائج قابلة لإعادة الإنتاج من البيانات المنظفة",
                    ),
                ),
                failure=(("Results are not statistically meaningful", "النتائج غير ذات دلالة"),),
            ),
            Step(
                "report",
                ("Report the results", "عرض النتائج"),
                ("Answer each question, with limitations", "الإجابة عن كل سؤال مع القيود"),
                (("analysis report", "تقرير التحليل"),),
                ("analyse",),
                acceptance=(
                    ("Correlation is not reported as causation", "لا يُعرض الارتباط كسببية"),
                ),
                verification=(
                    (
                        "Each number in the report traces to a result",
                        "كل رقم في التقرير مرتبط بنتيجة",
                    ),
                ),
                failure=(
                    (
                        "A question is left unanswered without explanation",
                        "سؤال بلا إجابة دون تفسير",
                    ),
                ),
                final=True,
            ),
        ]
        return build(steps, ctx)


class ResearchDriven(PlanningStrategy):
    id = "research_driven"
    status = "partial"
    description = "Scope, collect sources, assess them, synthesise, report."
    implemented = ("source assessment before synthesis", "claims traced to sources")
    missing = ("no web or document retrieval tool (net.fetch has no implementation)",)
    _RX = (
        r"\b(research|literature|sources?|survey|state of the art|review of|find out|"
        r"background on)\b|بحث|ابحث|مصادر|مراجعة أدبيات|دراسات سابقة"
    )

    def score(self, ctx: PlanContext) -> float:
        return 0.55 if _hits(self._RX, ctx.objective) else 0.0

    def tasks(self, ctx: PlanContext) -> list[TaskNode]:
        steps = [
            Step(
                "scope",
                ("Define the research questions", "تحديد أسئلة البحث"),
                (
                    "Scope what must be found out for: {objective}",
                    "تحديد نطاق ما يجب معرفته لـ: {objective}",
                ),
                (("research questions", "أسئلة البحث"),),
                caps=("reasoning_advanced",),
                acceptance=(
                    ("Each question says what would answer it", "كل سؤال يذكر ما يجيب عنه"),
                ),
                verification=(("The user confirms the scope", "يؤكد المستخدم النطاق"),),
                failure=(("The scope is too broad to answer", "النطاق أوسع من أن يُجاب عنه"),),
            ),
            Step(
                "collect",
                ("Collect sources", "جمع المصادر"),
                ("Find sources that address each question", "إيجاد مصادر تعالج كل سؤال"),
                (("source list", "قائمة المصادر"),),
                ("scope",),
                tools=("net.fetch",),
                acceptance=(
                    (
                        "At least one source per question, or the gap is stated",
                        "مصدر واحد على الأقل لكل سؤال أو ذكر النقص",
                    ),
                ),
                verification=(("Every source link or reference resolves", "كل رابط أو مرجع صالح"),),
                failure=(("No accessible sources", "لا توجد مصادر متاحة"),),
            ),
            Step(
                "assess",
                ("Assess the sources", "تقييم المصادر"),
                ("Rate each source's reliability and relevance", "تقييم موثوقية كل مصدر وصلته"),
                (("source assessment", "تقييم المصادر"),),
                ("collect",),
                caps=("reasoning_advanced",),
                acceptance=(
                    (
                        "Each source has a stated reliability and reason",
                        "لكل مصدر درجة موثوقية وسببها",
                    ),
                ),
                verification=(("Conflicting sources are identified", "تحديد المصادر المتعارضة"),),
                failure=(("Only unreliable sources exist", "لا توجد إلا مصادر غير موثوقة"),),
            ),
            Step(
                "synthesise",
                ("Synthesise the findings", "تركيب النتائج"),
                (
                    "Answer each question from the assessed sources",
                    "الإجابة عن كل سؤال من المصادر المقيّمة",
                ),
                (("synthesis", "خلاصة"),),
                ("assess",),
                caps=("reasoning_advanced",),
                acceptance=(("Every claim cites a source", "كل ادعاء يستند إلى مصدر"),),
                verification=(
                    (
                        "Spot-check claims against their sources",
                        "فحص عينة من الادعاءات مقابل مصادرها",
                    ),
                ),
                failure=(
                    (
                        "Sources disagree with no way to resolve it",
                        "المصادر متعارضة دون طريقة للحسم",
                    ),
                ),
            ),
            Step(
                "report",
                ("Write the report", "كتابة التقرير"),
                (
                    "Present the answers, their sources and open questions",
                    "عرض الإجابات ومصادرها والأسئلة المفتوحة",
                ),
                (("research report", "تقرير البحث"),),
                ("synthesise",),
                acceptance=(("Open questions are listed", "الأسئلة المفتوحة مذكورة"),),
                verification=(
                    ("Each section answers a scoped question", "كل قسم يجيب عن سؤال محدد"),
                ),
                failure=(
                    (
                        "A scoped question is left unanswered without explanation",
                        "سؤال محدد بلا إجابة دون تفسير",
                    ),
                ),
                final=True,
            ),
        ]
        return build(steps, ctx)


STRATEGIES: tuple[PlanningStrategy, ...] = (
    Troubleshooting(),
    SoftwareDevelopment(),
    ScientificInvestigation(),
    EngineeringDesign(),
    DataAnalysis(),
    ResearchDriven(),
    Parallel(),
    Sequential(),
)
REGISTRY: dict[str, PlanningStrategy] = {s.id: s for s in STRATEGIES}


def select(
    ctx: PlanContext, requested: str | None = None
) -> tuple[PlanningStrategy, dict[str, float]]:
    """The requested strategy if given and usable, else the best score (ties: registry order).
    Planned strategies are never selected."""
    scores = {s.id: round(s.score(ctx), 2) for s in STRATEGIES}
    if requested is not None:
        s = REGISTRY.get(requested)
        if s is None or s.status == "planned":
            raise ValueError(f"strategy {requested!r} is not available")
        return s, scores
    best = max(STRATEGIES, key=lambda s: scores[s.id])
    return best, scores


def catalogue() -> list[dict[str, object]]:
    return [s.info() for s in STRATEGIES]

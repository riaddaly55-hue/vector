"""Computational investigation planning.

Each prediction of a hypothesis becomes a step. A step is either a computation over an
existing, Guardian-checked tool (statistics, model evaluation, simulation, symbolic
equivalence, an engineering analysis, a programming inspection) with fully specified
arguments, or a request for evidence that V.E.C.T.O.R. does not produce itself (a literature
search, a measurement or an experiment). Evidence requests are never executed: measurements
and experiments need people and explicit authorization.

Decision rules are fixed here and published with every step (``supports_if`` /
``contradicts_if``), so a result is interpreted by the rule chosen before it was computed.
"""

from __future__ import annotations

import re
from typing import Any

from vector.discovery.spec import DiscoverySpec, Model

STATISTICS = "science.statistics"
EVALUATE = "science.evaluate_model"
EQUIVALENT = "math.equivalent"
SIMULATE = "science.simulate_ode"
ENGINEERING = "engineering.analyze"
PROGRAMMING = "programming.inspect_project"
RESEARCH = "research.start"
COMPUTATIONAL_TOOLS = (STATISTICS, EVALUATE, EQUIVALENT, SIMULATE, ENGINEERING, PROGRAMMING)
AGENT = {
    "statistics": "data_analysis",
    "model_evaluation": "scientific",
    "simulation": "scientific",
    "symbolic_equivalence": "mathematics",
    "calculation": "mathematics",
    "engineering_analysis": "engineering",
    "programming_inspection": "programming",
    "literature": "research",
    "measurement": None,  # people, with explicit authorization; never V.E.C.T.O.R.
}
R_MIN = 0.3  # |r| at or above which an association counts as present (stated threshold)
ALPHA = 0.05  # significance level, used only when a p-value is available
FIT_SUPPORT = 0.8  # share of cases within tolerance that supports a fit
FIT_CONTRADICT = 0.5  # share below which a fit is contradicted
MAX_CASES = 50  # science.evaluate_model accepts at most 50 cases
PRED = "vpred"


def _rows(columns: dict[str, list[float | None]], names: list[str]) -> list[int]:
    n = len(next(iter(columns.values())))
    return [i for i in range(n) if all(columns[c][i] is not None for c in names)]


def _spread(idx: list[int], k: int) -> list[int]:
    if len(idx) <= k:
        return idx
    return [idx[round(j * (len(idx) - 1) / (k - 1))] for j in range(k)]


def substitute(expression: str, values: dict[str, float]) -> str:
    def rep(m: re.Match[str]) -> str:
        name = m.group(0)
        return f"({values[name]!r})" if name in values else name

    return re.sub(r"[A-Za-z_][A-Za-z0-9_]*", rep, expression)


class Planner:
    def __init__(self, spec: DiscoverySpec, kmap: dict[str, Any], available: set[str]) -> None:
        self.spec = spec
        self.kmap = kmap
        allowed = set(spec.capabilities) if spec.capabilities is not None else None
        self.available = {t for t in available if allowed is None or t in allowed}
        self.restricted = allowed
        self.items = {i["id"]: i for i in kmap["items"]}
        self.models = {m.id: m for m in spec.models}

    def _tool_state(self, tool: str) -> tuple[bool, str]:
        if self.restricted is not None and tool not in self.restricted:
            return False, f"{tool} is not among the capabilities allowed by the specification"
        if tool not in self.available:
            return False, f"{tool} is not available here (it may need the scientific extra)"
        return True, ""

    def step(
        self, method: str, tool: str | None, args: dict[str, Any] | None, **kw: Any
    ) -> dict[str, Any]:
        executable, reason = (
            (False, kw.pop("reason", "")) if tool is None else self._tool_state(tool)
        )
        if tool is not None and kw.get("missing_inputs"):
            executable, reason = False, "missing inputs: " + ", ".join(kw["missing_inputs"])
        if tool is not None and executable and kw.get("blocked"):
            executable, reason = False, kw["blocked"]
        kw.pop("blocked", None)
        return {
            "method": method,
            "tool": tool,
            "args": args,
            "agent": AGENT.get(method),
            "computational": tool is not None,
            "executable": executable,
            "reason": reason or None,
            "missing_inputs": kw.pop("missing_inputs", []),
            **kw,
        }

    # ---- per prediction ----------------------------------------------------------------

    def sign(self, p: dict[str, Any]) -> list[dict[str, Any]]:
        a, b = p["variables"]
        expected = p["expected"]
        steps = []
        for d in self.spec.datasets:
            if {a, b} <= set(d.columns):
                rows = _rows(d.columns, [a, b])
                steps.append(
                    self.step(
                        "statistics",
                        STATISTICS,
                        {"analysis": "correlation", "x": d.columns[a], "y": d.columns[b]},
                        role="test",
                        purpose=f"association of {a} and {b} in dataset {d.id}",
                        inputs=[f"{d.id}.{a}", f"{d.id}.{b}"],
                        dataset=d.id,
                        expected=expected,
                        blocked=None
                        if len(rows) >= 3
                        else f"dataset {d.id} has {len(rows)} "
                        "complete pair(s); correlation needs 3",
                        supports_if=_sign_rule(expected, True),
                        contradicts_if=_sign_rule(expected, False),
                    )
                )
        if not steps:
            steps.append(
                self.step(
                    "measurement",
                    None,
                    None,
                    role="evidence_request",
                    purpose=f"paired observations of {a} and {b}",
                    reason="no dataset in the project contains both variables",
                    evidence_needed=f"paired measurements of {a} and {b} over a stated range and "
                    "conditions (by people, with explicit authorization; never run here)",
                    supports_if=_sign_rule(expected, True),
                    contradicts_if=_sign_rule(expected, False),
                )
            )
            steps.append(self._literature(f"How does {b} vary with {a}?"))
        return steps

    def model_fit(self, p: dict[str, Any]) -> list[dict[str, Any]]:
        m = self.models[p["model"]]
        misfit = p.get("expected") == "misfit"
        rules = _fit_rules(self.spec.tolerance, misfit)
        if m.kind == "ode":
            return [self._ode_fit(m, rules)]
        inputs = m.inputs()
        steps = []
        for d in self.spec.datasets:
            if m.target not in d.columns:
                continue
            missing = [x for x in inputs if x not in d.columns]
            rows = _spread(_rows(d.columns, [m.target, *inputs]), MAX_CASES) if not missing else []
            cases = [
                {
                    "id": f"{d.id}_r{i}",
                    "values": {**m.parameters, **{x: d.columns[x][i] for x in inputs}},
                }
                for i in rows
            ]
            observed = {f"{d.id}_r{i}": d.columns[m.target][i] for i in rows}
            steps.append(
                self.step(
                    "model_evaluation",
                    EVALUATE,
                    {"definitions": [{"name": PRED, "expression": m.expression}], "cases": cases}
                    if cases
                    else None,
                    role="test",
                    purpose=f"compare {m.id} with observed {m.target} in {d.id}",
                    inputs=[f"{d.id}.{x}" for x in [m.target, *inputs]],
                    missing_inputs=[f"{d.id}.{x}" for x in missing],
                    blocked=None if cases else f"dataset {d.id} has no complete row",
                    observed=observed,
                    model=m.id,
                    tolerance=self.spec.tolerance,
                    sampled=len(rows) < len(_rows(d.columns, [m.target, *inputs]))
                    if not missing
                    else False,
                    **rules,
                )
            )
        # single measured cases recorded in knowledge items
        cases, observed = [], {}
        for i in self.kmap["items"]:
            vals = {ms["quantity"]: ms["value"] for ms in i["measurements"]}
            if m.target in vals and all(x in vals for x in inputs):
                cid = f"{i['id']}"
                cases.append(
                    {"id": cid, "values": {**m.parameters, **{x: vals[x] for x in inputs}}}
                )
                observed[cid] = vals[m.target]
        if cases:
            steps.append(
                self.step(
                    "model_evaluation",
                    EVALUATE,
                    {
                        "definitions": [{"name": PRED, "expression": m.expression}],
                        "cases": cases[:MAX_CASES],
                    },
                    role="test",
                    purpose=f"compare {m.id} with measurements recorded in items",
                    inputs=list(observed),
                    observed=dict(list(observed.items())[:MAX_CASES]),
                    model=m.id,
                    tolerance=self.spec.tolerance,
                    **rules,
                )
            )
        if not steps:
            steps.append(
                self.step(
                    "measurement",
                    None,
                    None,
                    role="evidence_request",
                    purpose=f"observations of {m.target} with {', '.join(inputs) or 'its inputs'}",
                    reason=f"no data with {m.target} and the model's inputs is recorded",
                    evidence_needed=f"measured {m.target} together with "
                    f"{', '.join(inputs) or 'the conditions'} (never run here)",
                    **rules,
                )
            )
        return steps

    def _ode_fit(self, m: Model, rules: dict[str, str]) -> dict[str, Any]:
        tv = m.independent_variable
        for d in self.spec.datasets:
            if m.target in d.columns and tv in d.columns:
                rows = _rows(d.columns, [tv, m.target])
                pts = sorted({float(d.columns[tv][i]) for i in rows})  # type: ignore[arg-type]
                if len(pts) < 2:
                    continue
                observed: dict[str, float] = {}
                for i in rows:
                    tval, yval = d.columns[tv][i], d.columns[m.target][i]
                    if tval is not None and yval is not None:
                        observed.setdefault(repr(float(tval)), float(yval))
                missing = [x for x in m.inputs() if x not in m.initial]
                args = {
                    "name": f"{m.id} vs {d.id}"[:80],
                    "independent_variable": tv,
                    "states": [{"name": s, "initial": m.initial[s]} for s in m.equations],
                    "equations": dict(m.equations),
                    "parameters": [{"name": k, "value": v} for k, v in m.parameters.items()],
                    "t_span": [pts[0], pts[-1]],
                    "t_eval": pts,
                }
                return self.step(
                    "simulation",
                    SIMULATE,
                    args,
                    role="test",
                    purpose=f"simulate {m.id} and compare {m.target} with {d.id}",
                    inputs=[f"{d.id}.{tv}", f"{d.id}.{m.target}"],
                    missing_inputs=missing,
                    observed=observed,
                    model=m.id,
                    target=m.target,
                    tolerance=self.spec.tolerance,
                    **rules,
                )
        return self.step(
            "measurement",
            None,
            None,
            role="evidence_request",
            purpose=f"a time series of {m.target}",
            reason=f"no dataset with {tv} and {m.target}",
            evidence_needed=f"observed {m.target} over {tv} (never run here)",
            **rules,
        )

    def distinct(self, p: dict[str, Any]) -> list[dict[str, Any]]:
        ms = [self.models[i] for i in p["models"] if i in self.models]
        steps = []
        for i, a in enumerate(ms):
            for b in ms[i + 1 :]:
                assert a.expression and b.expression
                steps.append(
                    self.step(
                        "symbolic_equivalence",
                        EQUIVALENT,
                        {
                            "left": substitute(a.expression, a.parameters),
                            "right": substitute(b.expression, b.parameters),
                            "assume": "positive",
                        },
                        role="test",
                        purpose=f"are {a.id} and {b.id} the same function?",
                        inputs=[a.id, b.id],
                        models=[a.id, b.id],
                        supports_if="not equivalent: data can distinguish the models",
                        contradicts_if="equivalent: no data can distinguish them",
                    )
                )
        return steps

    def agreement(self, p: dict[str, Any]) -> list[dict[str, Any]]:
        q = p.get("quantity")
        ms = []
        for iid in p["items"]:
            m = next((x for x in self.items[iid]["measurements"] if x["quantity"] == q), None)
            if m:
                ms.append(m)
        steps = []
        if len(ms) == 2 and all(x.get("uncertainty") is not None for x in ms):
            steps.append(
                self.step(
                    "calculation",
                    EVALUATE,
                    {
                        "definitions": [
                            {"name": "z", "expression": "abs(va - vb) / sqrt(ua^2 + ub^2)"}
                        ],
                        "cases": [
                            {
                                "id": "pair",
                                "values": {
                                    "va": ms[0]["value"],
                                    "vb": ms[1]["value"],
                                    "ua": ms[0]["uncertainty"],
                                    "ub": ms[1]["uncertainty"],
                                },
                            }
                        ],
                    },
                    role="context",
                    purpose=f"size of the {q} disagreement in combined standard uncertainties",
                    inputs=list(p["items"]),
                    supports_if="(context only: recomputing recorded values cannot show agreement "
                    "under a common method)",
                    contradicts_if="(context only)",
                )
            )
        steps.append(
            self.step(
                "measurement",
                None,
                None,
                role="evidence_request",
                purpose=f"re-measure {q} with one protocol",
                reason="needs new measurements",
                evidence_needed=f"{q} measured by one method under both conditions (never run "
                "here)",
                supports_if="the values agree within uncertainty",
                contradicts_if="they still disagree",
            )
        )
        return steps

    def _literature(self, question: str) -> dict[str, Any]:
        return self.step(
            "literature",
            None,
            None,
            role="evidence_request",
            purpose="search sources for independent evidence",
            reason="a research run is proposed, not started: it reads external sources and "
            "the user starts it",
            proposed_tool=RESEARCH,
            proposed_args={"question": question[:500]},
            evidence_needed="independent sources reporting on the question",
            supports_if="independent sources report the predicted outcome",
            contradicts_if="independent sources report the opposite",
        )

    def plan(self, h: dict[str, Any]) -> dict[str, Any]:
        steps: list[dict[str, Any]] = []
        for n, p in enumerate(h["predictions"]):
            kind = p["kind"]
            if kind == "sign":
                new = self.sign(p)
            elif kind == "model_fit" and p.get("model") in self.models:
                new = self.model_fit(p)
            elif kind == "models_distinct":
                new = self.distinct(p)
            elif kind == "measurement_agreement":
                new = self.agreement(p)
            else:
                new = [
                    self.step(
                        "measurement" if kind == "condition_dependence" else "literature",
                        None,
                        None,
                        role="evidence_request",
                        purpose=p["statement"],
                        reason="not decidable by computation over the recorded knowledge",
                        evidence_needed=p["statement"],
                        supports_if="the predicted observation is made",
                        contradicts_if="the opposite is observed",
                    )
                ]
                if kind != "condition_dependence":
                    new[0]["proposed_tool"] = RESEARCH
                    new[0]["proposed_args"] = {"question": h["statement"][:500]}
            for s in new:
                s["prediction"] = n
            steps.extend(new)
        if self.spec.engineering_problem and (
            h["rule"] == "competing_models" or self.spec.domain == "engineering"
        ):
            steps.append(
                self.step(
                    "engineering_analysis",
                    ENGINEERING,
                    {"problem": self.spec.engineering_problem},
                    role="context",
                    purpose="the engineering analysis of the stated design problem",
                    inputs=["engineering_problem"],
                    prediction=None,
                    supports_if="(context only)",
                    contradicts_if="(context only)",
                )
            )
        if self.spec.programming_path and self.spec.domain == "software":
            steps.append(
                self.step(
                    "programming_inspection",
                    PROGRAMMING,
                    {"path": self.spec.programming_path},
                    role="context",
                    purpose="the static structure of the software concerned",
                    inputs=[self.spec.programming_path],
                    prediction=None,
                    supports_if="(context only)",
                    contradicts_if="(context only)",
                )
            )
        steps = steps[:20]
        for i, s in enumerate(steps, 1):
            s["id"] = f"S{i}"
        tests = [s for s in steps if s["role"] == "test"]
        costs = _costs(self.spec, steps)
        return {
            "hypothesis": h["id"],
            "steps": steps,
            "executable_steps": [s["id"] for s in steps if s["executable"]],
            "testable_by_computation": any(s["executable"] for s in tests),
            "evidence_needed": [s["evidence_needed"] for s in steps if s.get("evidence_needed")],
            "missing_inputs": sorted({x for s in steps for x in s["missing_inputs"]}),
            "cost": costs,
            "executed": False,
            "authorization": "computations run only through the tool service (Guardian, "
            "audit); literature searches are proposed for the user to start; measurements "
            "and experiments are never run",
        }


def _sign_rule(expected: str, support: bool) -> str:
    if expected == "none":
        return (
            (
                f"|r| < {R_MIN} and (no p-value or p ≥ {ALPHA}); weak support: failing to "
                "detect is not proof of absence"
            )
            if support
            else (f"|r| ≥ {R_MIN} and (no p-value or p < {ALPHA})")
        )
    sign = ">" if expected == "positive" else "<"
    other = "<" if sign == ">" else ">"
    return (
        f"r {sign} 0, |r| ≥ {R_MIN} and (no p-value or p < {ALPHA})"
        if support
        else f"r {other} 0 with |r| ≥ {R_MIN} and (no p-value or p < {ALPHA})"
    )


def _fit_rules(tol: float, misfit: bool) -> dict[str, str]:
    fit = f"at least {FIT_SUPPORT:.0%} of the cases within relative tolerance {tol:g}"
    bad = f"fewer than {FIT_CONTRADICT:.0%} of the cases within relative tolerance {tol:g}"
    return (
        {"supports_if": bad, "contradicts_if": fit}
        if misfit
        else {"supports_if": fit, "contradicts_if": bad}
    )


def _costs(spec: DiscoverySpec, steps: list[dict[str, Any]]) -> dict[str, Any]:
    if not spec.costs:
        return {"assessed": False, "note": "no cost data supplied; cost is not estimated"}
    method_of = {
        "statistics": "computation",
        "model_evaluation": "computation",
        "symbolic_equivalence": "computation",
        "calculation": "computation",
        "engineering_analysis": "computation",
        "programming_inspection": "computation",
        "simulation": "simulation",
        "literature": "literature",
        "measurement": "measurement",
    }
    totals: dict[str, float] = {}
    unpriced = []
    for s in steps:
        m = method_of[s["method"]]
        c = next((x for x in spec.costs if x.method == m), None)
        if c is None:
            unpriced.append(s.get("id") or s["method"])
            continue
        totals[c.unit] = totals.get(c.unit, 0.0) + c.value
    return {
        "assessed": True,
        "totals": totals,
        "unpriced_steps": unpriced,
        "basis": "sum of the per-method costs supplied in the specification",
    }

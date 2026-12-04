"""Resolution of the engineering model: template + specification -> one model with every
quantity classified (parameter, design variable, definition, state, metric, attribute) and
every referenced but undeclared symbol listed as missing information.

Nothing here computes a value. It decides *what* can be computed from *what is known*.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from vector.engineering.spec import (
    Assumption,
    Candidate,
    Definition,
    Dynamics,
    EngineeringProblem,
    Metric,
)
from vector.engineering.templates import TEMPLATES, CrossCheck, Template
from vector.scientific.expr import parse
from vector.scientific.limits import STANDARD

Kind = Literal["parameter", "design_variable", "definition", "state", "metric", "attribute", "cost"]


@dataclass
class Quantity:
    name: str
    kind: Kind
    unit: str | None = None
    description: str = ""
    origin: str = "specification"
    expression: str | None = None


@dataclass
class Missing:
    name: str
    reason: str  # "no_value" | "undeclared" | "template_input" | "optional_template_input"
    needed_by: list[str] = field(default_factory=list)
    unit: str | None = None
    description: str = ""


@dataclass
class ResolvedModel:
    template: Template | None
    definitions: list[Definition]
    dynamics: Dynamics | None
    metrics: list[Metric]
    assumptions: list[Assumption]
    quantities: dict[str, Quantity]
    uses: dict[str, list[str]]  # definition/equation/state-initial -> symbols it needs
    missing: list[Missing]
    notes: list[str]
    cross_checks: list[CrossCheck]
    limitations: list[str]

    def unit(self, name: str) -> str | None:
        q = self.quantities.get(name)
        return q.unit if q else None


def _symbols(text: str) -> list[str]:
    return list(parse(text, STANDARD).variables)


def resolve(p: EngineeringProblem) -> ResolvedModel:
    t = TEMPLATES.get(p.model.template) if p.model.template else None
    quantities: dict[str, Quantity] = {}
    notes: list[str] = []
    for prm in p.parameters:
        quantities[prm.name] = Quantity(prm.name, "parameter", prm.unit, prm.description)
    for dv in p.design_variables:
        quantities[dv.name] = Quantity(dv.name, "design_variable", dv.unit, dv.description)
    for c in p.candidates:
        for a in c.attributes:
            quantities.setdefault(a, Quantity(a, "attribute", None, "supplied candidate data"))
        if c.cost is not None:
            quantities.setdefault(
                "cost", Quantity("cost", "cost", c.cost.currency, "supplied cost")
            )
    defs: list[Definition] = []
    origin = f"template:{t.name}" if t else "specification"
    own = {d.name for d in p.model.definitions}
    if t is not None:
        for d in t.definitions:
            if d.name in own:
                notes.append(
                    f"definition {d.name} of template {t.name} replaced by the specification"
                )
            elif d.name in quantities:
                notes.append(
                    f"{d.name} is supplied as a {quantities[d.name].kind.replace('_', ' ')}; "
                    f"the template definition is not used"
                )
            else:
                defs.append(d)
                quantities[d.name] = Quantity(
                    d.name, "definition", d.unit, d.description, origin, d.expression
                )
    for d in p.model.definitions:
        defs.append(d)
        quantities[d.name] = Quantity(
            d.name, "definition", d.unit, d.description, "specification", d.expression
        )
    dyn = p.model.dynamics or (t.dynamics if t else None)
    dyn_origin = "specification" if p.model.dynamics is not None else origin
    if dyn is not None:
        for s in dyn.states:
            quantities[s.name] = Quantity(s.name, "state", s.unit, "state variable", dyn_origin)
    metrics = list(p.model.metrics)
    if t is not None and dyn is not None and p.model.dynamics is None:
        have = {m.name for m in metrics}
        for m in t.metrics:
            if m.name in have or m.name in quantities:
                continue
            metrics.append(m)
    for m in metrics:
        quantities[m.name] = Quantity(m.name, "metric", m.unit, m.description, dyn_origin)
    assumptions = list(t.assumptions) if t else []
    own_a = {a.id for a in p.assumptions}
    assumptions = [a for a in assumptions if a.id not in own_a] + list(p.assumptions)

    # dependencies
    uses: dict[str, list[str]] = {}
    for d in defs:
        uses[d.name] = _symbols(d.expression)
    if dyn is not None:
        states = {s.name for s in dyn.states} | {dyn.independent_variable}
        for k, e in dyn.equations.items():
            uses[f"d{k}/d{dyn.independent_variable}"] = [v for v in _symbols(e) if v not in states]
        for s in dyn.states:
            if isinstance(s.initial, str):
                uses[f"{s.name}({dyn.independent_variable}0)"] = [s.initial]

    # missing information
    declared = set(quantities) | ({dyn.independent_variable} if dyn else set())
    template_inputs = {i.name: i for i in t.inputs} if t else {}
    missing: dict[str, Missing] = {}
    for user, syms in uses.items():
        for sym in syms:
            if sym in declared:
                continue
            gap = missing.get(sym)
            if gap is None:
                ti = template_inputs.get(sym)
                gap = Missing(
                    sym,
                    ("template_input" if ti.required else "optional_template_input")
                    if ti
                    else "undeclared",
                    unit=ti.unit if ti else None,
                    description=ti.description if ti else "",
                )
                missing[sym] = gap
            gap.needed_by.append(user)
    for prm in p.parameters:
        if prm.value is None:
            missing[prm.name] = Missing(
                prm.name,
                "no_value",
                [u for u, s in uses.items() if prm.name in s],
                prm.unit,
                prm.description,
            )
    cross = [
        c
        for c in (t.cross_checks if t and p.model.dynamics is None else ())
        if c.metric in quantities and c.definition in quantities and c.timescale in quantities
    ]
    return ResolvedModel(
        template=t,
        definitions=defs,
        dynamics=dyn,
        metrics=metrics,
        assumptions=assumptions,
        quantities=quantities,
        uses=uses,
        missing=list(missing.values()),
        notes=notes,
        cross_checks=cross,
        limitations=list(t.limitations) if t else [],
    )


def known_values(p: EngineeringProblem, c: Candidate) -> dict[str, float]:
    """Values known for a candidate before any computation: supplied parameters, the
    candidate's design values, attributes and cost."""
    known = {prm.name: prm.value for prm in p.parameters if prm.value is not None}
    known.update(c.values)
    known.update(c.attributes)
    if c.cost is not None:
        known["cost"] = c.cost.value
    return known

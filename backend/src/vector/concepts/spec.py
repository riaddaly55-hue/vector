"""Concept specification (``concept.spec.v0``): a structured, inspectable representation of an
ambitious idea.

Every element carries an ``origin``: ``user`` (explicitly stated or supplied), ``inferred``
(proposed by the intake rules, unconfirmed until the user accepts it) or ``research`` (taken
from a cited source). Inferred elements never count as requirements the user made; nothing
missing is filled in silently: what is not given is listed under ``unknowns``.

Numbers enter only from the user or a cited source (parameters, targets, evidence). The
library never invents a material property, component capability, energy density, price or
performance figure.
"""

from __future__ import annotations

import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SCHEMA = "concept.spec.v0"

Origin = Literal["user", "inferred", "research"]
Operator = Literal["<=", ">=", "<", ">", "==", "between"]
Id = Annotated[str, Field(pattern=r"^[A-Z]{1,3}[0-9]{1,3}$")]
Name = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,39}$")]
Text = Annotated[str, Field(min_length=1, max_length=1000)]
Note = Annotated[str, Field(max_length=1000)]
UnitText = Annotated[str, Field(min_length=1, max_length=40)]
Real = Annotated[float, Field(allow_inf_nan=False)]
Expression = Annotated[str, Field(min_length=1, max_length=500)]

_FORBIDDEN_EXPR = re.compile(r"__|import|lambda|exec|eval|open|[;`$\\{}\[\]]")


class Spec(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Source(Spec):
    """Where an element came from. A ``research`` origin needs a reference."""

    kind: Literal["user", "research", "intake_rule", "catalogue", "computation", "model"] = "user"
    ref: Note = ""
    note: Note = ""


class Statement(Spec):
    id: Id
    text: Text
    origin: Origin = "user"
    confirmed: bool = True  # inferred statements start unconfirmed
    source: Source = Source()

    @model_validator(mode="after")
    def _inferred(self) -> Statement:
        if self.origin == "inferred" and self.source.kind == "user":
            self.source = Source(kind="intake_rule")
        if self.origin == "research" and not self.source.ref:
            raise ValueError(f"{self.id}: a research statement needs a cited reference")
        return self


class Target(Spec):
    """A quantitative target or limit on a named quantity."""

    quantity: Name
    operator: Operator
    value: Real
    upper: Real | None = None
    unit: UnitText | None = None

    @model_validator(mode="after")
    def _between(self) -> Target:
        if (self.operator == "between") != (self.upper is not None):
            raise ValueError("'between' needs an upper value (and only 'between' takes one)")
        if self.upper is not None and self.upper < self.value:
            raise ValueError("upper must not be below value")
        return self


class Requirement(Spec):
    id: Id
    text: Text
    kind: Literal["function", "performance", "constraint", "interface", "environment"] = "function"
    priority: Literal["must", "should", "may"] = "must"
    target: Target | None = None
    function: Id | None = None  # the functional requirement a performance target refines
    origin: Origin = "user"
    confirmed: bool = True
    source: Source = Source()


class Parameter(Spec):
    """A named quantity. ``value`` stays ``None`` when unknown: it is never invented."""

    name: Name
    description: Note = ""
    value: Real | None = None
    unit: UnitText | None = None
    kind: Literal["measured", "supplied", "assumed", "estimated", "unknown"] = "supplied"
    confidence: Literal["high", "medium", "low", "unknown"] = "unknown"
    range: tuple[Real, Real] | None = None  # allowed or plausible range, when supported
    depends_on: list[Name] = Field(default_factory=list, max_length=20)
    expression: Expression | None = None  # derived parameter: a formula over other names
    source: Source = Source()
    origin: Origin = "user"
    required: bool = False

    @model_validator(mode="after")
    def _consistent(self) -> Parameter:
        if self.kind == "unknown" and self.value is not None:
            raise ValueError(f"{self.name}: an unknown parameter cannot carry a value")
        if self.value is None and self.expression is None and self.kind != "unknown":
            self.kind = "unknown"
        if self.range is not None and self.range[0] > self.range[1]:
            raise ValueError(f"{self.name}: range lower bound above upper bound")
        if self.kind == "measured" and not (self.source.ref or self.source.note):
            raise ValueError(f"{self.name}: a measured value needs a source (ref or note)")
        if self.origin == "research" and not self.source.ref:
            raise ValueError(f"{self.name}: a research value needs a cited reference")
        if self.expression is not None and _FORBIDDEN_EXPR.search(self.expression):
            raise ValueError(f"{self.name}: expression contains forbidden text")
        return self


class Constraint(Spec):
    id: Id
    text: Text
    target: Target | None = None
    kind: Literal["hard", "soft"] = "hard"
    origin: Origin = "user"
    confirmed: bool = True
    source: Source = Source()


class Citation(Spec):
    """Bibliographic metadata of a researched source, copied from the research store (never
    filled in by the concept engine)."""

    label: Annotated[str, Field(max_length=40)] = ""
    title: Annotated[str, Field(max_length=400)] = ""
    authors: list[Annotated[str, Field(max_length=200)]] = Field(
        default_factory=list, max_length=20
    )
    published: Annotated[str, Field(max_length=40)] | None = None
    venue: Annotated[str, Field(max_length=300)] | None = None
    doi: Annotated[str, Field(max_length=200)] | None = None
    arxiv_id: Annotated[str, Field(max_length=60)] | None = None
    url: Annotated[str, Field(max_length=1000)] | None = None
    provider: Annotated[str, Field(max_length=60)] | None = None
    publication_type: Annotated[str, Field(max_length=60)] | None = None
    research_id: Annotated[str, Field(max_length=64)] | None = None
    run_id: Annotated[str, Field(max_length=64)] | None = None
    source_id: Annotated[str, Field(max_length=64)] | None = None
    evidence_id: Annotated[str, Field(max_length=64)] | None = None
    retrieved_at: Annotated[str, Field(max_length=40)] | None = None
    location: Annotated[str, Field(max_length=200)] | None = None


class Evidence(Spec):
    """A supplied or researched fact about a principle, technology or measurement. Only
    evidence with a reference can support a feasibility classification above 'conceivable'."""

    id: Id
    statement: Text
    kind: Literal[
        "established_principle",
        "demonstrated_technology",
        "existing_implementation",
        "research_finding",
        "measurement",
        "claim",
        "contradicting",
    ]
    about: list[Id] = Field(default_factory=list, max_length=20)  # requirement ids
    technology: Annotated[str, Field(max_length=60)] | None = None
    origin: Origin = "user"
    source: Source = Source()
    scope: Note = ""
    citation: Citation | None = None  # publication metadata of a researched source
    relevance: Literal["direct", "related_background", "indirect", "unclassified"] | None = None
    task: Id | None = None  # the research task this evidence answers

    @model_validator(mode="after")
    def _ref(self) -> Evidence:
        if (
            self.kind in ("demonstrated_technology", "existing_implementation", "research_finding")
            and not self.source.ref
        ):
            raise ValueError(f"{self.id}: {self.kind} evidence needs a cited reference")
        if self.kind == "measurement" and not (self.source.ref or self.source.note):
            raise ValueError(f"{self.id}: a measurement needs a source (ref or note)")
        return self


class Definition(Spec):
    name: Name
    expression: Expression
    unit: UnitText | None = None

    @field_validator("expression")
    @classmethod
    def _safe(cls, v: str) -> str:
        if _FORBIDDEN_EXPR.search(v):
            raise ValueError("expression contains forbidden text")
        return v


class State(Spec):
    name: Name
    initial: Real | Name
    unit: UnitText | None = None


class Dynamics(Spec):
    independent_variable: Name = "t"
    states: list[State] = Field(min_length=1, max_length=10)
    equations: dict[Name, Expression] = Field(min_length=1, max_length=10)
    horizon: tuple[Real, Real]
    time_unit: UnitText | None = None  # unit of the independent variable (for unit checks)

    @model_validator(mode="after")
    def _match(self) -> Dynamics:
        names = {s.name for s in self.states}
        if set(self.equations) != names:
            raise ValueError("one equation per state (d<state>/dt) is required")
        for e in self.equations.values():
            if _FORBIDDEN_EXPR.search(e):
                raise ValueError("expression contains forbidden text")
        if self.horizon[1] <= self.horizon[0]:
            raise ValueError("horizon end must follow its start")
        return self


class MathModel(Spec):
    """A mathematical model of (part of) an architecture: algebraic definitions over the
    concept parameters, optionally dynamics to simulate. Supplied by the user or research;
    the library does not invent physical models."""

    id: Id
    name: Annotated[str, Field(min_length=1, max_length=120)]
    architecture: Id | None = None
    definitions: list[Definition] = Field(default_factory=list, max_length=20)
    dynamics: Dynamics | None = None
    outputs: list[Name] = Field(default_factory=list, max_length=20)
    principle: Note = ""
    origin: Origin = "user"
    source: Source = Source()

    @model_validator(mode="after")
    def _something(self) -> MathModel:
        if not self.definitions and self.dynamics is None:
            raise ValueError(f"{self.id}: a model needs definitions or dynamics")
        return self


class ArchitectureIn(Spec):
    """A user-supplied candidate architecture (generated ones are built by the library)."""

    id: Id
    name: Annotated[str, Field(min_length=1, max_length=120)]
    description: Note = ""
    components: dict[Id, list[Annotated[str, Field(max_length=80)]]] = Field(
        default_factory=dict
    )  # functional requirement id -> components
    principles: list[Annotated[str, Field(max_length=200)]] = Field(default_factory=list)
    assumptions: list[Annotated[str, Field(max_length=300)]] = Field(default_factory=list)
    engineering_problem: dict[str, object] | None = None  # engineering.problem.v0 (validated
    # by the engineering engine when evaluated)


class ConceptSpec(Spec):
    schema_version: Literal["concept.spec.v0"] = "concept.spec.v0"
    title: Annotated[str, Field(min_length=1, max_length=200)]
    original_idea: Annotated[str, Field(min_length=1, max_length=20_000)]
    language: Literal["en", "ar"] = "en"
    functions: list[Statement] = Field(default_factory=list, max_length=30)  # intended
    desired_outcomes: list[Statement] = Field(default_factory=list, max_length=30)
    environment: list[Statement] = Field(default_factory=list, max_length=20)
    requirements: list[Requirement] = Field(default_factory=list, max_length=60)
    parameters: list[Parameter] = Field(default_factory=list, max_length=120)
    constraints: list[Constraint] = Field(default_factory=list, max_length=60)
    inputs: list[Statement] = Field(default_factory=list, max_length=30)  # known inputs
    assumptions: list[Statement] = Field(default_factory=list, max_length=40)
    unknowns: list[Statement] = Field(default_factory=list, max_length=60)
    domains: list[Annotated[str, Field(max_length=40)]] = Field(default_factory=list)
    technologies: list[Statement] = Field(default_factory=list, max_length=40)  # required
    acceptance_criteria: list[Requirement] = Field(default_factory=list, max_length=30)
    evidence: list[Evidence] = Field(default_factory=list, max_length=120)
    models: list[MathModel] = Field(default_factory=list, max_length=20)
    architectures: list[ArchitectureIn] = Field(default_factory=list, max_length=8)
    flags: list[Annotated[str, Field(max_length=60)]] = Field(default_factory=list)

    @model_validator(mode="after")
    def _references(self) -> ConceptSpec:
        ids: list[str] = []
        for group in (
            self.functions,
            self.desired_outcomes,
            self.environment,
            self.requirements,
            self.constraints,
            self.inputs,
            self.assumptions,
            self.unknowns,
            self.technologies,
            self.acceptance_criteria,
            self.evidence,
            self.models,
            self.architectures,
        ):
            ids += [x.id for x in group]
        dup = sorted({i for i in ids if ids.count(i) > 1})
        if dup:
            raise ValueError(f"duplicate ids: {', '.join(dup)}")
        names = [p.name for p in self.parameters]
        dupn = sorted({n for n in names if names.count(n) > 1})
        if dupn:
            raise ValueError(f"duplicate parameters: {', '.join(dupn)}")
        req = {r.id for r in self.requirements}
        for r in self.requirements:
            if r.function is not None and r.function not in req:
                raise ValueError(f"{r.id}: refines unknown requirement {r.function}")
        for e in self.evidence:
            bad = [a for a in e.about if a not in req]
            if bad:
                raise ValueError(f"{e.id}: about unknown requirements {bad}")
        arch = {a.id for a in self.architectures}
        for m in self.models:
            # generated architectures get ids A1..; a model may target one of them
            if (
                m.architecture is not None
                and m.architecture not in arch
                and not re.fullmatch(r"A[0-9]{1,3}", m.architecture)
            ):
                raise ValueError(f"{m.id}: unknown architecture {m.architecture}")
        for a in self.architectures:
            bad = [k for k in a.components if k not in req]
            if bad:
                raise ValueError(f"{a.id}: components for unknown requirements {bad}")
        return self

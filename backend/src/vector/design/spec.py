"""The parametric design specification (``design.spec.v0``).

A design turns one architecture of a concept investigation into a quantitative description:
subsystems, components (with their function and the names of their properties), interfaces,
design variables, parameters (fixed, unknown or operating conditions), engineering equations,
optional dynamics, constraints, objectives and acceptance criteria.

**Provenance is mandatory.** Every parameter carries an origin:

* ``user_supplied``: stated by the user (the user is the source);
* ``measured``: a measurement, which needs a source reference;
* ``manufacturer_specified``: a datasheet or manufacturer statement, which needs a reference;
* ``source_derived``: taken or derived from a cited source (research evidence, a paper);
* ``calculated``: computed by a recorded tool call (needs the reference of that call);
* ``estimated``: an engineering estimate (needs a note saying how);
* ``assumed``: an assumption made for the analysis;
* ``unknown``: no value. An unknown parameter cannot carry a value; a parameter without a value
  is unknown, and it may name the source or measurement that would supply it.

Uncertainty is optional and has its own basis (``measured``, ``stated`` or ``assumed``); an
assumed spread is never labelled measured. Nothing in this module fills in a missing value.
"""

from __future__ import annotations

import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from vector.concepts.parameters import names_in

SCHEMA = "design.spec.v0"

Origin = Literal[
    "user_supplied",
    "measured",
    "manufacturer_specified",
    "source_derived",
    "calculated",
    "estimated",
    "assumed",
    "unknown",
]
NEEDS_REFERENCE = ("measured", "manufacturer_specified", "source_derived", "calculated")
Operator = Literal["<=", ">=", "<", ">", "==", "between"]
Id = Annotated[str, Field(pattern=r"^[A-Z]{1,3}[0-9]{1,3}$")]
# the scientific worker's variable names: a letter, then letters, digits or _, at most 24
Name = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,23}$")]
Text = Annotated[str, Field(min_length=1, max_length=1000)]
Note = Annotated[str, Field(max_length=1000)]
UnitText = Annotated[str, Field(min_length=1, max_length=40)]
Real = Annotated[float, Field(allow_inf_nan=False)]
Expression = Annotated[str, Field(min_length=1, max_length=500)]

_FORBIDDEN_EXPR = re.compile(r"__|import|lambda|exec|eval|open|[;`$\\{}\[\]'\"]")
_RESERVED = {"pi", "e"}

MAX_PARAMETERS = 80
MAX_VARIABLES = 8
MAX_EQUATIONS = 40
MAX_CONSTRAINTS = 40
MAX_COMPONENTS = 40
MAX_LEVELS = 7


class Spec(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _name_ok(v: str) -> str:
    if v in _RESERVED or not names_in(v):
        raise ValueError(f"{v!r} is a function or constant name, not a variable name")
    return v


def _expr_ok(v: str) -> str:
    if _FORBIDDEN_EXPR.search(v):
        raise ValueError("expression contains forbidden text")
    return v


class Source(Spec):
    """Where a value or relation came from. ``date`` is the publication, measurement or
    retrieval date when known (free text, e.g. ``2025-03``)."""

    kind: Literal[
        "user",
        "measurement",
        "datasheet",
        "research",
        "literature",
        "computation",
        "concept",
        "engineering_convention",
        "synthetic",
    ] = "user"
    ref: Note = ""
    date: Annotated[str, Field(max_length=40)] = ""
    note: Note = ""


class Uncertainty(Spec):
    """``interval`` [low, high] in the parameter's unit, or a symmetric ``relative`` (fraction)
    or ``absolute`` spread. ``basis`` says where the spread comes from."""

    kind: Literal["interval", "relative", "absolute"]
    low: Real | None = None
    high: Real | None = None
    value: Real | None = None
    basis: Literal["measured", "stated", "assumed"] = "assumed"
    note: Note = ""

    @model_validator(mode="after")
    def _shape(self) -> Uncertainty:
        if self.kind == "interval":
            if self.low is None or self.high is None or self.low > self.high:
                raise ValueError("an interval uncertainty needs low <= high")
        elif self.value is None or self.value < 0:
            raise ValueError("a relative or absolute uncertainty needs a value >= 0")
        return self


class Parameter(Spec):
    name: Name
    description: Note = ""
    value: Real | None = None
    unit: UnitText | None = None
    origin: Origin = "user_supplied"
    source: Source = Source()
    range: tuple[Real, Real] | None = None  # valid range, when supported
    uncertainty: Uncertainty | None = None
    role: Literal["fixed", "operating_condition", "property"] = "fixed"
    required_source: Note = ""  # for unknowns: the measurement or source that would supply it

    _n = field_validator("name")(classmethod(lambda cls, v: _name_ok(v)))

    @model_validator(mode="after")
    def _provenance(self) -> Parameter:
        if self.value is None and self.origin != "unknown":
            self.origin = "unknown"
        if self.origin == "unknown" and self.value is not None:
            raise ValueError(f"{self.name}: an unknown parameter cannot carry a value")
        if self.origin in NEEDS_REFERENCE and not self.source.ref:
            raise ValueError(f"{self.name}: a {self.origin} value needs a source reference")
        if self.origin == "estimated" and not (self.source.note or self.description):
            raise ValueError(f"{self.name}: an estimate needs a note saying how it was made")
        if self.range is not None and self.range[0] > self.range[1]:
            raise ValueError(f"{self.name}: range lower bound above upper bound")
        if (
            self.uncertainty is not None
            and self.uncertainty.basis == "measured"
            and self.origin != "measured"
        ):
            raise ValueError(f"{self.name}: a measured uncertainty needs a measured value")
        return self


class Option(Spec):
    """One alternative of a discrete design variable: a label and the parameter values it
    sets (e.g. a component alternative). Each value carries its own provenance."""

    label: Annotated[str, Field(min_length=1, max_length=60)]
    sets: list[Parameter] = Field(default_factory=list, max_length=20)
    component: Annotated[str, Field(max_length=80)] = ""  # the component it stands for
    note: Note = ""

    @model_validator(mode="after")
    def _known(self) -> Option:
        for p in self.sets:
            if p.value is None:
                raise ValueError(f"option {self.label}: {p.name} has no value")
        return self


class Variable(Spec):
    """A design variable. ``continuous``: bounds and either explicit ``levels`` or a number of
    evenly spaced ``points``; ``discrete``: numeric ``levels``; ``choice``: options (component
    or architecture alternatives) that set parameter values."""

    name: Name
    description: Note = ""
    kind: Literal["continuous", "discrete", "choice"]
    unit: UnitText | None = None
    lower: Real | None = None
    upper: Real | None = None
    points: int = Field(default=3, ge=2, le=MAX_LEVELS)
    levels: list[Real] = Field(default_factory=list, max_length=MAX_LEVELS)
    options: list[Option] = Field(default_factory=list, max_length=MAX_LEVELS)
    source: Source = Source()

    _n = field_validator("name")(classmethod(lambda cls, v: _name_ok(v)))

    @model_validator(mode="after")
    def _shape(self) -> Variable:
        if self.kind == "continuous":
            if self.lower is None or self.upper is None or not self.upper > self.lower:
                raise ValueError(f"{self.name}: a continuous variable needs lower < upper")
            for v in self.levels:
                if not self.lower <= v <= self.upper:
                    raise ValueError(f"{self.name}: level {v:g} outside the bounds")
        elif self.kind == "discrete":
            if len(self.levels) < 2:
                raise ValueError(f"{self.name}: a discrete variable needs two or more levels")
        else:
            if len(self.options) < 2:
                raise ValueError(f"{self.name}: a choice needs two or more options")
            labels = [o.label for o in self.options]
            if len(set(labels)) != len(labels):
                raise ValueError(f"{self.name}: option labels must be unique")
        if self.kind != "choice" and self.options:
            raise ValueError(f"{self.name}: options are only used with a choice")
        return self


class Equation(Spec):
    """``name = expression``. ``source`` is mandatory provenance (who stated the relation and
    on what basis); ``unit`` is the declared unit of the result (for dimensional checks)."""

    id: Id
    name: Name
    expression: Expression
    unit: UnitText | None = None
    description: Note = ""
    source: Source = Source()
    origin: Literal["user_supplied", "source_derived", "concept_model", "convention"] = (
        "user_supplied"
    )

    _n = field_validator("name")(classmethod(lambda cls, v: _name_ok(v)))
    _e = field_validator("expression")(classmethod(lambda cls, v: _expr_ok(v)))

    @model_validator(mode="after")
    def _cited(self) -> Equation:
        if self.origin == "source_derived" and not self.source.ref:
            raise ValueError(f"{self.id}: a source-derived equation needs a reference")
        return self


class State(Spec):
    name: Name
    initial: Real | Name
    unit: UnitText | None = None


class Dynamics(Spec):
    """An ODE model (d<state>/d<independent variable> = expression) simulated per selected
    configuration through the simulation engine."""

    name: Annotated[str, Field(min_length=1, max_length=80)] = "dynamics"
    independent_variable: Name = "t"
    time_unit: UnitText | None = None
    states: list[State] = Field(min_length=1, max_length=6)
    equations: dict[Name, Expression] = Field(min_length=1, max_length=6)
    horizon: tuple[Real, Real]
    source: Source = Source()

    @model_validator(mode="after")
    def _match(self) -> Dynamics:
        if set(self.equations) != {s.name for s in self.states}:
            raise ValueError("one equation per state is required")
        for e in self.equations.values():
            _expr_ok(e)
        if self.horizon[1] <= self.horizon[0]:
            raise ValueError("horizon end must follow its start")
        return self


class Constraint(Spec):
    """``quantity operator value [upper] unit``. ``category`` says what it limits; ``hard``
    constraints decide eligibility, soft ones are reported."""

    id: Id
    quantity: Name
    operator: Operator
    value: Real
    upper: Real | None = None
    unit: UnitText | None = None
    hard: bool = True
    category: Literal[
        "performance", "resource", "energy", "thermal", "mass", "size", "operating", "other"
    ] = "performance"
    requirement: Annotated[str, Field(max_length=16)] = ""  # the concept requirement it traces
    text: Note = ""
    source: Source = Source()

    @model_validator(mode="after")
    def _between(self) -> Constraint:
        if self.operator == "between" and (self.upper is None or self.upper <= self.value):
            raise ValueError(f"{self.id}: between needs upper > value")
        if self.operator != "between" and self.upper is not None:
            raise ValueError(f"{self.id}: upper is only used with between")
        return self


class Objective(Spec):
    id: Id
    quantity: Name
    direction: Literal["minimize", "maximize"]
    weight: Annotated[float, Field(gt=0, le=1)] | None = None
    unit: UnitText | None = None
    note: Note = ""


class Port(Spec):
    kind: Literal["energy", "material", "information", "mechanical", "thermal"]
    what: Annotated[str, Field(max_length=120)] = ""


class Component(Spec):
    id: Annotated[str, Field(pattern=r"^[A-Za-z0-9_.-]{1,24}$")]
    name: Annotated[str, Field(min_length=1, max_length=120)]
    function: Annotated[str, Field(max_length=80)] = ""
    subsystem: Annotated[str, Field(max_length=60)] = ""
    status: Literal["established", "emerging", "research", "hypothetical", "to_be_selected"] = (
        "to_be_selected"
    )
    inputs: list[Port] = Field(default_factory=list, max_length=10)
    outputs: list[Port] = Field(default_factory=list, max_length=10)
    properties: list[Name] = Field(default_factory=list, max_length=20)  # parameter names
    note: Note = ""


class Subsystem(Spec):
    id: Annotated[str, Field(pattern=r"^[A-Za-z0-9_.-]{1,60}$")]
    name: Annotated[str, Field(max_length=120)] = ""
    function: Note = ""
    components: list[str] = Field(default_factory=list, max_length=MAX_COMPONENTS)


class Interface(Spec):
    id: Annotated[str, Field(pattern=r"^[A-Za-z0-9_.-]{1,24}$")]
    source: Annotated[str, Field(max_length=24)]  # component id
    target: Annotated[str, Field(max_length=24)]
    kind: Literal["energy", "material", "information", "mechanical", "thermal"]
    what: Annotated[str, Field(max_length=200)] = ""
    parameters: list[Name] = Field(default_factory=list, max_length=10)


class Acceptance(Spec):
    id: Id
    text: Text
    constraints: list[Id] = Field(default_factory=list, max_length=20)


class DesignSpec(Spec):
    schema_: Literal["design.spec.v0"] = Field(default="design.spec.v0", alias="schema")
    title: Annotated[str, Field(min_length=1, max_length=200)]
    concept_id: Annotated[str, Field(max_length=64)] | None = None
    concept_version: int | None = None
    architecture_id: Annotated[str, Field(max_length=16)] | None = None
    subsystems: list[Subsystem] = Field(default_factory=list, max_length=20)
    components: list[Component] = Field(default_factory=list, max_length=MAX_COMPONENTS)
    interfaces: list[Interface] = Field(default_factory=list, max_length=60)
    parameters: list[Parameter] = Field(default_factory=list, max_length=MAX_PARAMETERS)
    variables: list[Variable] = Field(default_factory=list, max_length=MAX_VARIABLES)
    equations: list[Equation] = Field(default_factory=list, max_length=MAX_EQUATIONS)
    dynamics: Dynamics | None = None
    constraints: list[Constraint] = Field(default_factory=list, max_length=MAX_CONSTRAINTS)
    objectives: list[Objective] = Field(default_factory=list, max_length=6)
    acceptance: list[Acceptance] = Field(default_factory=list, max_length=20)
    notes: list[Note] = Field(default_factory=list, max_length=20)

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    @model_validator(mode="after")
    def _names(self) -> DesignSpec:
        pnames = [p.name for p in self.parameters]
        vnames = [v.name for v in self.variables]
        enames = [e.name for e in self.equations]
        everything = pnames + vnames + enames
        dup = sorted({n for n in everything if everything.count(n) > 1})
        if dup:
            raise ValueError(f"names defined more than once: {', '.join(dup)}")
        for group, ids in (
            ("equation", [e.id for e in self.equations]),
            ("constraint", [c.id for c in self.constraints]),
            ("objective", [o.id for o in self.objectives]),
            ("component", [c.id for c in self.components]),
            ("interface", [i.id for i in self.interfaces]),
        ):
            d = sorted({i for i in ids if ids.count(i) > 1})
            if d:
                raise ValueError(f"duplicate {group} ids: {', '.join(d)}")
        comp_ids = {c.id for c in self.components}
        known = set(everything)
        for c in self.components:
            missing = [p for p in c.properties if p not in known]
            if missing:
                raise ValueError(f"component {c.id}: unknown properties {', '.join(missing)}")
        for i in self.interfaces:
            if i.source not in comp_ids or i.target not in comp_ids:
                raise ValueError(f"interface {i.id}: unknown component")
        for s in self.subsystems:
            missing = [c for c in s.components if c not in comp_ids]
            if missing:
                raise ValueError(f"subsystem {s.id}: unknown components {', '.join(missing)}")
        for v in self.variables:
            for o in v.options:
                for p in o.sets:
                    if p.name in enames or p.name in vnames:
                        raise ValueError(
                            f"option {o.label} sets {p.name}, which is not a parameter"
                        )
                    if p.name not in pnames:
                        raise ValueError(
                            f"option {o.label} sets {p.name}; declare it as a parameter "
                            "(unknown until an option sets it)"
                        )
        if self.dynamics is not None:
            state_names = {s.name for s in self.dynamics.states}
            clash = sorted(state_names & known)
            if clash:
                raise ValueError(f"dynamics states clash with names: {', '.join(clash)}")
        return self

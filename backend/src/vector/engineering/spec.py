"""The engineering problem specification (``engineering.problem.v0``).

Every field is typed and bounded; unknown fields are rejected. The specification states the
problem, the objectives, requirements, constraints, design variables, known parameters,
assumptions, required outputs, acceptance criteria, verification methods, the model and the
candidate designs.

Validation rejects structural errors only: syntax, duplicate names or ids, references to ids
that do not exist, values for undeclared design variables, invalid bounds. Missing
information is *not* an error: a parameter may be declared without a value, and a quantity may
be referenced without being defined. The analysis reports such gaps as missing information and
never fills them in.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator

from vector.scientific.errors import ComputeError
from vector.scientific.expr import parse
from vector.scientific.limits import STANDARD
from vector.scientific.specs import Expression, Real, Spec, UnitText, VarName, check_name
from vector.simulation.spec import Solver

SCHEMA = "engineering.problem.v0"
Domain = Literal["mechanical", "mechanical_vibration", "thermal", "energy", "general"]
Operator = Literal["<=", "<", ">=", ">", "==", "between"]
Template = Literal["mass_spring_damper", "lumped_thermal", "axial_member", "energy_use"]
Method = Literal[
    "calculation", "simulation", "analytical_cross_check", "constraint_check", "inspection", "test"
]
Id = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_.-]{0,39}$")]
Text = Annotated[str, Field(min_length=1, max_length=500)]
Note = Annotated[str, Field(max_length=500)]


def _name(v: str) -> str:
    return check_name(v)


class Condition(Spec):
    """``quantity operator value`` (or ``value <= quantity <= upper`` for ``between``). For
    ``==`` the relative tolerance applies: ``|x - value| <= tolerance * max(1, |value|)``."""

    quantity: VarName
    operator: Operator
    value: Real
    upper: Real | None = None
    tolerance: float = Field(default=1e-6, ge=0, le=1)
    unit: UnitText | None = None

    _q = field_validator("quantity")(classmethod(lambda cls, v: _name(v)))

    @model_validator(mode="after")
    def _between(self) -> Condition:
        if self.operator == "between":
            if self.upper is None or not self.upper > self.value:
                raise ValueError("between needs upper > value")
        elif self.upper is not None:
            raise ValueError("upper is only used with between")
        return self

    def text(self) -> str:
        u = f" {self.unit}" if self.unit else ""
        if self.operator == "between":
            return f"{self.value:g} <= {self.quantity} <= {self.upper:g}{u}"
        return f"{self.quantity} {self.operator} {self.value:g}{u}"


class Parameter(Spec):
    """A known parameter. ``value`` None means the parameter is needed but its value is not
    known; it is reported as missing, never assumed. An assumed value must name the assumption
    that justifies it."""

    name: VarName
    value: Real | None = None
    unit: UnitText | None = None
    source: Literal["supplied", "assumed"] = "supplied"
    assumption: Id | None = None
    description: Note = ""

    _n = field_validator("name")(classmethod(lambda cls, v: _name(v)))

    @model_validator(mode="after")
    def _assumed(self) -> Parameter:
        if self.source == "assumed" and self.assumption is None:
            raise ValueError(f"parameter {self.name} is assumed: name the assumption (id)")
        return self


class DesignVariable(Spec):
    name: VarName
    unit: UnitText | None = None
    lower: Real | None = None
    upper: Real | None = None
    description: Note = ""

    _n = field_validator("name")(classmethod(lambda cls, v: _name(v)))

    @model_validator(mode="after")
    def _bounds(self) -> DesignVariable:
        if self.lower is not None and self.upper is not None and not self.lower < self.upper:
            raise ValueError(f"design variable {self.name}: lower must be below upper")
        return self


class Objective(Spec):
    """A comparison criterion. Without an explicit weight the objective is still compared
    (Pareto), but no weighted ranking is made when there is more than one objective."""

    id: Id
    quantity: VarName
    direction: Literal["minimize", "maximize"]
    weight: float | None = Field(default=None, ge=0, le=1000)
    description: Note = ""


class Requirement(Spec):
    id: Id
    text: Text
    priority: Literal["must", "should", "may"] = "must"
    category: Literal["functional", "performance", "resource", "interface", "other"] = "functional"
    criterion: Condition | None = None
    verification: Method = "constraint_check"
    origin: Literal["specified", "extracted"] = "specified"


class Constraint(Spec):
    id: Id
    condition: Condition
    kind: Literal["hard", "soft"] = "hard"
    requirement: Id | None = None
    description: Note = ""


class Assumption(Spec):
    """An explicit assumption. ``validity`` is a condition under which the assumption holds;
    the analysis checks it against the results where it can."""

    id: Id
    text: Text
    category: Literal["modelling", "parameter", "operating_condition", "simplification", "data"] = (
        "modelling"
    )
    validity: Condition | None = None


class AcceptanceCriterion(Spec):
    id: Id
    condition: Condition
    requirement: Id | None = None
    description: Note = ""


class Definition(Spec):
    name: VarName
    expression: Expression
    unit: UnitText | None = None
    description: Note = ""

    _n = field_validator("name")(classmethod(lambda cls, v: _name(v)))


class StateDef(Spec):
    name: VarName
    initial: Real | VarName  # a number, or the name of a parameter/design variable
    unit: UnitText | None = None

    _n = field_validator("name")(classmethod(lambda cls, v: _name(v)))

    @field_validator("initial")
    @classmethod
    def _initial(cls, v: float | str) -> float | str:
        return _name(v) if isinstance(v, str) else v


class Dynamics(Spec):
    """An ODE initial-value model, simulated per candidate with ``science.simulate_ode``."""

    independent_variable: VarName = "t"
    states: list[StateDef] = Field(min_length=1, max_length=20)
    equations: dict[VarName, Expression] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def _one_per_state(self) -> Dynamics:
        names = [s.name for s in self.states]
        if len(set(names)) != len(names):
            raise ValueError("duplicate state names")
        if set(names) != set(self.equations):
            raise ValueError("give exactly one equation per state")
        return self


class Metric(Spec):
    """A quantity read from a simulated trajectory (no further calculation)."""

    name: VarName
    state: VarName
    statistic: Literal["final", "min", "max", "max_abs"]
    unit: UnitText | None = None
    description: Note = ""

    _n = field_validator("name")(classmethod(lambda cls, v: _name(v)))


class Model(Spec):
    """The engineering model: an optional built-in template (standard textbook models with
    their assumptions), algebraic definitions, optional dynamics and metrics."""

    template: Template | None = None
    definitions: list[Definition] = Field(default_factory=list, max_length=30)
    dynamics: Dynamics | None = None
    metrics: list[Metric] = Field(default_factory=list, max_length=20)
    horizon: tuple[Real, Real] | None = None  # simulation span [t0, t1]
    solver: Solver = "RK45"
    rtol: float = Field(default=1e-7, ge=1e-12, le=0.1)
    atol: float = Field(default=1e-10, ge=1e-15, le=1.0)
    output_points: int = Field(default=201, ge=2, le=2000)

    @model_validator(mode="after")
    def _horizon(self) -> Model:
        if self.horizon is not None and not self.horizon[1] > self.horizon[0]:
            raise ValueError("horizon: t1 must be greater than t0")
        return self


class Cost(Spec):
    """A cost supplied with its source. The engine never estimates prices."""

    value: Real = Field(ge=0)
    currency: Annotated[str, Field(min_length=1, max_length=8)]
    source: Text


class Candidate(Spec):
    id: Id
    name: Annotated[str, Field(min_length=1, max_length=80)]
    values: dict[VarName, Real] = Field(default_factory=dict, max_length=10)
    attributes: dict[VarName, Real] = Field(default_factory=dict, max_length=10)
    attribute_source: Note = ""  # where supplied attribute data came from
    cost: Cost | None = None
    description: Note = ""
    origin: Literal["supplied", "generated"] = "supplied"

    @model_validator(mode="after")
    def _sourced(self) -> Candidate:
        if self.attributes and not self.attribute_source.strip():
            raise ValueError(f"candidate {self.id}: supplied attributes need attribute_source")
        for k in (*self.values, *self.attributes):
            _name(k)
        return self


class Generation(Spec):
    """Candidate generation from design-variable bounds (a grid of levels per variable). The
    generated candidates are sample points, not optimised designs."""

    method: Literal["bounds_grid"] = "bounds_grid"
    levels: int = Field(default=3, ge=2, le=3)
    max_candidates: int = Field(default=6, ge=1, le=12)


MAX_CANDIDATES = 12


class EngineeringProblem(Spec):
    schema_version: Literal["engineering.problem.v0"] = "engineering.problem.v0"
    name: Annotated[str, Field(min_length=1, max_length=120)]
    statement: Annotated[str, Field(min_length=1, max_length=4000)]
    domain: Domain = "general"
    objectives: list[Objective] = Field(default_factory=list, max_length=10)
    requirements: list[Requirement] = Field(default_factory=list, max_length=40)
    constraints: list[Constraint] = Field(default_factory=list, max_length=40)
    design_variables: list[DesignVariable] = Field(default_factory=list, max_length=10)
    parameters: list[Parameter] = Field(default_factory=list, max_length=40)
    assumptions: list[Assumption] = Field(default_factory=list, max_length=30)
    required_outputs: list[VarName] = Field(default_factory=list, max_length=30)
    acceptance_criteria: list[AcceptanceCriterion] = Field(default_factory=list, max_length=30)
    verification_methods: list[Method] = Field(default_factory=list, max_length=6)
    model: Model = Model()
    candidates: list[Candidate] = Field(default_factory=list, max_length=MAX_CANDIDATES)
    generation: Generation | None = None
    metadata: dict[Annotated[str, Field(max_length=40)], Note] = Field(
        default_factory=dict, max_length=20
    )

    @model_validator(mode="after")
    def _consistent(self) -> EngineeringProblem:
        problems: list[str] = []
        # names: one meaning per name
        named: list[tuple[str, str]] = [
            *((p.name, "parameter") for p in self.parameters),
            *((d.name, "design variable") for d in self.design_variables),
            *((d.name, "definition") for d in self.model.definitions),
            *((m.name, "metric") for m in self.model.metrics),
        ]
        if self.model.dynamics is not None:
            named += [(s.name, "state") for s in self.model.dynamics.states]
            named.append((self.model.dynamics.independent_variable, "independent variable"))
        seen: dict[str, str] = {}
        for n, kind in named:
            if n in seen:
                problems.append(f"{n} is declared twice ({seen[n]} and {kind})")
            seen[n] = kind
        # ids: unique across every kind
        ids = [
            *(o.id for o in self.objectives),
            *(r.id for r in self.requirements),
            *(c.id for c in self.constraints),
            *(a.id for a in self.assumptions),
            *(a.id for a in self.acceptance_criteria),
        ]
        dup = sorted({i for i in ids if ids.count(i) > 1})
        if dup:
            problems.append(f"duplicate ids: {', '.join(dup)}")
        req = {r.id for r in self.requirements}
        linked: list[Constraint | AcceptanceCriterion] = [
            *self.constraints,
            *self.acceptance_criteria,
        ]
        for lc in linked:
            if lc.requirement is not None and lc.requirement not in req:
                problems.append(f"{lc.id} refers to unknown requirement {lc.requirement}")
        asm = {a.id for a in self.assumptions}
        for p in self.parameters:
            if p.assumption is not None and p.assumption not in asm:
                problems.append(f"parameter {p.name} refers to unknown assumption {p.assumption}")
        # candidates
        cids = [c.id for c in self.candidates]
        if len(set(cids)) != len(cids):
            problems.append("candidate ids must be unique")
        dvs = {d.name for d in self.design_variables}
        for c in self.candidates:
            extra = sorted(set(c.values) - dvs)
            if extra:
                problems.append(f"candidate {c.id} sets undeclared design variables: {extra}")
            clash = sorted(set(c.attributes) & (set(seen) | {"cost"}))
            if clash:
                problems.append(f"candidate {c.id} attributes reuse declared names: {clash}")
        # expressions must parse (unknown symbols are reported by the analysis, not here)
        texts = [(d.name, d.expression) for d in self.model.definitions]
        if self.model.dynamics is not None:
            texts += [(f"d{k}/dt", v) for k, v in self.model.dynamics.equations.items()]
        for label, text in texts:
            try:
                parse(text, STANDARD)
            except ComputeError as exc:
                problems.append(f"{label}: {exc.message}")
        for m in self.model.metrics:
            dyn = self.model.dynamics
            if dyn is not None and m.state not in {s.name for s in dyn.states}:
                problems.append(f"metric {m.name} reads unknown state {m.state}")
        if problems:
            raise ValueError("; ".join(problems[:20]))
        return self

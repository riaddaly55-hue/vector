"""The discovery specification (``discovery.problem.v0``): strict, versioned, validated.

Every knowledge item states its epistemic kind and provenance; the kinds are never
converted into one another by the engine:

| kind | meaning | required provenance |
|---|---|---|
| ``established`` | accepted as known in this project | the user, or a user-confirmed memory |
| ``source_supported`` | a claim a source supports | research evidence, or a cited ``ref`` |
| ``derived`` | concluded from items or a computation | ``derived_from``, or a computation |
| ``assumption`` | taken as true without support here | any |
| ``hypothesis`` | a proposed explanation, unverified | any |
| ``unknown`` | an explicitly unknown quantity or matter | any |
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from vector.memory.cues import polarity as cue_polarity

SCHEMA = "discovery.problem.v0"
Kind = Literal["established", "source_supported", "derived", "assumption", "hypothesis", "unknown"]
KINDS: tuple[str, ...] = (
    "established",
    "source_supported",
    "derived",
    "assumption",
    "hypothesis",
    "unknown",
)
SourceKind = Literal[
    "user",
    "research_evidence",
    "research_claim",
    "research_contradiction",
    "research_gap",
    "research_hypothesis",
    "memory",
    "computation",
    "engineering_analysis",
    "programming_record",
    "discovery",
]
Domain = Literal[
    "physics",
    "chemistry",
    "biology",
    "earth_science",
    "mathematics",
    "engineering",
    "materials",
    "software",
    "data",
    "other",
]
# How a knowledge item or dataset was obtained (Day 18). Only "experimental" (the factor was
# manipulated) can support a causal reading; "observational" data shows association at most.
Design = Literal["observational", "experimental", "computational", "theoretical", "review"]
_IDENT = r"^[A-Za-z][A-Za-z0-9_]{0,23}$"
_EXTERNAL = {"research_evidence", "research_claim", "research_contradiction"}
_DERIVING = {"computation", "engineering_analysis", "programming_record", "discovery"}
_NAMES = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_FUNCS = {
    "sin",
    "cos",
    "tan",
    "exp",
    "log",
    "ln",
    "sqrt",
    "abs",
    "pi",
    "e",
    "asin",
    "acos",
    "atan",
    "sinh",
    "cosh",
    "tanh",
    "min",
    "max",
    "pow",
    "t",
}


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Provenance(_M):
    source: SourceKind
    ref: str | None = Field(default=None, max_length=300)  # record id, citation or note
    note: str = Field(default="", max_length=500)
    epistemic: str | None = Field(default=None, max_length=40)  # memory: its epistemic label


class Measurement(_M):
    quantity: str = Field(pattern=_IDENT)
    value: float
    unit: str | None = Field(default=None, max_length=40)
    uncertainty: float | None = Field(default=None, ge=0)
    conditions: str = Field(default="", max_length=300)


class KnowledgeItem(_M):
    id: str = Field(pattern=r"^K[A-Za-z0-9_.-]{1,40}$")
    kind: Kind
    statement: str = Field(min_length=1, max_length=2000)
    variables: list[str] = Field(default_factory=list, max_length=12)
    measurements: list[Measurement] = Field(default_factory=list, max_length=50)
    polarity: Literal["increase", "decrease", "null", "neutral"] | None = None
    derived_from: list[str] = Field(default_factory=list, max_length=20)
    conflicts_with: list[str] = Field(default_factory=list, max_length=20)
    conditions: str = Field(default="", max_length=300)
    provenance: list[Provenance] = Field(min_length=1, max_length=10)
    # How the evidence was obtained (Day 18, optional). Only an "experimental" design (an
    # intervention on the factor) can support a causal reading; None means "not stated".
    design: Design | None = None

    @field_validator("variables")
    @classmethod
    def _vars(cls, v: list[str]) -> list[str]:
        for x in v:
            if not re.match(_IDENT, x):
                raise ValueError(f"variable {x!r} must be an identifier")
        return list(dict.fromkeys(v))

    @model_validator(mode="after")
    def _kind_needs_provenance(self) -> KnowledgeItem:
        sources = {p.source for p in self.provenance}
        if self.kind == "established":
            ok = "user" in sources or any(
                p.source == "memory" and p.epistemic in ("user_confirmed", "user_stated")
                for p in self.provenance
            )
            if not ok:
                raise ValueError(
                    "an established item needs the user or a user-confirmed memory as provenance"
                )
        if self.kind == "source_supported" and not (
            sources & _EXTERNAL or any(p.source == "user" and p.ref for p in self.provenance)
        ):
            raise ValueError(
                "a source_supported item needs research evidence or a cited source (ref)"
            )
        if self.kind == "derived" and not (self.derived_from or sources & _DERIVING):
            raise ValueError("a derived item needs derived_from items or a computation record")
        return self

    def effective_polarity(self) -> str:
        return self.polarity or cue_polarity(self.statement)


class Question(_M):
    id: str = Field(pattern=r"^Q[A-Za-z0-9_.-]{1,40}$")
    text: str = Field(min_length=1, max_length=1000)
    variables: list[str] = Field(default_factory=list, max_length=12)


class Model(_M):
    """A candidate mathematical model: algebraic (``target = expression``) or an ODE system."""

    id: str = Field(pattern=r"^M[A-Za-z0-9_.-]{1,40}$")
    name: str = Field(min_length=1, max_length=200)
    kind: Literal["algebraic", "ode"] = "algebraic"
    target: str = Field(pattern=_IDENT)  # algebraic: the output; ode: the observed state
    expression: str | None = Field(default=None, max_length=2000)
    equations: dict[str, str] = Field(default_factory=dict, max_length=12)  # ode: state -> rhs
    initial: dict[str, float] = Field(default_factory=dict, max_length=12)
    parameters: dict[str, float] = Field(default_factory=dict, max_length=40)
    independent_variable: str = Field(default="t", pattern=_IDENT)
    assumptions: list[str] = Field(default_factory=list, max_length=20)
    limitations: list[str] = Field(default_factory=list, max_length=20)
    provenance: list[Provenance] = Field(min_length=1, max_length=10)

    @model_validator(mode="after")
    def _shape(self) -> Model:
        if self.kind == "algebraic" and not self.expression:
            raise ValueError("an algebraic model needs an expression")
        if self.kind == "ode":
            if not self.equations or self.target not in self.equations:
                raise ValueError("an ODE model needs equations, including one for its target")
            missing = set(self.equations) - set(self.initial)
            if missing:
                raise ValueError(f"initial values missing for {sorted(missing)}")
        return self

    def inputs(self) -> list[str]:
        """Free names of the model (excluding its target, states and parameters)."""
        text = self.expression or " ".join(self.equations.values())
        names = dict.fromkeys(n for n in _NAMES.findall(text) if n.lower() not in _FUNCS)
        drop = {self.target, *self.equations, *self.parameters, self.independent_variable}
        return [n for n in names if n not in drop]


class Dataset(_M):
    id: str = Field(pattern=r"^D[A-Za-z0-9_.-]{1,40}$")
    name: str = Field(min_length=1, max_length=200)
    columns: dict[str, list[float | None]] = Field(min_length=1, max_length=20)
    units: dict[str, str] = Field(default_factory=dict)
    conditions: str = Field(default="", max_length=300)
    provenance: list[Provenance] = Field(min_length=1, max_length=10)
    design: Design | None = None  # Day 18: observational data cannot establish causation

    @model_validator(mode="after")
    def _columns(self) -> Dataset:
        lengths = {len(v) for v in self.columns.values()}
        if len(lengths) != 1:
            raise ValueError("dataset columns must have the same length")
        n = lengths.pop()
        if n < 1 or n * len(self.columns) > 20_000:
            raise ValueError("dataset must have 1..20000 values in total")
        for c in self.columns:
            if not re.match(_IDENT, c):
                raise ValueError(f"column {c!r} must be an identifier")
        return self

    def rows(self) -> int:
        return len(next(iter(self.columns.values())))


class Cost(_M):
    method: Literal["computation", "simulation", "literature", "measurement", "experiment"]
    value: float = Field(ge=0)
    unit: str = Field(min_length=1, max_length=40)
    source: str = Field(min_length=1, max_length=300)


class DiscoverySpec(_M):
    schema_version: Literal["discovery.problem.v0"] = "discovery.problem.v0"
    objective: str = Field(min_length=1, max_length=4000)
    domain: Domain = "other"
    context: str = Field(default="", max_length=4000)
    language: Literal["en", "ar"] = "en"
    knowledge: list[KnowledgeItem] = Field(default_factory=list, max_length=300)
    limitations: list[str] = Field(default_factory=list, max_length=30)
    open_questions: list[Question] = Field(default_factory=list, max_length=30)
    constraints: list[str] = Field(default_factory=list, max_length=30)
    desired_outcomes: list[str] = Field(default_factory=list, max_length=20)
    models: list[Model] = Field(default_factory=list, max_length=12)
    datasets: list[Dataset] = Field(default_factory=list, max_length=8)
    capabilities: list[str] | None = Field(default=None, max_length=40)  # None: all known
    costs: list[Cost] = Field(default_factory=list, max_length=10)
    tolerance: float = Field(default=0.05, gt=0, le=1)  # relative agreement for comparisons
    engineering_problem: dict[str, Any] | None = None
    programming_path: str | None = Field(default=None, max_length=1024)
    # Day 18: human-readable labels for identifiers (e.g. Arabic names of variables).
    glossary: dict[str, str] = Field(default_factory=dict, max_length=60)

    @field_validator("glossary")
    @classmethod
    def _glossary(cls, v: dict[str, str]) -> dict[str, str]:
        for k, label in v.items():
            if not re.match(_IDENT, k) or not 0 < len(label) <= 200:
                raise ValueError(f"glossary entry {k!r} needs an identifier and a 1-200 char label")
        return v

    @model_validator(mode="after")
    def _references(self) -> DiscoverySpec:
        ids: list[str] = [
            *(k.id for k in self.knowledge),
            *(q.id for q in self.open_questions),
            *(m.id for m in self.models),
            *(d.id for d in self.datasets),
        ]
        dup = {i for i in ids if ids.count(i) > 1}
        if dup:
            raise ValueError(f"duplicate ids: {sorted(dup)}")
        known = {k.id for k in self.knowledge}
        for k in self.knowledge:
            bad = [x for x in (*k.derived_from, *k.conflicts_with) if x not in known or x == k.id]
            if bad:
                raise ValueError(f"{k.id} references unknown items {bad}")
        return self

    def item(self, item_id: str) -> KnowledgeItem | None:
        return next((k for k in self.knowledge if k.id == item_id), None)

    def variables(self) -> list[str]:
        out: dict[str, None] = {}
        for k in self.knowledge:
            out.update(dict.fromkeys(k.variables))
            out.update(dict.fromkeys(m.quantity for m in k.measurements))
        for q in self.open_questions:
            out.update(dict.fromkeys(q.variables))
        for m in self.models:
            out.update(dict.fromkeys([m.target, *m.inputs()]))
        for d in self.datasets:
            out.update(dict.fromkeys(d.columns))
        return list(out)

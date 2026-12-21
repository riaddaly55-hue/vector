"""Structural optimization specs (Directive #4 capability 3). Data only, validated here.

Three problem kinds, each checked against an independent reference where one exists:

* ``truss``     minimum-weight sizing of a 2D pin-jointed truss under stress (and optional
                displacement) limits, several load cases; SLSQP on member areas. Generic
                benchmarks: the three-bar truss and the ten-bar truss (with stress and
                displacement limits, or stress limits only).
* ``topology``  2D minimum-compliance topology optimization (SIMP, density filter, Heaviside
                projection with continuation, optimality-criteria update). Generic benchmarks:
                MBB half-beam, cantilever, and a tie bar with a closed-form optimum.
* ``fea_sizing`` one template dimension sized so a 3D FEA result meets a limit (e.g. the
                cantilever height that keeps the tip deflection at 1 mm), by safeguarded
                secant iterations on real gmsh + CalculiX runs.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

# kept small: SLSQP differentiates the constraints by finite differences (one FEM solve per
# variable), which must fit the worker's time limit
MAX_NODES = 30
MAX_MEMBERS = 40
MAX_CASES = 4
MAX_ELEMENTS = 12_000

Num = Annotated[float, Field(ge=-1e6, le=1e6, allow_inf_nan=False)]
Pos = Annotated[float, Field(ge=1e-9, le=1e9, allow_inf_nan=False)]


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NodeSupport(_M):
    node: Annotated[int, Field(ge=0, lt=MAX_NODES)]
    dofs: Literal["xy", "x", "y"] = "xy"


class NodeLoad(_M):
    node: Annotated[int, Field(ge=0, lt=MAX_NODES)]
    fx: Num = 0.0
    fy: Num = 0.0


class TrussSpec(_M):
    """Consistent units are the caller's (the ten-bar benchmark uses in, kip, ksi, lb/in³)."""

    benchmark: Literal["three_bar", "ten_bar", "ten_bar_stress"] | None = None
    nodes: list[tuple[Num, Num]] = Field(default_factory=list, max_length=MAX_NODES)
    members: list[tuple[int, int]] = Field(default_factory=list, max_length=MAX_MEMBERS)
    supports: list[NodeSupport] = Field(default_factory=list, max_length=MAX_NODES)
    load_cases: list[list[NodeLoad]] = Field(default_factory=list, max_length=MAX_CASES)
    youngs_modulus: Pos = 1.0
    density: Pos = 1.0
    allowable_stress: Pos = 1.0
    allowable_compression: Pos | None = None  # None = same as tension
    area_min: Pos = 1e-4
    area_max: Pos = 1e4
    displacement_limit: Pos | None = None
    # optional design-variable linking: groups[i] = variable index of member i
    groups: list[Annotated[int, Field(ge=0, lt=MAX_MEMBERS)]] | None = None

    @model_validator(mode="after")
    def _consistent(self) -> TrussSpec:
        if self.benchmark is not None:
            if self.nodes or self.members or self.supports or self.load_cases:
                raise ValueError("a benchmark has fixed geometry and loads")
            return self
        n = len(self.nodes)
        if n < 2 or not self.members or not self.supports or not self.load_cases:
            raise ValueError("a truss needs nodes, members, supports and at least one load case")
        for i, j in self.members:
            if not (0 <= i < n and 0 <= j < n) or i == j:
                raise ValueError(f"member ({i}, {j}) must join two different existing nodes")
        if any(s.node >= n for s in self.supports) or any(
            ld.node >= n for case in self.load_cases for ld in case
        ):
            raise ValueError("a support or load names a node that does not exist")
        if not all(self.load_cases):
            raise ValueError("every load case needs at least one load")
        if self.area_min >= self.area_max:
            raise ValueError("area_min must be below area_max")
        if self.area_max / self.area_min > 1e8:
            raise ValueError("area_max / area_min may be at most 1e8")
        if self.groups is not None and len(self.groups) != len(self.members):
            raise ValueError("groups needs one variable index per member")
        return self


class TopologySpec(_M):
    problem: Literal["mbb", "cantilever", "tie_bar"] = "mbb"
    nelx: Annotated[int, Field(ge=10, le=240)] = 60
    nely: Annotated[int, Field(ge=5, le=120)] = 20
    volume_fraction: Annotated[float, Field(ge=0.05, le=0.9)] = 0.5
    penal: Annotated[float, Field(ge=1.0, le=5.0)] = 3.0
    filter_radius: Annotated[float, Field(ge=1.0, le=8.0)] = 1.5  # in elements
    projection: bool = True
    max_iterations: Annotated[int, Field(ge=10, le=600)] = 400

    @model_validator(mode="after")
    def _size(self) -> TopologySpec:
        if self.nelx * self.nely > MAX_ELEMENTS:
            raise ValueError(f"at most {MAX_ELEMENTS} elements (nelx x nely)")
        if self.problem == "tie_bar":
            # the closed form needs a bar of whole elements that exactly uses the volume
            h = self.volume_fraction * self.nely
            if abs(h - round(h)) > 1e-9 or round(h) < 2:
                raise ValueError(
                    "the tie bar needs volume_fraction × nely to be a whole number ≥ 2 "
                    "(e.g. 60 × 30 at 0.3)"
                )
        return self


class SizingSpec(_M):
    template: Literal["cantilever"] = "cantilever"
    params: dict[str, float] = Field(default_factory=dict)
    material: str | None = Field(default=None, max_length=48)
    variable: Literal["height", "width"] = "height"
    quantity: Literal["max_displacement_mm", "max_von_mises_away_from_supports_mpa"] = (
        "max_displacement_mm"
    )
    limit: Pos = 1.0
    lower: Pos = 5.0
    upper: Pos = 100.0
    tolerance_pct: Annotated[float, Field(ge=0.1, le=5.0)] = 0.5
    max_runs: Annotated[int, Field(ge=3, le=10)] = 8

    @model_validator(mode="after")
    def _bounds(self) -> SizingSpec:
        if self.lower >= self.upper:
            raise ValueError("lower must be below upper")
        if self.variable in self.params:
            raise ValueError(f"'{self.variable}' is the design variable; do not also fix it")
        return self


class OptSpec(_M):
    kind: Literal["truss", "topology", "fea_sizing"]
    truss: TrussSpec | None = None
    topology: TopologySpec | None = None
    sizing: SizingSpec | None = None

    @model_validator(mode="after")
    def _one(self) -> OptSpec:
        given = {
            "truss": self.truss,
            "topology": self.topology,
            "fea_sizing": self.sizing,
        }
        if given[self.kind] is None:
            # the default problem of each kind is its first benchmark
            if self.kind == "truss":
                self.truss = TrussSpec(benchmark="three_bar")
            elif self.kind == "topology":
                self.topology = TopologySpec()
            else:
                self.sizing = SizingSpec()
        others = [k for k, v in given.items() if k != self.kind and v is not None]
        if others:
            raise ValueError(f"'{self.kind}' takes no {others[0]} spec")
        return self

"""The thermal simulation specification (``simulation.thermal.v0``).

Heat conduction in a 1D slab ``0 <= x <= length`` or a 2D rectangle ``0 <= x <= length``,
``0 <= y <= height``: steady or transient, constant isotropic conductivity, optional uniform
volumetric heat generation, and on each boundary a fixed temperature, a heat flux or
convection to an ambient temperature.

Units are SI and fixed: metres, seconds, watts, kelvin (temperatures may be given in kelvin or
degrees Celsius: the equations are linear in temperature, so only differences matter; the
``temperature_unit`` field records which). Conductivity W/(m K), density kg/m^3, specific heat
J/(kg K), heat flux W/m^2 (positive *into* the body), heat transfer coefficient W/(m^2 K),
generation W/m^3. In 1D, heat flows are per square metre of cross-section (W/m^2); in 2D per
metre of depth (W/m).
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, model_validator

from vector.scientific.specs import Spec

SCHEMA = "simulation.thermal.v0"
MAX_NODES_1D = 5001
MAX_NODES_2D = 10_201  # 101 x 101
MAX_STEPS = 100_000

Label = Annotated[str, Field(min_length=1, max_length=80)]
Temperature = Annotated[float, Field(ge=-1e6, le=1e6, allow_inf_nan=False)]
Length = Annotated[float, Field(gt=0, le=1e4, allow_inf_nan=False)]


class Fixed(Spec):
    """Dirichlet: the boundary is held at ``temperature``."""

    type: Literal["temperature"]
    temperature: Temperature


class Flux(Spec):
    """Neumann: a heat flux ``flux`` (W/m^2) enters the body through the boundary
    (0 = insulated)."""

    type: Literal["heat_flux"]
    flux: Annotated[float, Field(ge=-1e9, le=1e9, allow_inf_nan=False)] = 0.0


class Convection(Spec):
    """Robin: heat flux ``h (ambient - T)`` enters the body."""

    type: Literal["convection"]
    h: Annotated[float, Field(gt=0, le=1e7, allow_inf_nan=False)]
    ambient: Temperature


Boundary = Annotated[Fixed | Flux | Convection, Field(discriminator="type")]


class Material(Spec):
    conductivity: Annotated[float, Field(gt=0, le=1e5, allow_inf_nan=False)]  # W/(m K)
    density: Annotated[float, Field(gt=0, le=1e6, allow_inf_nan=False)] | None = None
    specific_heat: Annotated[float, Field(gt=0, le=1e7, allow_inf_nan=False)] | None = None
    description: Annotated[str, Field(max_length=200)] = ""


class Boundaries(Spec):
    left: Boundary  # x = 0
    right: Boundary  # x = length
    bottom: Boundary | None = None  # y = 0 (2D)
    top: Boundary | None = None  # y = height (2D)


class Probe(Spec):
    x: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    y: Annotated[float, Field(ge=0, allow_inf_nan=False)] = 0.0


class ThermalSpec(Spec):
    """Finite-volume (vertex-centred) heat conduction on a uniform grid."""

    schema_version: Literal["simulation.thermal.v0"] = "simulation.thermal.v0"
    name: Label
    units: Literal["SI"] = "SI"
    temperature_unit: Literal["K", "degC"] = "K"
    dimension: Literal[1, 2] = 1
    analysis: Literal["steady", "transient"] = "steady"
    length: Length  # m, x extent
    height: Length | None = None  # m, y extent (2D)
    nx: int = Field(default=51, ge=3, le=MAX_NODES_1D)  # grid nodes along x, boundaries included
    ny: int | None = Field(default=None, ge=3, le=1001)
    material: Material
    heat_generation: Annotated[float, Field(ge=-1e12, le=1e12, allow_inf_nan=False)] = 0.0
    boundaries: Boundaries
    initial_temperature: Temperature | None = None  # transient: uniform initial field
    time_step: Annotated[float, Field(gt=0, le=1e9, allow_inf_nan=False)] | None = None  # s
    steps: int | None = Field(default=None, ge=1, le=MAX_STEPS)
    scheme: Literal["implicit_euler", "crank_nicolson", "explicit_euler"] = "implicit_euler"
    probes: list[Probe] = Field(default_factory=list, max_length=10)
    history_points: int = Field(default=50, ge=2, le=500)
    check_tolerance: float = Field(default=1e-2, gt=0, le=0.5)
    refinement_check: bool = True
    metadata: dict[Annotated[str, Field(max_length=40)], Annotated[str, Field(max_length=200)]] = (
        Field(default_factory=dict, max_length=20)
    )

    @model_validator(mode="after")
    def _consistent(self) -> ThermalSpec:
        b = self.boundaries
        if self.dimension == 2:
            if self.height is None or self.ny is None:
                raise ValueError("a 2D model needs height and ny")
            if b.bottom is None or b.top is None:
                raise ValueError("a 2D model needs bottom and top boundary conditions")
            if self.nx * self.ny > MAX_NODES_2D:
                raise ValueError(f"{self.nx} x {self.ny} nodes; at most {MAX_NODES_2D} in 2D")
        else:
            if self.height is not None or self.ny is not None:
                raise ValueError("height and ny are for 2D models (dimension = 2)")
            if b.bottom is not None or b.top is not None:
                raise ValueError("bottom and top boundaries are for 2D models")
        sides = [s for s in (b.left, b.right, b.bottom, b.top) if s is not None]
        if self.analysis == "steady":
            if not any(isinstance(s, Fixed | Convection) for s in sides):
                raise ValueError(
                    "a steady problem needs at least one temperature or convection boundary: "
                    "with heat-flux boundaries only, the temperature level is undetermined"
                )
            for f in ("initial_temperature", "time_step", "steps"):
                if getattr(self, f) is not None:
                    raise ValueError(f"{f} is for transient analyses")
        else:
            missing = [
                f for f in ("initial_temperature", "time_step", "steps") if getattr(self, f) is None
            ]
            if self.material.density is None or self.material.specific_heat is None:
                missing.append("material.density and material.specific_heat")
            if missing:
                raise ValueError(f"a transient analysis needs: {', '.join(missing)}")
        for p in self.probes:
            if p.x > self.length or p.y > (self.height or 0.0):
                raise ValueError(f"probe ({p.x}, {p.y}) lies outside the domain")
        return self

    @property
    def total_time(self) -> float:
        return (self.time_step or 0.0) * (self.steps or 0)

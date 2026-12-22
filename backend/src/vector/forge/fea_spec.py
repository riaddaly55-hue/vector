"""Specifications for 3D finite-element analyses (data only, validated before the worker runs).

An analysis is a solid (a ``PartSpec`` built by the CAD engine, or a generic textbook benchmark
``template``), a material from the materials database (or explicit E / nu / density), supports
and loads applied to faces chosen with CadQuery face selectors, and a mesh size.

Units: millimetres, newtons, megapascals (N/mm²); density in kg/m³ (converted for the solver).

Face selectors are CadQuery selectors; ``A then B`` applies B to the faces A selected (e.g.
``%CYLINDER then <X``: of the cylindrical faces, the one with the lowest centre x).

Templates are generic engineering benchmarks with closed-form references:

* ``cantilever``       a rectangular beam clamped at x = 0 with a transverse tip load: tip
                       deflection (Euler-Bernoulli and Timoshenko), bending stress at mid-span,
                       first bending frequency (modal);
* ``plate_with_hole``  a plate with a central hole in uniaxial tension: stress concentration
                       factor against Heywood's finite-width formula (Peterson).
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from vector.forge.cad_spec import PartSpec, selector

Pos = Annotated[float, Field(gt=0, le=100_000, allow_inf_nan=False)]
Force = Annotated[float, Field(ge=-1e9, le=1e9, allow_inf_nan=False)]
MAX_SUPPORTS = 12
MAX_LOADS = 12
MAX_NODES = 250_000


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Support(_M):
    """Faces whose nodes are held: all three translations, or only the listed ones."""

    faces: str
    dofs: Literal["xyz", "x", "y", "z", "xy", "yz", "xz"] = "xyz"

    _sel = field_validator("faces")(selector)


class ForceLoad(_M):
    """A total force (N) spread over the faces as a uniform traction."""

    kind: Literal["force"] = "force"
    faces: str
    vector: tuple[Force, Force, Force]

    _sel = field_validator("faces")(selector)


class PressureLoad(_M):
    """A normal pressure (MPa); positive pushes into the surface, negative pulls."""

    kind: Literal["pressure"] = "pressure"
    faces: str
    value: Annotated[float, Field(ge=-1e5, le=1e5, allow_inf_nan=False)]

    _sel = field_validator("faces")(selector)


Load = Annotated[ForceLoad | PressureLoad, Field(discriminator="kind")]


class Refine(_M):
    """A smaller element size near the selected faces."""

    faces: str
    size_mm: Pos

    _sel = field_validator("faces")(selector)


class CantileverParams(_M):
    length: Pos = 200.0
    width: Pos = 20.0  # along y
    height: Pos = 20.0  # along z (load direction)
    load_n: Annotated[float, Field(gt=0, le=1e8)] = 1000.0  # downward (-z) at the free end


class PlateHoleParams(_M):
    length: Pos = 400.0  # along x (load direction)
    width: Pos = 100.0
    thickness: Pos = 5.0
    hole_diameter: Pos = 20.0
    stress_mpa: Annotated[float, Field(gt=0, le=1e4)] = 50.0  # remote tension on the gross area

    @model_validator(mode="after")
    def _fits(self) -> PlateHoleParams:
        if self.hole_diameter >= 0.7 * self.width:
            raise ValueError("the hole must be smaller than 0.7 x the plate width")
        if self.length < 2 * self.width:
            raise ValueError("the plate must be at least twice as long as it is wide")
        return self


# the arm link load case (D5 item F): arm horizontal, J2 holds the link, J3 carries the distal arm
ARM_LINK_GEOMETRY = ("upper_arm_length", "arm_width", "housing_fillet", "forearm_length")
ARM_LINK_PARAMS: dict[str, tuple[float, float, float, str, str]] = {
    "payload_kg": (
        0.5,
        0.0,
        3.0,
        "kg",
        "Payload at the tool flange (the arm's own masses come from the built design)",
    ),
    "dynamic_factor": (2.0, 1.0, 5.0, "", "Acceleration / impact factor on the weight"),
}


class FeaSpec(_M):
    analysis: Literal["static", "modal"] = "static"
    part: PartSpec | None = None
    template: Literal["cantilever", "plate_with_hole", "nafems_le1", "arm6_upper_arm"] | None = None
    params: dict[str, float] = Field(default_factory=dict)
    material: str | None = Field(default=None, max_length=48)
    youngs_modulus_mpa: Annotated[float, Field(gt=0, le=2e6)] | None = None
    poisson: Annotated[float, Field(ge=0, lt=0.5)] | None = None
    density_kg_m3: Annotated[float, Field(gt=0, le=30_000)] | None = None
    supports: list[Support] = Field(default_factory=list, max_length=MAX_SUPPORTS)
    loads: list[Load] = Field(default_factory=list, max_length=MAX_LOADS)
    # None = the template default, or for a part half its smallest bounding-box side (at least
    # diagonal / 60)
    mesh_size_mm: Pos | None = None
    refine: list[Refine] = Field(default_factory=list, max_length=8)
    modes: Annotated[int, Field(ge=1, le=20)] = 6
    convergence: bool = True  # solve again on a finer mesh and compare

    @model_validator(mode="after")
    def _one_geometry(self) -> FeaSpec:
        if (self.part is None) == (self.template is None):
            raise ValueError("give exactly one of 'part' or 'template'")
        if self.template == "cantilever":
            CantileverParams.model_validate(self.params)
        elif self.template == "plate_with_hole":
            PlateHoleParams.model_validate(self.params)
        elif self.template == "arm6_upper_arm":
            from vector.forge.designs import arm6, bounded

            bounded(self.params, ARM_LINK_PARAMS | {k: arm6.PARAMS[k] for k in ARM_LINK_GEOMETRY})
            if self.analysis != "static":
                raise ValueError("the arm link case is a static analysis")
        elif self.template == "nafems_le1":
            if self.params:
                raise ValueError("the NAFEMS LE1 benchmark has fixed dimensions (no params)")
            if self.analysis != "static":
                raise ValueError("the NAFEMS LE1 benchmark is a static analysis")
        elif self.params:
            raise ValueError("'params' only applies to a template")
        if self.part is not None:
            if not self.supports:
                raise ValueError("at least one support is needed")
            if self.analysis == "static" and not self.loads:
                raise ValueError("a static analysis needs at least one load")
        no_material = self.material is None and self.youngs_modulus_mpa is None
        if no_material and self.part is not None and self.part.material is None:
            raise ValueError("give a material (database id) or youngs_modulus_mpa")
        return self

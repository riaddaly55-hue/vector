"""Requests and tables for drawings and manufacture (pure data, no CAD engine).

Tolerances: ISO 2768-1 (general, linear) and ISO 286-1 (grades IT6 to IT9, basic hole H), both as
the usual textbook tables print them for the sizes covered here.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from vector.forge.cad_spec import PartSpec

#: upper end of the size range (mm): deviation ± (mm)
GENERAL: dict[str, list[tuple[float, float]]] = {
    "f": [(6, 0.05), (30, 0.1), (120, 0.15), (400, 0.2), (1000, 0.3), (2000, 0.5)],
    "m": [(6, 0.1), (30, 0.2), (120, 0.3), (400, 0.5), (1000, 0.8), (2000, 1.2)],
    "c": [(3, 0.2), (6, 0.3), (30, 0.5), (120, 0.8), (400, 1.2), (1000, 2.0), (2000, 3.0)],
}
_SIZES = (3, 6, 10, 18, 30, 50, 80, 120, 180, 250)
_IT = {
    "H6": (6, 8, 9, 11, 13, 16, 19, 22, 25, 29),
    "H7": (10, 12, 15, 18, 21, 25, 30, 35, 40, 46),
    "H8": (14, 18, 22, 27, 33, 39, 46, 54, 63, 72),
    "H9": (25, 30, 36, 43, 52, 62, 74, 87, 100, 115),
}
Class = Literal["f", "m", "c"]
Fit = Literal["H6", "H7", "H8", "H9"]


def general(size: float, grade: str) -> float | None:
    """General tolerance ± in mm for a length, or None outside the table."""
    if size < 0.5:
        return None
    return next((d for top, d in GENERAL[grade] if size <= top), None)


def hole(size: float, fit: str) -> float | None:
    """Upper deviation of a basic hole in mm (the lower one is zero)."""
    return next((it / 1000 for top, it in zip(_SIZES, _IT[fit], strict=True) if size <= top), None)


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DrawingSpec(_M):
    part: PartSpec
    title: str = Field(default="", max_length=60, pattern=r"^[^<>&\x00-\x1f]*$")
    tolerance: Class = "m"
    # nominal hole diameter (mm) as text: fit, e.g. {"10": "H7"}
    fits: dict[Annotated[str, Field(pattern=r"^\d{1,3}(\.\d{1,3})?$")], Fit] = Field(
        default_factory=dict, max_length=12
    )
    sheet: Literal["A3", "A4"] = "A3"


class MakeSpec(_M):
    part: PartSpec
    process: Literal["milling", "printing"] = "milling"
    quantity: Annotated[int, Field(ge=1, le=10_000)] = 1
    rate_per_h: Annotated[float, Field(ge=1, le=1000)] = 60.0  # machine and operator, USD
    setup_min: Annotated[float, Field(ge=0, le=600)] = 20.0  # per clamping, once per batch
    prepare_min: Annotated[float, Field(ge=0, le=6000)] = 45.0  # programming, once per batch
    smallest_tool_mm: Annotated[float, Field(ge=0.2, le=20)] = 3.0
    thinnest_wall_mm: Annotated[float, Field(ge=0.1, le=20)] | None = None
    infill: Annotated[float, Field(ge=0.05, le=1)] = 0.4  # printing
    flow_mm3_s: Annotated[float, Field(ge=0.5, le=100)] = 8.0  # printing


Up = Literal["+z", "-z", "+x", "-x", "+y", "-y"]
Plastic = Literal["PLA", "PETG", "ABS", "ASA", "TPU", "PA"]
#: nozzle °C, bed °C, density g/cm³, usual price USD/kg, cooling fan: typical values of rolls
PLASTICS: dict[str, tuple[int, int, float, float, bool]] = {
    "PLA": (210, 60, 1.24, 20, True),
    "PETG": (240, 80, 1.27, 22, True),
    "ABS": (245, 100, 1.04, 20, False),
    "ASA": (250, 100, 1.07, 27, False),
    "TPU": (225, 45, 1.21, 32, True),
    "PA": (260, 80, 1.12, 45, False),
}
#: words of the material name: cutting speed m/min, feed per tooth as share of the cutter
#: diameter, step down as share of it, cutting pressure N/mm²: usual values for carbide end mills
CUTTING: list[tuple[str, float, float, float, float]] = [
    ("stainless", 60, 0.004, 0.15, 2300),
    ("titanium", 45, 0.004, 0.15, 1700),
    ("steel", 90, 0.005, 0.2, 1900),
    ("brass", 150, 0.007, 0.4, 900),
    ("copper", 150, 0.006, 0.3, 1100),
    ("alumin", 220, 0.008, 0.5, 800),
    ("magnesium", 250, 0.009, 0.5, 500),
    ("polymer", 200, 0.015, 0.8, 150),
]


class SliceSpec(_M):
    """Layers for a filament printer."""

    part: PartSpec
    plastic: Plastic = "PLA"
    up: Up = "+z"  # the side of the part that looks up on the printer
    layer_mm: Annotated[float, Field(ge=0.05, le=0.6)] = 0.2
    nozzle_mm: Annotated[float, Field(ge=0.2, le=1.2)] = 0.4
    walls: Annotated[int, Field(ge=1, le=20)] = 3
    infill: Annotated[float, Field(ge=0, le=1)] = 0.2
    pattern: Literal["grid", "gyroid", "cubic", "honeycomb", "rectilinear"] = "gyroid"
    supports: bool = False
    brim_mm: Annotated[float, Field(ge=0, le=20)] = 0.0
    speed_mm_s: Annotated[float, Field(ge=5, le=300)] = 60.0
    bed_mm: tuple[
        Annotated[float, Field(ge=50, le=1000)],
        Annotated[float, Field(ge=50, le=1000)],
        Annotated[float, Field(ge=50, le=1000)],
    ] = (220.0, 220.0, 250.0)

    @model_validator(mode="after")
    def _fits(self) -> SliceSpec:
        if self.layer_mm > 0.8 * self.nozzle_mm:
            raise ValueError("a layer can be at most 0.8 of the nozzle")
        return self


class MillSpec(_M):
    """Tool paths for a three-axis mill, one clamping, flat end mill."""

    part: PartSpec
    up: Up = "+z"
    tool_mm: Annotated[float, Field(ge=1, le=25)] = 6.0
    flutes: Annotated[int, Field(ge=1, le=8)] = 2
    step_down_mm: Annotated[float, Field(ge=0.05, le=20)] | None = None
    step_over: Annotated[float, Field(ge=0.05, le=0.5)] = 0.4  # share of the diameter
    face_mm: Annotated[float, Field(ge=0, le=5)] = 1.0  # block higher than the part
    max_rpm: Annotated[float, Field(ge=500, le=60_000)] = 18_000.0
    tabs: bool = True
    drill: bool = True
